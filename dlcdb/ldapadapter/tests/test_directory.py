# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""The group search for the LDAP groups list, against a stand-in for python-ldap's connection."""

import ldap
import pytest

from dlcdb.ldapadapter.backends import CONNECTION_OPTIONS
from dlcdb.ldapadapter.directory import LdapSearchFailed, group_names

pytestmark = pytest.mark.django_db


class FakeConnection:
    """Answers the search with ``results`` (python-ldap's format), or raises ``error`` at the bind."""

    def __init__(self, results=(), error=None):
        self.results, self.error = list(results), error
        self.options, self.calls = {}, []

    def set_option(self, option, value):
        self.options[option] = value

    def simple_bind_s(self, who, cred):
        self.calls.append(("bind", who, cred))
        if self.error:
            raise self.error

    def search_s(self, base, scope, filterstr, attrlist):
        self.calls.append(("search", base, scope, filterstr, attrlist))
        return self.results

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
