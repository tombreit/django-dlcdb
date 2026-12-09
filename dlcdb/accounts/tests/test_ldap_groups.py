# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The LDAP groups list: which groups it shows, what a tick and an untick do, and who
may. The group search is a stand-in: ``ldapadapter``'s tests cover it.
"""

from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.messages import get_messages
from django.urls import reverse

from dlcdb.accounts.views_ldap_groups import RIGHTS
from dlcdb.journal.models import JournalEntry
from dlcdb.ldapadapter.directory import LdapSearchFailed
from dlcdb.ldapadapter.models import LdapConfiguration, mirrored_group_ids, set_mirrored

pytestmark = pytest.mark.django_db


@pytest.fixture
def ldap_on():
    config = LdapConfiguration.load()
    config.enabled = True
    config.save()


@pytest.fixture
def search():
    """The group search, finding ``search.return_value`` unless given a ``side_effect``."""
    with mock.patch("dlcdb.accounts.views_ldap_groups.group_names", return_value=set()) as group_names:
        yield group_names


def _toggle(client, name, *, mirrored):
    data = {"group": name, **({"mirrored": "on"} if mirrored else {})}
    return client.post(reverse("accounts:ldap_group_toggle"), data, headers={"HX-Request": "true"})


def _member(group, email, *, ldap):
    user = get_user_model().objects.create_user(email=email, username=email.split("@")[0])
    if not ldap:
        user.set_password("secret")
        user.save()
    group.user_set.add(user)
    return user


@pytest.mark.parametrize("missing", RIGHTS)
def test_the_list_needs_all_three_rights(client, login, ldap_on, search, missing):
    login(*(perm for perm in RIGHTS if perm != missing))

    assert client.get(reverse("accounts:ldap_groups")).status_code == 403
    assert _toggle(client, "helpdesk", mirrored=True).status_code == 200  # htmx: a refresh with the message
    assert not Group.objects.filter(name="helpdesk").exists()


def test_with_ldap_off_the_list_doesnt_search_and_nothing_is_ticked(client, login, search):
    login(*RIGHTS)

    response = client.get(reverse("accounts:ldap_groups"))
    _toggle(client, "helpdesk", mirrored=True)

    assert not response.context["enabled"]
    search.assert_not_called()
    assert not Group.objects.filter(name="helpdesk").exists()


def test_the_list_leads_back_to_the_groups(client, login, search):
    login(*RIGHTS)

    response = client.get(reverse("accounts:ldap_groups"))

    assert f'<a href="{reverse("accounts:groups")}" class="btn btn-outline-secondary ms-auto">' in response.text


def test_the_list_shows_what_the_search_finds_and_the_mirrored_groups_it_doesnt(client, login, ldap_on, search):
    helpdesk = Group.objects.create(name="Helpdesk")
    gone = Group.objects.create(name="gone")
    set_mirrored(gone, True)
    search.return_value = {"Helpdesk", "apprentices", "x" * 151}
    login(*RIGHTS)

    rows = client.get(reverse("accounts:ldap_groups")).context["rows"]

    assert [(row["name"], row["group"], row["mirrored"], row["not_found"]) for row in rows] == [
        ("apprentices", None, False, False),
        ("gone", gone, True, True),
        ("Helpdesk", helpdesk, False, False),
        ("x" * 151, None, False, False),
    ]
    assert [row["tickable"] for row in rows] == [True, True, True, False]


def test_a_failed_search_lists_the_mirrored_groups_and_why(client, login, ldap_on, search):
    set_mirrored(Group.objects.create(name="helpdesk"), True)
    search.side_effect = LdapSearchFailed("The LDAP server answers: Can't contact LDAP server")
    login(*RIGHTS)

    response = client.get(reverse("accounts:ldap_groups"))

    assert [(row["name"], row["mirrored"], row["not_found"]) for row in response.context["rows"]] == [
        ("helpdesk", True, False)
    ]
    assert "contact LDAP server" in response.text


def test_a_tick_creates_the_group_once(client, login, ldap_on):
    login(*RIGHTS)

    response = _toggle(client, "Lab/Team #1", mirrored=True)
    _toggle(client, "Lab/Team #1", mirrored=True)

    group = Group.objects.get(name="Lab/Team #1")
    assert mirrored_group_ids() == {group.pk}
    assert response.headers["HX-Refresh"] == "true"
    entry = JournalEntry.objects.get(source="accounts.groups")
    assert (entry.event, entry.summary) == ("created", "Group Lab/Team #1 created: LDAP sets its members")


def test_a_tick_takes_over_the_group_of_that_name_and_its_question_names_the_local_accounts(
    client, login, ldap_on, search
):
    helpdesk = Group.objects.create(name="helpdesk")
    _member(helpdesk, "local@example.com", ldap=False)
    _member(helpdesk, "ldap@example.com", ldap=True)
    search.return_value = {"helpdesk"}
    login(*RIGHTS)

    [row] = client.get(reverse("accounts:ldap_groups")).context["rows"]
    _toggle(client, "helpdesk", mirrored=True)

    assert [str(user) for user in row["local_members"]] == ["local@example.com"]
    assert mirrored_group_ids() == {helpdesk.pk}
    assert helpdesk.user_set.count() == 2
    assert JournalEntry.objects.get(source="accounts.groups").event == "changed"


def test_an_untick_removes_the_ldap_accounts_at_once_and_keeps_the_group(client, login, ldap_on):
    helpdesk = Group.objects.create(name="helpdesk")
    set_mirrored(helpdesk, True)
    local = _member(helpdesk, "local@example.com", ldap=False)
    _member(helpdesk, "ldap@example.com", ldap=True)
    login(*RIGHTS)

    _toggle(client, "helpdesk", mirrored=False)

    assert mirrored_group_ids() == set()
    assert list(helpdesk.user_set.all()) == [local]
    entry = JournalEntry.objects.get(source="accounts.groups")
    assert entry.summary == "Group helpdesk changed: LDAP no longer sets its members"
    assert entry.body == "Members removed: ldap@example.com"


def test_an_untick_cant_take_away_ones_only_way_to_change_groups(client, ldap_on):
    admins = Group.objects.create(name="admins")
    admins.permissions.set(Permission.objects.filter(content_type__app_label="accounts"))
    set_mirrored(admins, True)
    editor = _member(admins, "editor@example.com", ldap=True)
    client.force_login(editor)

    response = _toggle(client, "admins", mirrored=False)

    assert mirrored_group_ids() == {admins.pk}
    assert editor in admins.user_set.all()
    [message] = get_messages(response.wsgi_request)
    assert "your only way to change groups" in str(message)


def test_a_name_longer_than_a_group_name_is_refused(client, login, ldap_on):
    login(*RIGHTS)

    assert _toggle(client, "x" * 151, mirrored=True).status_code == 400


@pytest.mark.parametrize(("perms", "linked"), [(RIGHTS, True), (RIGHTS[:2], False)])
def test_the_group_pages_link_the_list_to_whoever_may_tick(client, login, ldap_on, perms, linked):
    helpdesk = Group.objects.create(name="helpdesk")
    set_mirrored(helpdesk, True)
    # The members card, which links it on the group page, needs view_customuser.
    login("accounts.view_group", "accounts.view_customuser", *perms)
    url = reverse("accounts:ldap_groups")

    pages = [reverse("accounts:groups"), reverse("accounts:group_detail", args=[helpdesk.pk])]
    if "accounts.add_group" in perms:
        pages.append(reverse("accounts:group_add"))

    for page in pages:
        assert (url in client.get(page).text) is linked, page
