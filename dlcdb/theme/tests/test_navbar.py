# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The "Master data" navbar dropdown renders the nav_masterdata slot, which the
frontend apps (rooms, persons, assets) and core (admin-only leftovers) fill
via their navigation.py files.
"""

import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from dlcdb.tenants.models import Tenant


class MasterdataNavbarTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = get_user_model().objects.create_superuser(email="helpdesk@example.com", password="secret")

    def test_superuser_sees_the_masterdata_dropdown_with_frontend_links(self):
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("dashboard:index"))

        self.assertContains(response, "Master data")
        for url_name in [
            "rooms:index",
            "persons:index",
            "assets:manufacturer:index",
            "assets:supplier:index",
            "assets:device_type:index",
        ]:
            self.assertContains(response, f'href="{reverse(url_name)}"')

    def test_user_without_permissions_sees_no_masterdata_dropdown(self):
        user = get_user_model().objects.create_user(
            username="nav-nobody", email="nobody@example.com", password="secret"
        )
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard:index"))

        self.assertNotContains(response, "Master data")

    def test_dropdown_shows_only_permitted_entries(self):
        user = get_user_model().objects.create_user(
            username="nav-roomer", email="roomer@example.com", password="secret"
        )
        user.user_permissions.add(Permission.objects.get(codename="view_room", content_type__app_label="core"))
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard:index"))

        self.assertContains(response, "Master data")
        self.assertContains(response, f'href="{reverse("rooms:index")}"')
        self.assertNotContains(response, f'href="{reverse("persons:index")}"')

    def test_active_room_page_marks_the_dropdown_and_its_entry(self):
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("rooms:index"))

        self.assertContains(response, "dropdown-toggle active")
        self.assertContains(response, f'class="dropdown-item active" href="{reverse("rooms:index")}"')


class HeaderThemeTests(TestCase):
    """The header follows the light/dark theme set on <html> instead of forcing its own."""

    def test_the_header_does_not_force_the_dark_theme(self):
        user = get_user_model().objects.create_user(username="theme-user", email="theme@example.com", password="secret")
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard:index"))

        self.assertContains(response, '<header class="navbar-main')
        self.assertNotContains(response, 'data-bs-theme="dark"')


class MainNavPermissionTests(TestCase):
    """Every nav entry names a real permission -- there is no login-only entry.

    "Licenses" was the last one gated on nothing but a login (a literal "true"
    in its navigation.py, honoured by a special case in the nav context
    processor). Both are gone; this pins them down.
    """

    # Assert on the nav context rather than the rendered href: the dashboard's
    # licences *tile* links to the same URL and is deliberately not
    # permission-filtered, so a markup assertion would not be about the navbar.
    def test_a_user_without_permissions_sees_no_licenses_entry(self):
        user = get_user_model().objects.create_user(
            username="nav-licenceless", email="licenceless@example.com", password="secret"
        )
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard:index"))

        self.assertNotIn("licenses:index", [item["url"] for item in response.context["nav_items_main"]])

    def test_the_view_permission_reveals_the_licenses_entry(self):
        user = get_user_model().objects.create_user(
            username="nav-licencer", email="licencer@example.com", password="secret"
        )
        user.user_permissions.add(Permission.objects.get(codename="view_licencerecord", content_type__app_label="core"))
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard:index"))

        self.assertIn("licenses:index", [item["url"] for item in response.context["nav_items_main"]])


class AdminLinkNavbarTests(TestCase):
    """
    Every user gets the gear, permissions or not: the settings page lists what
    they may open, Show all what exists. Staff reach the Django admin through
    its More, not through the navbar.
    """

    def test_the_gear_shows_for_every_user_and_leads_staff_to_the_admin(self):
        admin_link = f'href="{reverse("admin:index")}"'
        user = get_user_model().objects.create_user(username="link-user", email="link@example.com", password="secret")
        self.client.force_login(user)

        dashboard = self.client.get(reverse("dashboard:index"))
        self.assertContains(dashboard, f'href="{reverse("settings")}"')
        self.assertNotContains(self.client.get(reverse("settings")), admin_link)

        # Staff without any further permission: still no admin link in the navbar.
        user.is_staff = True
        user.save()
        self.assertNotContains(self.client.get(reverse("dashboard:index")), admin_link)
        self.assertContains(self.client.get(reverse("settings")), admin_link)


class TenantBadgeNavbarTests(TestCase):
    """The user menu names the user's tenant or counts several; no tenant is a sticky hint (see test_hints)."""

    def _login(self, *tenants):
        user = get_user_model().objects.create_user(username="badge-user", email="badge@example.com", password="secret")
        for tenant in tenants:
            group = Group.objects.create(name=f"group-of-{tenant.name}")
            tenant.groups.add(group)
            user.groups.add(group)
        self.client.force_login(user)

    def test_a_single_tenant_is_named(self):
        self._login(Tenant.objects.create(name="Physics"))
        response = self.client.get(reverse("dashboard:index"))
        self.assertContains(response, ">Physics</span>")

    def test_several_tenants_are_counted(self):
        self._login(Tenant.objects.create(name="Physics"), Tenant.objects.create(name="Chemistry"))
        response = self.client.get(reverse("dashboard:index"))
        self.assertContains(response, "2 tenants")
        self.assertContains(response, "Chemistry, Physics")

    def test_the_admin_navbar_shows_the_same_badge(self):
        self._login(Tenant.objects.create(name="Physics"))
        get_user_model().objects.filter(username="badge-user").update(is_staff=True)
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, 'class="btn btn-secondary" title="Tenants: Physics">Physics</span>')

    def test_no_tenant_shows_no_badge(self):
        self._login()
        response = self.client.get(reverse("dashboard:index"))
        self.assertNotContains(response, 'class="badge rounded-pill bg-secondary-subtle text-secondary-emphasis"')
        self.assertNotContains(response, "No tenant set!")


