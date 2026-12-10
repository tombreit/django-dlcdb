# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""The journal in the frontend: a read-only list and detail of its entries."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_GET

from dlcdb.core.utils.htmx import htmx_permission_required
from dlcdb.core.utils.links import detail_url
from dlcdb.theme.filterbar import bind_filterset, build_filterbar
from dlcdb.theme.navigation import get_redirect_url
from dlcdb.theme.pagination import paginate

from . import cleanup
from .filters import JournalEntryFilter
from .forms import AGE_CHOICES, RemoveOldEntriesForm
from .models import JournalEntry

ENTRIES_PER_PAGE = 50


def _subject_url(entry):
    """Link to the entry's subject, if it still exists and has a page of its own."""
    # A subject whose model is gone (a retired log table) has no model class.
    if entry.content_type is None or entry.content_type.model_class() is None:
        return ""
    return detail_url(entry.content_object) or ""


@htmx_permission_required("journal.view_journalentry")
def journal_index(request):
    """Read-only journal list, with progressive HTMX filtering."""
    template = "journal/index.html#journal-list" if request.htmx else "journal/index.html"
    base_queryset = JournalEntry.objects.visible_to(request.tenants)

    journal_filter = bind_filterset(JournalEntryFilter, request, base_queryset, default_ordering="-timestamp")

    page_obj = paginate(request, journal_filter.qs, ENTRIES_PER_PAGE)

    context = {
        "filter": journal_filter,
        "page_obj": page_obj,
        "filterbar": build_filterbar(
            journal_filter,
            request,
            target="#journal-list",
            search_placeholder=_("Search summary, details, user..."),
        ),
        "current_ordering": journal_filter.data["ordering"],
        "filtered_count": page_obj.paginator.count,
        "total_count": base_queryset.count(),
    }
    return TemplateResponse(request, template, context)


@require_GET
@htmx_permission_required("journal.view_journalentry")
def journal_detail(request, pk):
    """One entry with its details. Entries are never changed, so nothing is editable."""
    visible = JournalEntry.objects.visible_to(request.tenants)
    entry = get_object_or_404(visible.select_related("tenant", "content_type"), pk=pk)
    context = {
        "entry": entry,
        "subject_url": _subject_url(entry),
        "next_url": get_redirect_url(request) or reverse("journal:index"),
    }
    return TemplateResponse(request, "journal/detail.html", context)


@htmx_permission_required("journal.delete_journalentry")
def journal_cleanup(request):
    """
    Confirm, then remove the repeated HR sync runs and anomalies (keeping the
    first and the latest of each group). The old INFO entries per age lead to
    a preview first (``journal_cleanup_old``).
    """
    if request.method == "POST" and request.POST.get("action") == "repeats":
        count = cleanup.remove_repeats(user=request.user)
        messages.success(
            request,
            ngettext("Removed %(count)d repeated entry.", "Removed %(count)d repeated entries.", count)
            % {"count": count},
        )
        return redirect("journal:index")

    visible = JournalEntry.objects.visible_to(request.tenants)
    now = timezone.now()
    groups = cleanup.repeat_groups()
    age_options = []
    for months in AGE_CHOICES:
        cutoff = cleanup.months_before(now, months)
        age_options.append(
            {"months": months, "cutoff": cutoff, "count": cleanup.old_info_entries(visible, cutoff).count()}
        )

    context = {
        "groups": groups,
        "repeat_count": sum(len(group.removable) for group in groups),
        "age_options": age_options,
        "index_url": reverse("journal:index"),
    }
    return TemplateResponse(request, "journal/cleanup.html", context)


@htmx_permission_required("journal.delete_journalentry")
def journal_cleanup_old(request):
    """
    The INFO entries the user can see that are older than ``months``: GET
    previews them per source and event, like Django's delete confirmation;
    POST removes them.
    """
    form = RemoveOldEntriesForm(request.POST or request.GET)
    if not form.is_valid():
        return redirect("journal:cleanup")
    visible = JournalEntry.objects.visible_to(request.tenants)
    cutoff = cleanup.months_before(timezone.now(), form.cleaned_data["months"])

    if request.method == "POST":
        count = cleanup.remove_info_older_than(visible, cutoff, user=request.user)
        messages.success(
            request,
            ngettext(
                "Removed %(count)d Info entry older than %(date)s.",
                "Removed %(count)d Info entries older than %(date)s.",
                count,
            )
            % {"count": count, "date": date_format(cutoff, "SHORT_DATE_FORMAT")},
        )
        return redirect("journal:index")

    groups = cleanup.by_source_and_event(cleanup.old_info_entries(visible, cutoff))
    context = {
        "months": form.cleaned_data["months"],
        "cutoff": cutoff,
        "groups": groups,
        "total": sum(group["count"] for group in groups),
        "cleanup_url": reverse("journal:cleanup"),
    }
    return TemplateResponse(request, "journal/cleanup_old.html", context)
