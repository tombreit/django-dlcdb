# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The sticky hint messages (theme.context_processors.hints) point to the frontend
apps, not the legacy admin changelists.
"""

import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.sites.models import Site
from django.test import TestCase
from django.urls import reverse

from dlcdb.core.models import Device, Room
from dlcdb.core.tests.basetest import BaseTest
from dlcdb.dataexchange.models import ImporterList
from dlcdb.organization.models import Branding
from dlcdb.tenants.models import Tenant


class StickyHintsTests(BaseTest):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser(email="helpdesk@example.com", password="secret")
        cls()._join_default_tenant(cls.user)

    def setUp(self):
        self.client.force_login(self.user)
        self.dashboard_url = reverse("dashboard:index")

    def test_single_recordless_device_links_to_move_with_the_device_preselected(self):
        device = self._create_device(edv_id="EDV-NO-RECORD", sap_id="1-1")

        response = self.client.get(self.dashboard_url)

        self.assertContains(response, "device without record!")
        self.assertContains(response, f"{reverse('assets:relocate')}?device={device.pk}")
        self.assertContains(response, "Add record?")

    def test_multiple_recordless_devices_link_to_the_filtered_device_index(self):
        self._create_device(edv_id="EDV-NR-1", sap_id="1-1")
        self._create_device(edv_id="EDV-NR-2", sap_id="2-2")

        response = self.client.get(self.dashboard_url)

        self.assertContains(response, "2 devices without record!")
        self.assertContains(response, f"{reverse('assets:device_index')}?state=no-record")

    def test_devices_without_tenant_hint_links_to_the_tenant_admin(self):
        self._create_device(edv_id="EDV-WITH-TENANT", sap_id="1-1")

        response = self.client.get(self.dashboard_url)
        self.assertNotContains(response, "without tenant!")

        Device.objects.create(edv_id="EDV-NO-TENANT-1", sap_id="2-2")
        Device.objects.create(edv_id="EDV-NO-TENANT-2", sap_id="3-3")

        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "2 devices without tenant!")
        self.assertContains(response, reverse("admin:tenants_tenant_changelist"))
        self.assertContains(response, "Assign a tenant?")

    def test_imports_without_tenant_hint_links_to_the_tenant_admin(self):
        ImporterList.objects.create(file="imported_csv/owned.csv", tenant=self._default_tenant())

        response = self.client.get(self.dashboard_url)
        self.assertNotContains(response, "without tenant!")

        ImporterList.objects.create(file="imported_csv/orphan-1.csv")
        ImporterList.objects.create(file="imported_csv/orphan-2.csv")

        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "2 imports without tenant!")
        self.assertContains(response, reverse("admin:tenants_tenant_changelist"))

    def test_without_tenant_hints_only_for_users_of_the_assign_action(self):
        Device.objects.create(edv_id="EDV-NO-TENANT", sap_id="2-2")
        ImporterList.objects.create(file="imported_csv/orphan.csv")

        def hints_for(*perms, is_staff=True):
            number = get_user_model().objects.count()
            user = get_user_model().objects.create_user(
                username=f"user-{number}", email=f"user-{number}@example.com", is_staff=is_staff
            )
            for perm in perms:
                app_label, codename = perm.split(".")
                user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
            self.client.force_login(user)
            return self.client.get(self.dashboard_url).text

        everything = ("tenants.change_tenant", "core.change_device", "dataexchange.change_importerlist")
        self.assertNotIn("without tenant!", hints_for(*everything, is_staff=False))
        self.assertNotIn("without tenant!", hints_for("core.change_device", "dataexchange.change_importerlist"))

        devices_only = hints_for("tenants.change_tenant", "core.change_device")
        self.assertIn("1 device without tenant!", devices_only)
        self.assertNotIn("import without tenant!", devices_only)

        imports_only = hints_for("tenants.change_tenant", "dataexchange.change_importerlist")
        self.assertIn("1 import without tenant!", imports_only)
        self.assertNotIn("device without tenant!", imports_only)

    def test_users_without_tenant_get_a_hint(self):
        hint = "None of your groups belongs to a tenant, so you see no devices."

        # The class's superuser belongs to the default test tenant: no hint.
        self.assertNotContains(self.client.get(self.dashboard_url), hint)

        viewer = get_user_model().objects.create_user(username="no-tenant", email="no-tenant@example.com")
        viewer.user_permissions.add(Permission.objects.get(codename="view_device", content_type__app_label="core"))
        self.client.force_login(viewer)
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, hint)
        # The link leads to the tenants page, which the viewer may not open.
        self.assertNotContains(response, "Assign groups to tenants?")

        viewer.user_permissions.add(Permission.objects.get(codename="view_tenant", content_type__app_label="tenants"))
        self.client.force_login(get_user_model().objects.get(pk=viewer.pk))
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, f"<a href='{reverse('tenants:index')}'>Assign groups to tenants?</a>", html=True)

        # Superusers see only the tenants of their groups, too.
        superuser = get_user_model().objects.create_superuser(
            email="root@example.com", password="secret", username="root"
        )
        self.client.force_login(superuser)
        self.assertContains(self.client.get(self.dashboard_url), hint)

    def test_no_tenant_hint_needs_the_view_device_permission(self):
        self.client.force_login(get_user_model().objects.create_user(username="nobody", email="nobody@example.com"))
        self.assertNotContains(self.client.get(self.dashboard_url), "so you see no devices")

    def test_hints_are_not_shown_to_anonymous_users(self):
        # Every hint condition holds: a device without tenant, no rooms, no
        # Branding IT dept email.
        Device.objects.create(edv_id="EDV-NO-TENANT", sap_id="2-2")
        self.client.logout()

        response = self.client.get("/accounts/login/")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "without tenant!")
        self.assertNotContains(response, "No rooms defined yet.")
        self.assertNotContains(response, "No IT department contact email configured under Settings › Organization!")

    def test_hints_cannot_be_dismissed_but_other_messages_can(self):
        """A hint holds until its cause is fixed: closing it would only last until the next page."""
        response = self.client.post(reverse("rooms:add"), {"number": "F1.01"}, follow=True)

        rows = re.findall(r'<li id="message-\d+".*?</li>', response.text, re.DOTALL)
        hint = next(row for row in rows if "is_external" in row)
        created = next(row for row in rows if "was created" in row)
        self.assertNotIn("btn-close", hint)
        self.assertIn("bg-warning-subtle", hint)
        self.assertIn("btn-close", created)
        self.assertIn("bg-success-subtle", created)

    def test_room_hints_link_to_the_rooms_frontend(self):
        # No rooms at all: the hint offers the frontend add form.
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "No rooms defined yet.")
        self.assertContains(response, reverse("rooms:add"))

        # Rooms exist but none is flagged external/auto-return: the hints
        # offer the frontend room list.
        Room.objects.create(number="F1.01")
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "is_external")
        self.assertContains(response, "is_auto_return_room")
        self.assertContains(response, reverse("rooms:index"))

    def test_branding_it_email_hint_nags_until_configured(self):
        # Unconfigured Branding IT dept email: the hint nags with a CTA.
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "No IT department contact email configured under Settings › Organization!")
        self.assertContains(response, reverse("organization:branding"))

        # Once set, the nag disappears.
        branding = Branding.load()
        branding.organization_it_dept_email = "it-dept@example.org"
        branding.save()
        response = self.client.get(self.dashboard_url)
        self.assertNotContains(response, "No IT department contact email configured under Settings › Organization!")

    def test_example_com_hint_nags_superusers_until_a_domain_is_set(self):
        hint = "No domain configured under Settings › Organization: links in mails point to example.com!"
        # Django caches the Sites entry per process; the rollback leaves that cache alone.
        Site.objects.clear_cache()
        self.addCleanup(Site.objects.clear_cache)

        response = self.client.get(self.dashboard_url)
        self.assertContains(response, hint)
        self.assertContains(response, f"{reverse('organization:branding')}#web-address")

        # Only superusers may set the domain, so only they see the hint.
        self.client.force_login(get_user_model().objects.create_user(username="plain", email="plain@example.com"))
        self.assertNotContains(self.client.get(self.dashboard_url), hint)

        Site.objects.filter(pk=settings.SITE_ID).update(domain="dlcdb.example.org")
        Site.objects.clear_cache()
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(self.dashboard_url), hint)


class SetupHintsTests(TestCase):
    """An instance without tenants or groups, or with a tenant no group sees, says so to whoever may fix it."""

    no_tenants = "No tenants yet: nobody sees any devices."
    no_groups = "No groups yet: only superusers have permissions."
    user_hint = "None of your groups belongs to a tenant, so you see no devices."

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(email="root@example.com", password="x"))
        self.dashboard_url = reverse("dashboard:index")

    def test_a_fresh_instance_asks_for_a_tenant_and_a_group(self):
        response = self.client.get(self.dashboard_url)

        self.assertContains(response, f"<a href='{reverse('tenants:add')}'>Add a tenant?</a>", html=True)
        self.assertContains(response, f"<a href='{reverse('accounts:group_add')}'>Create a group?</a>", html=True)
        # They explain why the user sees no devices: no hint of its own.
        self.assertNotContains(response, self.user_hint)

    def test_a_tenant_no_group_sees_is_named_until_a_group_sees_it(self):
        tenant = Tenant.objects.create(name="Institute")
        group = Group.objects.create(name="helpdesk")

        response = self.client.get(self.dashboard_url)
        self.assertNotContains(response, self.no_tenants)
        self.assertNotContains(response, self.no_groups)
        self.assertContains(response, "Tenant “Institute” has no group: nobody sees its devices.")
        self.assertContains(response, f"<a href='{reverse('tenants:index')}'>Assign groups to tenants?</a>", html=True)

        Tenant.objects.create(name="archive")
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "Tenants “archive”, “Institute” have no group: nobody sees their devices.")

        Tenant.objects.get(name="archive").delete()
        tenant.groups.add(group)
        response = self.client.get(self.dashboard_url)
        self.assertNotContains(response, "has no group")
        # The superuser is in no group: now their own hint says so.
        self.assertContains(response, self.user_hint)

    def test_only_who_may_fix_them_gets_them(self):
        viewer = get_user_model().objects.create_user(username="viewer", email="viewer@example.com")
        viewer.user_permissions.add(Permission.objects.get(codename="view_device", content_type__app_label="core"))
        self.client.force_login(viewer)

        response = self.client.get(self.dashboard_url)

        self.assertNotContains(response, self.no_tenants)
        self.assertNotContains(response, self.no_groups)
        self.assertContains(response, self.user_hint)