class AccountMenuTests(TestCase):
    """The account menu names the user and holds the theme and language preferences, logged out too."""

    def test_the_superuser_is_marked_in_the_menu(self):
        superuser = get_user_model().objects.create_superuser(email="root@example.com", password="secret")
        self.client.force_login(superuser)
        self.assertContains(self.client.get(reverse("dashboard:index")), "</i> Superuser</span>")

        user = get_user_model().objects.create_user(username="plain", email="plain@example.com", password="secret")
        self.client.force_login(user)
        self.assertNotContains(self.client.get(reverse("dashboard:index")), "</i> Superuser</span>")

    def test_logged_out_visitors_can_set_theme_and_language(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, "Preferences")
        for theme in ["light", "dark", "auto"]:
            self.assertContains(response, f'data-bs-theme-value="{theme}"')
        # One form, one submit button per language
        self.assertContains(response, f'action="{reverse("set_language")}"', count=1)
        self.assertContains(response, 'type="submit" name="language"', count=len(settings.LANGUAGES))
        self.assertNotContains(response, reverse("logout"))

    def test_each_language_is_named_in_itself(self):
        response = self.client.get(reverse("login"), headers={"accept-language": "de"})

        self.assertContains(response, 'lang="de"')  # the German UI is active
        self.assertContains(response, ">English</button>")
        self.assertNotContains(response, "Englisch")


class SettingsBreadcrumbTests(TestCase):
    """A page under Settings shows the way to it as the Django admin does: Home › Settings › entry › … › the page."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = get_user_model().objects.create_superuser(email="crumbs@example.com", password="secret")

    def crumbs(self, url):
        """The breadcrumbs as (href, label), href None for the current page; None without breadcrumbs."""
        self.client.force_login(self.superuser)
        html = self.client.get(url).text
        if '<ol class="breadcrumb' not in html:
            return None
        trail = html.split('<ol class="breadcrumb', 1)[1].split("</ol>", 1)[0]
        items = re.findall(r'<li class="breadcrumb-item[^>]*>\s*(.*?)\s*</li>', trail, re.DOTALL)
        links = [re.fullmatch(r'<a href="([^"]+)">(.*)</a>', item) for item in items]
        return [(link[1], link[2]) if link else (None, item) for link, item in zip(links, items, strict=True)]

    def start(self):
        return [(reverse("dashboard:index"), "Home"), (reverse("settings"), "Settings")]

    def test_the_settings_page_ends_the_trail(self):
        self.assertEqual(self.crumbs(reverse("settings")), [(reverse("dashboard:index"), "Home"), (None, "Settings")])

    def test_an_entrys_own_page_ends_with_the_entry(self):
        self.assertEqual(self.crumbs(reverse("accounts:groups")), [*self.start(), (None, "Groups and permissions")])

    def test_a_page_below_its_entry_ends_with_itself(self):
        self.assertEqual(
            self.crumbs(reverse("accounts:ldap_groups")),
            [*self.start(), (reverse("accounts:groups"), "Groups and permissions"), (None, "LDAP groups")],
        )

    def test_an_action_page_links_its_object_first(self):
        group = Group.objects.create(name="helpdesk")

        self.assertEqual(
            self.crumbs(reverse("accounts:group_delete", args=[group.pk])),
            [
                *self.start(),
                (reverse("accounts:groups"), "Groups and permissions"),
                (reverse("accounts:group_detail", args=[group.pk]), "helpdesk"),
                (None, "Delete"),
            ],
        )

    def test_pages_outside_settings_have_none(self):
        for url_name in ["dashboard:index", "rooms:index"]:
            with self.subTest(url_name):
                self.assertIsNone(self.crumbs(reverse(url_name)))
