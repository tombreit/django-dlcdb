# SPDX-FileCopyrightText: 2024 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from dataclasses import dataclass
from importlib import import_module
from operator import itemgetter

from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import Group
from django.contrib.sites.shortcuts import get_current_site
from django.core.exceptions import ImproperlyConfigured
from django.db.models import Count, Min, Q
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from dlcdb import __version__
from dlcdb.core.models import Device, Room
from dlcdb.core.models.inventory import get_active_inventory
from dlcdb.dataexchange.models import ImporterList
from dlcdb.tenants.models import Tenant

# Kept in step with [project.urls] in pyproject.toml.
REPOSITORY_URL = "https://github.com/tombreit/django-dlcdb"
ISSUES_URL = "https://gitlab.gwdg.de/t.breitner/django-dlcdb/-/issues"

# The groups of the settings page (theme/settings.html), in page order. Every
# nav_settings entry names one of them as its "group".
SETTINGS_GROUPS = {
    "organization": gettext_lazy("Organization"),
    "access": gettext_lazy("Users and access"),
    "modules": gettext_lazy("Modules"),
    "integrations": gettext_lazy("Integrations"),
    "data": gettext_lazy("Data and tools"),
    "logs": gettext_lazy("Logs"),
}


def project_meta(request):
    """Expose project version and source/issue URLs (used by the theme footer)."""
    return {
        "project_version": __version__,
        "project_repository_url": REPOSITORY_URL,
        "project_issues_url": ISSUES_URL,
    }


def _app_navigation(app_name):
    """Import an app's ``navigation`` module (single source of nav declarations).

    ``app_name`` is the full dotted path, e.g. "dlcdb.inventory". Apps without a
    navigation module simply contribute nothing. ModuleNotFoundError (not bare
    ImportError) is caught so a genuine import error inside a navigation.py still
    surfaces instead of being silently swallowed.
    """
    try:
        return import_module(f"{app_name}.navigation")
    except ModuleNotFoundError:
        return None


def declared_nav_entries():
    """Every entry the apps declare in their navigation.py, whoever may open it."""
    for app in apps.get_app_configs():
        nav_module = _app_navigation(app.name)
        if nav_module is not None:
            yield from getattr(nav_module, "nav_entries", [])


def _has_permission(user, permission):
    if not user or not permission:
        return False

    if isinstance(permission, (list, tuple)):
        # Several permissions, any one of which reveals the entry. Needed for
        # menus that front more than one lifecycle move: "Move" serves locate,
        # relocate and find, so requiring a single permission would hide it
        # from users who legitimately hold one of the others.
        return any(_has_permission(user, entry) for entry in permission)

    if "." not in permission:
        # One authoritative scheme: a nav entry's required_permission must be
        # the Django-canonical "app_label.codename" (what user.has_perm expects).
        # A bare codename is ambiguous — it silently meant a different permission
        # depending on which app's navigation.py it lived in — so reject it loudly
        # instead of guessing an app label.
        raise ImproperlyConfigured(f"nav required_permission {permission!r} must be 'app_label.codename'")

    return user.has_perm(permission)


def _current_view(request):
    """The namespace and URL name of the resolved view, for the "active" entry."""
    resolver_match = getattr(request, "resolver_match", None)
    if resolver_match is None:
        return None, None
    return resolver_match.namespace or resolver_match.app_name, resolver_match.url_name


