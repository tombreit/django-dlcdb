# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The LDAP groups list: which LDAP groups DLCDB mirrors, chosen from the group search.
A tick creates the DLCDB group of the same name or takes over the existing one: LDAP
sets its members from their next login on, and with the membership come the group's
permissions and tenants. An untick ends that at once.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponseBadRequest
from django.template.response import TemplateResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django_htmx.http import HttpResponseClientRefresh

from dlcdb.core.utils.htmx import htmx_permission_required
from dlcdb.core.utils.links import linked_message
from dlcdb.journal.models import JournalEntry
from dlcdb.ldapadapter.directory import LdapSearchFailed, group_names
from dlcdb.ldapadapter.models import is_enabled as ldap_is_enabled
from dlcdb.ldapadapter.models import mirrored_group_ids, set_mirrored

from .forms import may_still_change_groups

# A tick creates a group, an untick changes its members: all three, not any one.
RIGHTS = ("accounts.add_group", "accounts.change_group", "accounts.change_customuser")
NAME_LENGTH = Group._meta.get_field("name").max_length


def show_link(user):
    """Whether pages link the list: LDAP is on, and ``user`` may tick."""
    return user.has_perms(RIGHTS) and ldap_is_enabled()


@htmx_permission_required("accounts.add_group")
@htmx_permission_required("accounts.change_group")
@htmx_permission_required("accounts.change_customuser")
def index(request):
    """
    A row per group the search finds, and per mirrored group it doesn't find. If the
    search fails, the mirrored groups and why: they can still be unticked.
    """
    if not ldap_is_enabled():
        return TemplateResponse(request, "accounts/groups/ldap.html", {"enabled": False})
    try:
        found, failure = group_names(), None
    except LdapSearchFailed as error:
        found, failure = None, str(error)
    # A DLCDB has few groups; LDAP's names match them exactly, as in mirroring.
    active = get_user_model().objects.filter(is_active=True).order_by("email")
    groups = {
        group.name: group
        for group in Group.objects.prefetch_related(
            "tenant_set", Prefetch("user_set", queryset=active, to_attr="active_members")
        )
    }
    mirrored_ids = mirrored_group_ids()
    mirrored = {name for name, group in groups.items() if group.pk in mirrored_ids}
    rows = [
        _row(name, groups.get(name), mirrored=name in mirrored, found=found)
        for name in sorted((found or set()) | mirrored, key=str.casefold)
    ]
    return TemplateResponse(request, "accounts/groups/ldap.html", {"enabled": True, "rows": rows, "failure": failure})


def _row(name, group, *, mirrored, found):
    return {
        "name": name,
        "group": group,
        "mirrored": mirrored,
        "not_found": found is not None and name not in found,
        "tickable": len(name) <= NAME_LENGTH,
        # A tick keeps them in the group: they log in with their password, not through LDAP.
        "local_members": [m for m in group.active_members if m.has_usable_password()] if group else [],
    }


@require_POST
@htmx_permission_required("accounts.add_group")
@htmx_permission_required("accounts.change_group")
@htmx_permission_required("accounts.change_customuser")
def toggle(request):
    """
    One tick (htmx). It posts the wanted state, like the tenant matrix, so a repeated
    request can't invert it; the name travels in the POST (``/``, ``#``). The page
    then reloads: it shows what the directory and the DB say.
    """
    name = request.POST.get("group", "")
    if not 0 < len(name) <= NAME_LENGTH:
        return HttpResponseBadRequest()
    if not ldap_is_enabled():
        messages.error(request, _("LDAP is off."))
        return HttpResponseClientRefresh()
    group = Group.objects.filter(name=name).first()
    mirrored = group is not None and group.pk in mirrored_group_ids()
    with transaction.atomic():
        if "mirrored" in request.POST and not mirrored:
            _tick(request, name)
        elif "mirrored" not in request.POST and mirrored:
            _untick(request, group)
    return HttpResponseClientRefresh()


def _tick(request, name):
    group, created = Group.objects.get_or_create(name=name)
    set_mirrored(group, True)
    event = "created" if created else "changed"
    JournalEntry.objects.log(
        source="accounts.groups",
        event=event,
        summary=f"Group {group} {event}: LDAP sets its members",
        user=request.user,
        subject=group,
    )
    message = _("LDAP sets the members of group “{group}” from their next login on.")
    messages.success(request, linked_message(message, group=group))


def _untick(request, group):
    # Its LDAP accounts (no usable password, as ldapadapter's is_ldap_account) leave
    # at once; accounts with a password log in locally and stay.
    leaving = [user for user in group.user_set.order_by("email") if not user.has_usable_password()]
    if request.user in leaving and not may_still_change_groups(request.user, without=group):
        messages.error(request, _("You cannot untick this group: it is your only way to change groups."))
        return
    group.user_set.remove(*leaving)
    set_mirrored(group, False)
    JournalEntry.objects.log(
        source="accounts.groups",
        event="changed",
        summary=f"Group {group} changed: LDAP no longer sets its members",
        body=f"Members removed: {', '.join(map(str, leaving))}" if leaving else "",
        user=request.user,
        subject=group,
    )
    message = _("LDAP no longer sets the members of group “{group}”: its LDAP accounts left it.")
    messages.success(request, linked_message(message, group=group))
