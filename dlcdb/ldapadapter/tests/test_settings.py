# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
django-auth-ldap's settings, built from the saved LDAP settings (``backends.ldap_settings``):
who logs in with which flags, the searches, the directory types and the mirrored groups.
"""

import pytest
from django.contrib.auth.models import Group
from django_auth_ldap.config import PosixGroupType

from dlcdb.ldapadapter.backends import ldap_settings
from dlcdb.ldapadapter.models import mirrored_group_ids

pytestmark = pytest.mark.django_db


class _Member:
    """An LDAP user in the groups ``dns``, asked the way LDAPGroupQuery asks."""

    def __init__(self, *dns):
        self.dns = {dn.lower() for dn in dns}

    def _get_groups(self):
        return self

    def is_member_of(self, dn):
        return dn.lower() in self.dns


@pytest.mark.parametrize(
    ("group", "flags"),
    [
        ("login_group_dn", {"is_active"}),
        ("staff_group_dn", {"is_active", "is_staff"}),
        ("superuser_group_dn", {"is_active", "is_staff", "is_superuser"}),
        (None, set()),
    ],
)
def test_the_three_groups_let_users_in_and_set_their_flags(ldap_config, group, flags):
    settings = ldap_settings(ldap_config)
    member = _Member(getattr(ldap_config, group) if group else "cn=others,cn=groups,dc=example,dc=org")

    assert settings.REQUIRE_GROUP.resolve(member) == bool(flags)
    assert {flag for flag, query in settings.USER_FLAGS_BY_GROUP.items() if query.resolve(member)} == flags


def test_users_are_searched_by_email_or_account_name_and_groups_where_the_settings_say(ldap_config):
    settings = ldap_settings(ldap_config)

    assert (settings.SERVER_URI, settings.BIND_DN, settings.BIND_PASSWORD) == (
        "ldaps://dc.example.org",
        "cn=bind,cn=users,dc=example,dc=org",
        "bind-s3cret",
    )
    assert settings.USER_SEARCH.base_dn == "cn=users,dc=example,dc=org"
    assert settings.USER_SEARCH.filterstr == "(|(mail=%(user)s)(sAMAccountName=%(user)s))"
    assert settings.USER_ATTR_MAP["username"] == "sAMAccountName"
    assert (settings.GROUP_SEARCH.base_dn, settings.GROUP_SEARCH.filterstr) == (
        "cn=groups,dc=example,dc=org",
        "(objectClass=group)",
    )


def test_openldap_has_the_account_name_in_uid_and_posix_groups(ldap_config):
    ldap_config.variant = "openldap"

    settings = ldap_settings(ldap_config)

    assert settings.USER_SEARCH.filterstr == "(|(mail=%(user)s)(uid=%(user)s))"
    assert settings.USER_ATTR_MAP["username"] == "uid"
    assert isinstance(settings.GROUP_TYPE, PosixGroupType)


def test_only_the_ticked_groups_are_mirrored(ldap_config):
    assert not ldap_settings(ldap_config).MIRROR_GROUPS

    ldap_config.mirrored_groups.add(Group.objects.create(name="helpdesk"))
    Group.objects.create(name="local")

    assert ldap_settings(ldap_config).MIRROR_GROUPS == {"helpdesk"}


def test_with_ldap_off_no_group_counts_as_mirrored_and_the_ticks_are_kept(ldap_config):
    helpdesk = Group.objects.create(name="helpdesk")
    ldap_config.mirrored_groups.add(helpdesk)
    assert mirrored_group_ids() == {helpdesk.pk}

    ldap_config.enabled = False
    ldap_config.save()

    assert mirrored_group_ids() == set()
    assert list(ldap_config.mirrored_groups.all()) == [helpdesk]