def _nav_items(request, *, all_settings=False):
    """
    The nav entries of all apps that the user may open, sorted by their order.

    With ``all_settings``, the settings entries the user may not open come too,
    with ``has_access`` False: the settings page's *Show all*.
    """
    current_app_namespace, current_url_name = _current_view(request)
    nav_items = []

    for nav_entry in declared_nav_entries():
        slot = nav_entry.get("slot")
        group = nav_entry.get("group")
        if slot == "nav_settings" and group not in SETTINGS_GROUPS:
            raise ImproperlyConfigured(
                f"nav_settings entry {nav_entry.get('url')!r} needs a group of {list(SETTINGS_GROUPS)}"
            )

        url = nav_entry.get("url") or ""
        # The admin opens only with the Staff flag: without it, an admin
        # entry would lead to the admin's login page.
        is_admin = url.startswith("admin:")
        if nav_entry.get("superuser_only"):
            # Not a permission: the group pages would offer it.
            has_access = request.user.is_superuser
        else:
            has_access = _has_permission(request.user, nav_entry.get("required_permission")) and (
                request.user.is_staff or not is_admin
            )
        if not has_access and not (all_settings and slot == "nav_settings"):
            continue

        # Ugly hack to conditionally hide some nav_entries. Checked only
        # for entries that are shown, so the others never trigger the
        # underlying query.
        if nav_entry.get("show_condition") == "active_inventory_exists" and not get_active_inventory(request):
            continue

        url_namespace = url.rsplit(":", 1)[0] if ":" in url else ""
        in_namespace = bool(current_app_namespace) and url_namespace == current_app_namespace

        # Most apps have exactly one nav entry per namespace, so any page
        # in that namespace should highlight it. An app with more than one
        # entry sharing a namespace (e.g. assets: "Devices" vs "Move") must
        # list its own url_names in "active_url_names" to disambiguate.
        active_url_names = nav_entry.get("active_url_names")
        is_active = in_namespace and (active_url_names is None or current_url_name in active_url_names)

        nav_items.append(
            {
                "label": nav_entry.get("label"),
                "icon": nav_entry.get("icon"),
                "url": url,
                "slot": slot,
                "order": nav_entry.get("order"),
                "active": is_active,
                "admin": is_admin,
                "has_access": has_access,
                # The settings page's group heading, the line under the label,
                # and the words its filter also finds the entry by (never shown).
                "group": SETTINGS_GROUPS.get(group),
                "description": nav_entry.get("description"),
                "search_terms": nav_entry.get("search_terms"),
            }
        )

    return sorted(nav_items, key=itemgetter("order"))


def _settings_items(nav_items):
    """
    The settings entries among ``nav_items``, group by group in the order of
    SETTINGS_GROUPS; the sort is stable, so within a group they keep their order.
    """
    group_labels = list(SETTINGS_GROUPS.values())
    return sorted(
        [item for item in nav_items if item["slot"] == "nav_settings"],
        key=lambda item: group_labels.index(item["group"]),
    )


def settings_entries(request, *, show_all=False):
    """
    The entries of the settings page (theme/settings.html); with ``show_all``
    also those the user may not open, with ``has_access`` False.
    """
    return _settings_items(_nav_items(request, all_settings=show_all))


# https://github.com/apache/airavata-django-portal/blob/0e2736ba1e72d24fa47b1699a11cbda4dc3fcc4c/django_airavata/context_processors.py#L99
def nav(request):
    nav_items = _nav_items(request)
    current_app_namespace, _current_url_name = _current_view(request)

    # Focus config for the current app (its navigation.nav_focus). Deliberately
    # NOT run through the permission gate: these are per-app helper links shown
    # only while already inside that app (matches previous behavior).
    nav_focus = {}
    if current_app_namespace:
        try:
            # A viewset's namespace nests in its app's: "smallstuff:thing".
            current_app = apps.get_app_config(current_app_namespace.split(":")[0])
        except LookupError:
            current_app = None
        if current_app is not None:
            module = _app_navigation(current_app.name)
            if module is not None:
                nav_focus = getattr(module, "nav_focus", {}) or {}

    nav_items_settings = _settings_items(nav_items)
    return {
        "nav_items_main": [item for item in nav_items if item["slot"] == "nav_main"],
        "nav_items_masterdata": [item for item in nav_items if item["slot"] == "nav_masterdata"],
        "nav_items_settings": nav_items_settings,
        "settings_trail": _settings_trail(request, nav_items_settings),
        "nav_focus": nav_focus,
    }


def _settings_trail(request, nav_items_settings):
    """
    The start of the breadcrumbs (theme/_base.html) on a page under Settings, as
    (label, URL name): Home › Settings › the entry the gear marks active. Only
    Home › Settings on the settings page itself, nothing on any other page.
    """
    entry = next((item for item in nav_items_settings if item["active"]), None)
    resolver_match = getattr(request, "resolver_match", None)
    if entry is None and not (resolver_match and resolver_match.view_name == "settings"):
        return []
    trail = [(_("Home"), "dashboard:index"), (_("Settings"), "settings")]
    if entry is not None:
        trail.append((entry["label"], entry["url"]))
    return trail


