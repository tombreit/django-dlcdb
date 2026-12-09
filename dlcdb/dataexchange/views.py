# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Frontend views for the two-step device import: upload + dry run, preview,
explicit confirm. The import logic itself lives in importer.run_device_import
and is shared with the admin importer.

Plus the read-only import history: an import is a one-off operation, so its
list and detail pages offer no edit, delete or re-run.
"""

import datetime

from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from dlcdb.core.utils.htmx import htmx_permission_required
from dlcdb.journal.models import JournalEntry
from dlcdb.tenants.shortcuts import tenant_scoped_queryset
from dlcdb.theme.filterbar import bind_filterset, build_filterbar
from dlcdb.theme.navigation import get_redirect_url
from dlcdb.theme.pagination import paginate
from dlcdb.theme.settings_page import settings_page

from .csv_template import build_import_template_csv
from .filters import ImporterListFilter
from .forms import DeviceImportForm, HrSyncConfigurationForm
from .importer import IMPORT_ERRORS, import_error_message, run_device_import
from .models import ImporterList, UdbSyncConfiguration
from .reporting import Outcome
from .tasks import task_import_udb_persons
from .udb_sync import JOURNAL_SOURCE

OUTCOME_BADGES = {
    Outcome.CREATED: "text-bg-success",
    Outcome.UPDATED: "text-bg-info",
    Outcome.UNCHANGED: "text-bg-light border",
    Outcome.SKIPPED: "text-bg-warning",
    Outcome.REMOVED: "text-bg-secondary",
    Outcome.ERROR: "text-bg-danger",
}

IMPORTS_PER_PAGE = 25

ALERT_BY_LEVEL = {
    "success": "alert-success",
    "warning": "alert-warning",
    "error": "alert-danger",
}


def _report_context(report):
    """Prepare an OperationReport as plain template-ready data."""
    return {
        "summary": report.counts_summary(),
        "alert_class": ALERT_BY_LEVEL[report.level],
        "error_count": report.counts[Outcome.ERROR],
        "has_errors": bool(report.counts[Outcome.ERROR]),
        "counts": [
            {"outcome": outcome.value, "count": count, "badge": OUTCOME_BADGES[outcome]}
            for outcome, count in report.counts.items()
            if count
        ],
        "rows": [
            {
                "row": row.row,
                "identifier": row.identifier,
                "outcome": row.outcome.value,
                "badge": OUTCOME_BADGES[row.outcome],
                "detail": row.detail,
            }
            for row in report.rows_in_file_order
        ],
    }


@htmx_permission_required("core.add_device")
def device_import(request):
    """Step 1: upload a CSV, dry-run it and show the preview; nothing is written."""
    form = DeviceImportForm(request.POST or None, request.FILES or None, request=request)

    if request.method == "POST" and form.is_valid():
        importer_list = form.save(commit=False)
        importer_list.stamp_user(request.user)
        # Archive the file and create the audit row up front: failed attempts
        # are part of the import history (run_device_import marks the row with
        # status "error"); status stays empty until a confirmed write.
        importer_list.save()
        try:
            report = run_device_import(
                file=form.cleaned_data["file"],
                tenant=importer_list.tenant,
                import_format=importer_list.import_format,
                user=request.user,
                importer_list=importer_list,
                write=False,
            )
        except ValidationError as error:
            form.add_error("file", error)
        except IMPORT_ERRORS as error:
            form.add_error("file", import_error_message(error))
        else:
            context = {
                "title": _("Import preview"),
                "importer_list": importer_list,
                "report": _report_context(report),
                # Never offer to write a file that still has bad rows.
                "can_confirm": bool(report.rows) and not report.counts[Outcome.ERROR],
            }
            return TemplateResponse(request, "dataexchange/import_preview.html", context)

    context = {
        "title": _("Import devices"),
        "form": form,
        "valid_col_headers": ImporterList.VALID_COL_HEADERS,
    }
    return TemplateResponse(request, "dataexchange/import.html", context)


def _after_import_redirect(request):
    """Where a processed import leads: the import history, which shows the new
    entry with its status and log.

    Confirming only needs core.add_device, so a user who may import but not view
    the history falls back to the device list instead of a 403.
    """
    if request.user.has_perm("dataexchange.view_importerlist"):
        return redirect("dataexchange:importer_index")
    return redirect("assets:device_index")


@require_POST
@htmx_permission_required("core.add_device")
def device_import_confirm(request, pk):
    """Step 2: write the previously uploaded and previewed file for real."""
    # Scoped like the import history, so imports of other tenants (and
    # tenant-less ones) cannot be confirmed by pk.
    importer_list = get_object_or_404(_importer_list_queryset(request), pk=pk)

    # persist() sets a success/warning status only on a real write, so it means
    # this file has already been imported (e.g. a re-posted confirm form).
    # An "error" status marks a failed attempt whose write rolled back, so it
    # may be retried.
    if importer_list.status in (ImporterList.Status.SUCCESS, ImporterList.Status.WARNING):
        messages.warning(request, _("This import file has already been processed."))
        return _after_import_redirect(request)

    try:
        with importer_list.file.open("rb") as file:
            report = run_device_import(
                file=file,
                tenant=importer_list.tenant,
                import_format=importer_list.import_format,
                user=request.user,
                importer_list=importer_list,
                write=True,
            )
    except IMPORT_ERRORS as error:
        messages.error(
            request, _("Import failed, nothing was written: %(error)s") % {"error": import_error_message(error)}
        )
        return redirect("dataexchange:device_import")

    getattr(messages, report.level)(request, report.short_html())
    return _after_import_redirect(request)


@htmx_permission_required("core.add_device")
def device_import_template(request):
    """Header-only CSV template with all importable columns."""
    response = HttpResponse(build_import_template_csv(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="dlcdb-device-import-template.csv"'
    return response


def _importer_list_queryset(request):
    """Imports visible in the frontend, each with the count of devices it created."""
    queryset = ImporterList.objects.select_related("tenant", "user").annotate(
        devices_count=Count("device", distinct=True)
    )
    return tenant_scoped_queryset(queryset, request, tenant_field="tenant")


@htmx_permission_required("dataexchange.view_importerlist")
def importer_index(request):
    """Read-only, tenant-scoped import history."""
    template = "dataexchange/importer_index.html#importer-list" if request.htmx else "dataexchange/importer_index.html"
    base_queryset = _importer_list_queryset(request)

    importer_filter = bind_filterset(ImporterListFilter, request, base_queryset, default_ordering="-created")

    page_obj = paginate(request, importer_filter.qs, IMPORTS_PER_PAGE)

    context = {
        "filter": importer_filter,
        "page_obj": page_obj,
        "filterbar": build_filterbar(
            importer_filter,
            request,
            target="#importer-list",
            search_placeholder=_("Search file name, note..."),
        ),
        "current_ordering": importer_filter.data["ordering"],
        "filtered_count": page_obj.paginator.count,
        "total_count": base_queryset.count(),
        # Mirrors assets.views.devices.device_index, for theme/includes/_timestamps.html.
        "recent_cutoff": timezone.now() - datetime.timedelta(weeks=3),
    }
    return TemplateResponse(request, template, context)


@require_GET
@htmx_permission_required("dataexchange.view_importerlist")
def importer_detail(request, pk):
    """
    One import with its log: the journal entries of its attempts. Read-only:
    there is nothing to change after the fact.
    """
    importer_list = get_object_or_404(_importer_list_queryset(request), pk=pk)

    context = {
        "importer_list": importer_list,
        "journal_entries": JournalEntry.objects.visible_to(request.tenants).filter(
            content_type=ContentType.objects.get_for_model(ImporterList), object_id=importer_list.pk
        ),
        # The page that opened this one (the filtered list, say) comes as ?next=.
        "next_url": get_redirect_url(request) or reverse("dataexchange:importer_index"),
        "devices_url": f"{reverse('assets:device_index')}?imported_by={importer_list.pk}",
    }
    return TemplateResponse(request, "dataexchange/importer_detail.html", context)


# How many of the HR sync's journal entries the settings page lists.
LATEST_SYNC_RUNS = 5


# Keeps the token out of error reports.
@sensitive_post_parameters("api_token")
@htmx_permission_required("dataexchange.view_udbsyncconfiguration")
def hr_sync(request):
    """
    Settings › HR API sync configuration: where the HR sync fetches from, the room
    number rule, a button to sync now and the latest runs with their notes.
    """
    entries = JournalEntry.objects.visible_to(request.tenants).filter(source=JOURNAL_SOURCE)
    return settings_page(
        request,
        HrSyncConfigurationForm,
        icon="bi-arrow-clockwise",
        template="dataexchange/hr_sync.html",
        context={"entries": entries[:LATEST_SYNC_RUNS]},
    )


@require_POST
@htmx_permission_required("dataexchange.change_udbsyncconfiguration")
def hr_sync_run(request):
    """Queue one HR sync now, besides the periodic ones; its result shows under the latest runs."""
    if UdbSyncConfiguration.load().enabled:
        task_import_udb_persons()
        messages.info(request, _("The HR sync was started. Its result shows under “Latest runs” once it is done."))
    else:
        messages.warning(request, _("The HR sync is switched off."))
    return redirect("dataexchange:hr_sync")
