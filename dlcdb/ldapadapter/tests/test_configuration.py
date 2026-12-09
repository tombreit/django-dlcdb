# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Settings › LDAP: superusers only, the bind password never in the browser, the checks
on saving, no switching off for whoever logged in through LDAP, and the Test. The
shared settings page is tested in licenses/tests/test_configuration.py.
"""

from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.forms.models import model_to_dict
from django.urls import reverse

from dlcdb.journal.models import JournalEntry
from dlcdb.ldapadapter.directory import LdapSearchFailed
from dlcdb.ldapadapter.forms import LdapConfigurationForm
from dlcdb.ldapadapter.models import LdapConfiguration
from dlcdb.ldapadapter.views import BACKEND

pytestmark = pytest.mark.django_db

URL = reverse("ldapadapter:configuration")
CHECK_URL = reverse("ldapadapter:check")


@pytest.fixture
def root():
    return get_user_model().objects.create_superuser(email="root@example.com", username="root", password="local")


@pytest.fixture
def superuser_client(client, root):
    client.force_login(root)
    return client


def _post(client, config, **fields):
    """The saved settings with ``fields`` changed; the password field empty, as the page sends it."""
    data = {**model_to_dict(config, fields=LdapConfigurationForm.Meta.fields), "bind_password": "", **fields}
    return client.post(URL, {name: value for name, value in data.items() if value is not False})


def test_only_superusers_open_the_page(client, make_user):
    client.force_login(make_user("accounts.change_group", "accounts.change_customuser", is_staff=True))

    assert client.get(URL).status_code == 403
    assert client.post(URL, {"enabled": "on"}).status_code == 403
    assert not LdapConfiguration.load().enabled


def test_others_see_the_entry_locked_on_the_settings_page(client, make_user, root):
    client.force_login(make_user("accounts.view_group"))
    entries = {entry["url"]: entry for entry in client.get(reverse("settings"), {"show": "all"}).context["entries"]}
    assert not entries["ldapadapter:configuration"]["has_access"]

    client.force_login(root)
    entries = {entry["url"]: entry for entry in client.get(reverse("settings")).context["entries"]}
    assert entries["ldapadapter:configuration"]["has_access"]


@pytest.mark.usefixtures("ldap_config")
def test_the_stored_password_never_reaches_the_browser(superuser_client):
    content = superuser_client.get(URL).content.decode()

    assert "bind-s3cret" not in content
    assert f'placeholder="{LdapConfigurationForm.PASSWORD_MASK}"' in content


def test_an_empty_password_field_keeps_the_password_and_is_no_change(superuser_client, ldap_config):
    _post(superuser_client, ldap_config, users_dn="ou=people,dc=example,dc=org")

    assert LdapConfiguration.load().bind_password == "bind-s3cret"
    assert JournalEntry.objects.get(source="ldapadapter.settings").summary == "LDAP configuration changed: Users DN"


def test_a_typed_password_replaces_the_stored_one_and_only_its_name_is_journaled(superuser_client, ldap_config):
    _post(superuser_client, ldap_config, bind_password="new-s3cret")

    assert LdapConfiguration.load().bind_password == "new-s3cret"
    entry = JournalEntry.objects.get(source="ldapadapter.settings")
    assert entry.summary == "LDAP configuration changed: Bind password"
    assert "new-s3cret" not in entry.body


def test_a_changed_server_needs_the_password_again(superuser_client, ldap_config):
    response = _post(superuser_client, ldap_config, server_uri="ldaps://evil.example.net")

    assert "bind_password" in response.context["form"].errors
    assert LdapConfiguration.load().server_uri == "ldaps://dc.example.org"


def test_while_ldap_is_on_every_field_is_required(superuser_client):
    response = superuser_client.post(URL, {"enabled": "on", "variant": "msad"})

    assert set(response.context["form"].errors) == set(LdapConfiguration.REQUIRED_WHILE_ON)


def test_while_ldap_is_off_the_fields_may_stay_empty(superuser_client):
    superuser_client.post(URL, {"variant": "msad", "server_uri": "ldaps://dc.example.org"})

    assert LdapConfiguration.load().server_uri == "ldaps://dc.example.org"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("server_uri", "https://dc.example.org"),
        ("server_uri", "ldaps://dc1.example.org ldapi://%2Frun%2Fslapd"),
        ("server_uri", "ldap://dc.example.org:63x"),
        ("users_dn", "users"),
        ("staff_group_dn", "cn=a,,dc=b"),
        ("group_filter", "objectClass=group"),
    ],
)
def test_the_uri_the_dns_and_the_filter_are_checked(superuser_client, ldap_config, field, value):
    response = _post(superuser_client, ldap_config, **{field: value, "bind_password": "bind-s3cret"})

    assert field in response.context["form"].errors


def test_several_servers_are_accepted(superuser_client, ldap_config):
    _post(
        superuser_client, ldap_config, server_uri="ldaps://dc1.example.org ldaps://dc2.example.org", bind_password="x"
    )

    assert LdapConfiguration.load().server_uri == "ldaps://dc1.example.org ldaps://dc2.example.org"


@pytest.mark.parametrize(("backend", "switched_off"), [(BACKEND, False), (None, True)])
def test_who_logged_in_through_ldap_cant_switch_it_off(client, root, ldap_config, backend, switched_off):
    # force_login's default is the local backend, the first one.
    client.force_login(root, backend=backend)

    response = _post(client, ldap_config, enabled=False)

    assert LdapConfiguration.load().enabled is not switched_off
    if not switched_off:
        assert "enabled" in response.context["form"].errors


@pytest.fixture
def directory_check():
    """The Test's directory check, which would contact the server: ``ldapadapter``'s directory tests cover it."""
    with mock.patch("dlcdb.ldapadapter.directory.check", return_value={"group_count": 3, "username": ""}) as check:
        yield check


def _test(client, config, **fields):
    """The Test, with the saved settings and ``fields`` in the form."""
    data = {**model_to_dict(config, fields=LdapConfigurationForm.Meta.fields), "bind_password": "", **fields}
    return client.post(CHECK_URL, {name: value for name, value in data.items() if value is not False})


def test_only_superusers_test(client, make_user, directory_check):
    client.force_login(make_user("accounts.change_group", is_staff=True))

    assert client.post(CHECK_URL).status_code == 403
    directory_check.assert_not_called()


def test_the_test_takes_the_values_in_the_form_and_saves_nothing(superuser_client, ldap_config, directory_check):
    ldap_config.enabled = False
    ldap_config.save()

    response = _test(superuser_client, ldap_config, users_dn="ou=people,dc=example,dc=org", user=" ada ")

    [(config, username)] = [call.args for call in directory_check.call_args_list]
    assert (config.users_dn, config.bind_password, username) == ("ou=people,dc=example,dc=org", "bind-s3cret", "ada")
    assert "finds 3 groups" in response.text
    assert LdapConfiguration.load().users_dn == "cn=users,dc=example,dc=org"
    assert response.wsgi_request.sensitive_post_parameters == ("bind_password",)


def test_the_test_needs_every_field_and_the_password_again_for_another_server(superuser_client, directory_check):
    response = superuser_client.post(CHECK_URL, {"variant": "msad", "server_uri": "ldaps://evil.example.net"})

    assert set(response.context["form"].errors) == set(LdapConfiguration.REQUIRED_WHILE_ON) - {"server_uri"}
    assert "Required while LDAP is on." in response.text
    directory_check.assert_not_called()


def test_a_typed_password_is_tested_and_never_shown(superuser_client, ldap_config, directory_check):
    directory_check.side_effect = LdapSearchFailed("The LDAP server answers: Invalid credentials.")

    response = _test(superuser_client, ldap_config, server_uri="ldaps://dc2.example.org", bind_password="typed-s3cret")

    assert directory_check.call_args.args[0].bind_password == "typed-s3cret"
    assert "Invalid credentials" in response.text
    assert "s3cret" not in response.text


def test_the_result_shows_what_the_users_login_would_get(superuser_client, ldap_config, directory_check, root):
    directory_check.return_value = {
        "group_count": 2,
        "username": "ada",
        "dn": "cn=ada lovelace,cn=users,dc=example,dc=org",
        "mail": "ada@example.com",
        "may_log_in": True,
        "staff": True,
        "superuser": False,
        "groups": [("dlcdb", False), ("Helpdesk", True)],
        "account": None,
        "account_name": "ada",
        "account_name_taken_by": root,
    }

    text = " ".join(_test(superuser_client, ldap_config, user="ada").text.split())

    assert "Allowed, with the Staff flag" in text
    assert 'Helpdesk <span class="badge text-bg-secondary">mirrored</span>' in text
    assert "None yet: the first login creates ada@example.com." in text
    assert "The account name “ada” is the username of root@example.com: the login fails." in text
