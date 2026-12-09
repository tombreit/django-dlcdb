# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The group search for the LDAP groups list and the Test on Settings › LDAP, against
a stand-in for python-ldap's connection.
"""

import ldap
import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from dlcdb.ldapadapter.backends import CONNECTION_OPTIONS
from dlcdb.ldapadapter.directory import LdapSearchFailed, check, group_names

pytestmark = pytest.mark.django_db


class FakeConnection:
    """
    Answers a search with ``results`` (python-ldap's format), by filter if a dict; a
    compare with whether the group DN is in ``member_of``; raises ``error`` at the bind.
    """

    def __init__(self, results=(), member_of=(), error=None):
        self.results, self.member_of, self.error = results, set(member_of), error
        self.options, self.calls = {}, []

    def set_option(self, option, value):
        self.options[option] = value

    def simple_bind_s(self, who, cred):
        self.calls.append(("bind", who, cred))
        if self.error:
            raise self.error

    def search_s(self, base, scope, filterstr, attrlist):
        self.calls.append(("search", base, scope, filterstr, attrlist))
        return self.results.get(filterstr, []) if isinstance(self.results, dict) else list(self.results)

    def compare_s(self, dn, attr, value):
        return dn in self.member_of

    def unbind_s(self):
        self.calls.append(("unbind",))


@pytest.fixture
def directory(monkeypatch):
    """Point ``ldap.initialize`` at a ``FakeConnection`` made from the given arguments."""

    def _directory(**kwargs):
        connection = FakeConnection(**kwargs)
        monkeypatch.setattr(ldap, "initialize", lambda uri, **_: connection)
        return connection

    return _directory


def test_the_names_come_as_ldap_returns_them_and_only_the_names_are_asked_for(ldap_config, directory):
    connection = directory(
        results=[
            ("CN=Helpdesk,OU=Groups,DC=example,DC=org", {"cn": [b"Helpdesk"]}),
            # The same name in another OU: one DLCDB group.
            ("CN=Helpdesk,OU=Old,DC=example,DC=org", {"cn": [b"Helpdesk"]}),
            ("CN=Grün,OU=Groups,DC=example,DC=org", {"cn": ["Grün".encode()]}),
            # A referral, which Active Directory returns at the domain root.
            (None, ["ldaps://example.org/DC=example,DC=org"]),
        ]
    )

    assert group_names() == {"Helpdesk", "Grün"}
    assert connection.calls == [
        ("bind", ldap_config.bind_dn, "bind-s3cret"),
        ("search", ldap_config.groups_dn, ldap.SCOPE_SUBTREE, "(objectClass=group)", ["cn"]),
        ("unbind",),
    ]
    assert connection.options == CONNECTION_OPTIONS


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ldap.SERVER_DOWN({"desc": "Can't contact LDAP server"}), "Can't contact LDAP server"),
        (ldap.INVALID_CREDENTIALS({"desc": "Invalid credentials"}), "Invalid credentials"),
        (ldap.SIZELIMIT_EXCEEDED({"desc": "Size limit exceeded"}), "narrow the group filter"),
    ],
)
def test_a_failed_search_says_why_and_unbinds(ldap_config, directory, error, message):
    connection = directory(error=error)

    with pytest.raises(LdapSearchFailed, match=message):
        group_names()

    assert connection.calls[-1] == ("unbind",)


def test_an_unreadable_bind_password_never_binds_anonymously(ldap_config, directory):
    ldap_config.bind_password = ""
    ldap_config.save()
    connection = directory()

    with pytest.raises(LdapSearchFailed, match="bind password"):
        group_names()

    assert connection.calls == []


ADA = "CN=Ada Lovelace,CN=Users,DC=example,DC=org"
ADA_ENTRY = (ADA, {"mail": [b"Ada@example.com"], "sAMAccountName": [b"ada"], "givenName": [b"Ada"]})
GROUPS = {
    "(objectClass=group)": [("CN=Helpdesk,DC=example,DC=org", {"cn": [b"Helpdesk"]})] * 3,
    # django-auth-ldap searches with the DN in lower case.
    f"(&(objectClass=group)(member={ADA.lower()}))": [
        ("CN=Helpdesk,DC=example,DC=org", {"cn": [b"Helpdesk"]}),
        ("CN=dlcdb,CN=Groups,DC=example,DC=org", {"cn": [b"dlcdb"]}),
    ],
}


def test_the_check_without_a_user_binds_and_counts_the_groups(ldap_config, directory):
    directory(results=GROUPS)

    assert check(ldap_config, "") == {"group_count": 1, "username": ""}


def test_the_check_shows_what_a_login_would_get_and_changes_nothing(ldap_config, directory):
    helpdesk = Group.objects.create(name="Helpdesk")
    ldap_config.mirrored_groups.add(helpdesk)
    users = get_user_model().objects
    ada = users.create_user(email="ada@example.com", username="alovelace", password="local")
    taken = users.create_user(email="other@example.com", username="ada")
    connection = directory(
        results={**GROUPS, "(|(mail=ada)(sAMAccountName=ada))": [ADA_ENTRY]},
        member_of=[ldap_config.login_group_dn],
    )

    result = check(ldap_config, "ada")

    assert result == {
        "group_count": 1,
        "username": "ada",
        "dn": ADA.lower(),
        "mail": "Ada@example.com",
        "may_log_in": True,
        "staff": False,
        "superuser": False,
        "groups": [("dlcdb", False), ("Helpdesk", True)],
        "account": ada,
        "account_name": "ada",
        "account_name_taken_by": taken,
    }
    # No login: the local password stays, no group is mirrored.
    ada.refresh_from_db()
    assert ada.has_usable_password()
    assert not ada.groups.exists()
    assert [call for call in connection.calls if call[0] == "unbind"] == [("unbind",), ("unbind",)]


def test_the_check_of_an_unknown_user_finds_no_entry(ldap_config, directory):
    directory(results=GROUPS)

    assert "dn" not in check(ldap_config, "nobody")