def hints(request):
    """
    Display some pre-defined messages as sticky messages: hints about the data
    that hold until their cause is fixed. They carry the extra tag "sticky",
    so theme/_base.html renders them without a close button: a dismissed hint
    would come back on the next page anyway.
    """

    # Anonymous visitors (e.g. the login page) neither need the hints nor can
    # act on them; this also spares their requests the hint queries.
    if not request.user.is_authenticated:
        return {}

    sticky_messages = []

    @dataclass
    class StickyMessage:
        """Custom message class for our sticky messages."""

        level: str
        msg: str
        cta_link: str = ""
        cta_text: str = ""

        def get_formatted_msg(self) -> str:
            """Build a html safe message, with a call-to-action link if given."""
            if not self.cta_link:
                return format_html("{}", self.msg)
            return format_html(
                "{} <a href='{}'>{}</a>",
                self.msg,
                self.cta_link,
                self.cta_text,
            )

    if not any(
        [
            request.path_info.startswith("/admin/login/"),
            request.path_info.startswith("/admin/logout/"),
        ]
    ):
        rooms_index_url = reverse("rooms:index")
        user = request.user

        # One query for both device hints: record-less devices of the user's
        # tenants, and devices without tenant (global: they belong to no tenant).
        recordless = Q(tenant__in=request.tenants, active_record__isnull=True)
        device_counts = Device.objects.aggregate(
            recordless_count=Count("pk", filter=recordless),
            recordless_single_pk=Min("pk", filter=recordless),
            without_tenant_count=Count("pk", filter=Q(tenant__isnull=True)),
        )
        recordless_devices_count = device_counts["recordless_count"]

        if recordless_devices_count:
            if recordless_devices_count == 1:
                # A single device: jump straight into Move with it preselected.
                cta_link = f"{reverse('assets:relocate')}?device={device_counts['recordless_single_pk']}"
            else:
                # Several devices: the device list filtered to record-less
                # devices; each detail page offers the Move action from there.
                from dlcdb.assets.filters import STATE_NO_RECORD

                cta_link = f"{reverse('assets:device_index')}?state={STATE_NO_RECORD}"

            sticky_messages.append(
                StickyMessage(
                    level=messages.WARNING,
                    msg=ngettext(
                        "%(count)d device without record!",
                        "%(count)d devices without record!",
                        recordless_devices_count,
                    )
                    % {"count": recordless_devices_count},
                    cta_link=cta_link,
                    cta_text=_("Add record?"),
                )
            )

        # Devices and imports without tenant: only for users of the Tenant
        # admin action that assigns them (TenantAdmin.has_assign_permission).
        if user.is_staff and user.has_perm("tenants.change_tenant"):
            devices_without_tenant = device_counts["without_tenant_count"] if user.has_perm("core.change_device") else 0
            imports_without_tenant = (
                ImporterList.objects.filter(tenant__isnull=True).count()
                if user.has_perm("dataexchange.change_importerlist")
                else 0
            )
            for count, msg in [
                (
                    devices_without_tenant,
                    ngettext(
                        "%(count)d device without tenant!",
                        "%(count)d devices without tenant!",
                        devices_without_tenant,
                    ),
                ),
                (
                    imports_without_tenant,
                    ngettext(
                        "%(count)d import without tenant!",
                        "%(count)d imports without tenant!",
                        imports_without_tenant,
                    ),
                ),
            ]:
                if count:
                    sticky_messages.append(
                        StickyMessage(
                            level=messages.WARNING,
                            msg=msg % {"count": count},
                            cta_link=reverse("admin:tenants_tenant_changelist"),
                            cta_text=_("Assign a tenant?"),
                        )
                    )

        # Tenants and groups the instance lacks, each for whoever may fix it.
        # No tenant or no group also explains the user's own hint below,
        # which then stays away.
        may_add_tenant = user.has_perm("tenants.add_tenant")
        may_tick_tenants = user.has_perms(["tenants.view_tenant", "tenants.change_tenant"])
        setup_hints = []
        if may_add_tenant or may_tick_tenants:
            # Every tenant with its number of groups: one query, and there are few.
            # Counting drops the model's ordering: sorted by name again.
            tenants = list(
                Tenant.objects.annotate(group_count=Count("groups"))
                .order_by(Lower("name"))
                .values_list("name", "group_count")
            )
            if may_add_tenant and not tenants:
                setup_hints.append(
                    StickyMessage(
                        level=messages.WARNING,
                        msg=_("No tenants yet: nobody sees any devices."),
                        cta_link=reverse("tenants:add"),
                        cta_text=_("Add a tenant?"),
                    )
                )
        if user.has_perm("accounts.add_group") and not Group.objects.exists():
            setup_hints.append(
                StickyMessage(
                    level=messages.WARNING,
                    msg=_("No groups yet: only superusers have permissions."),
                    cta_link=reverse("accounts:group_add"),
                    cta_text=_("Create a group?"),
                )
            )
        sticky_messages += setup_hints
        if may_tick_tenants and (unseen := [name for name, group_count in tenants if not group_count]):
            sticky_messages.append(
                StickyMessage(
                    level=messages.WARNING,
                    msg=ngettext(
                        "Tenant %(names)s has no group: nobody sees its devices.",
                        "Tenants %(names)s have no group: nobody sees their devices.",
                        len(unseen),
                    )
                    % {"names": ", ".join(f"“{name}”" for name in unseen)},
                    cta_link=reverse("tenants:index"),
                    cta_text=_("Assign groups to tenants?"),
                )
            )

        # Only for users who work with devices at all: they would otherwise
        # just see empty lists. The link only for those who may open its page.
        if not request.tenants and user.has_perm("core.view_device") and not setup_hints:
            no_tenant_hint = StickyMessage(
                level=messages.WARNING,
                msg=_("None of your groups belongs to a tenant, so you see no devices."),
            )
            if (
                not user.groups.exists()
                and user.has_perm("accounts.add_group")
                and user.has_perm("tenants.change_tenant")
            ):
                # In no group at all, as a fresh installation's superuser: a new group first;
                # once in it, the branch below leads to the tenant matrix.
                no_tenant_hint.cta_link = reverse("accounts:group_add")
                no_tenant_hint.cta_text = _("Create a group?")
            elif user.has_perm("tenants.view_tenant"):
                no_tenant_hint.cta_link = reverse("tenants:index")
                no_tenant_hint.cta_text = _("Assign groups to tenants?")
            sticky_messages.append(no_tenant_hint)

        room_flags = Room.objects.aggregate(
            room_count=Count("pk"),
            external_room_count=Count("pk", filter=Q(is_external=True)),
            auto_return_room_count=Count("pk", filter=Q(is_auto_return_room=True)),
        )

        if room_flags["room_count"]:
            if not room_flags["external_room_count"]:
                sticky_messages.append(
                    StickyMessage(
                        level=messages.WARNING,
                        msg=_("No room configured as 'is_external'!"),
                        cta_link=rooms_index_url,
                        cta_text=_("Configure one?"),
                    )
                )

            if not room_flags["auto_return_room_count"]:
                sticky_messages.append(
                    StickyMessage(
                        level=messages.WARNING,
                        msg=_("No room configured as 'is_auto_return_room'!"),
                        cta_link=rooms_index_url,
                        cta_text=_("Configure one?"),
                    )
                )

        else:
            sticky_messages.append(
                StickyMessage(
                    level=messages.WARNING,
                    msg=_("No rooms defined yet."),
                    cta_link=reverse("rooms:add"),
                    cta_text=_("Add some rooms?"),
                )
            )

        # Local import to avoid a circular import (organization -> core).
        from dlcdb.organization.models import Branding

        if not Branding.load().organization_it_dept_email:
            sticky_messages.append(
                StickyMessage(
                    level=messages.WARNING,
                    msg=_("No IT department contact email configured under Settings › Organization!"),
                    cta_link=reverse("organization:branding"),
                    cta_text=_("Configure it?"),
                )
            )

        # Django's default Sites entry; only superusers set it (BrandingForm).
        if user.is_superuser and get_current_site(request).domain == "example.com":
            sticky_messages.append(
                StickyMessage(
                    level=messages.WARNING,
                    msg=_("No domain configured under Settings › Organization: links in mails point to example.com!"),
                    cta_link=f"{reverse('organization:branding')}#web-address",
                    cta_text=_("Configure it?"),
                )
            )

    for message in sticky_messages:
        # Only add current message if not already exists in messages display
        current_messages_content = [msg.message for msg in list(messages.get_messages(request))]
        if message.get_formatted_msg() not in current_messages_content:
            messages.add_message(request, message.level, message.get_formatted_msg(), extra_tags="sticky")

    return {}  # empty dict to make context_processor happy


def django_settings(request):
    """
    Expose some cherry picked Django settings to the templates.
    """
    return {
        "django_settings": {
            "DEFAULT_FROM_EMAIL": settings.DEFAULT_FROM_EMAIL,
        }
    }
