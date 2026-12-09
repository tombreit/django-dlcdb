# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

import pytest

from dlcdb.ldapadapter.models import LdapConfiguration


@pytest.fixture
def ldap_config(db):
    """LDAP switched on, every field set."""
    config = LdapConfiguration.load()
    config.enabled = True
    config.server_uri = "ldaps://dc.example.org"
    config.bind_dn = "cn=bind,cn=users,dc=example,dc=org"
    config.bind_password = "bind-s3cret"
    config.users_dn = "cn=users,dc=example,dc=org"
    config.groups_dn = "cn=groups,dc=example,dc=org"
    config.group_filter = "(objectClass=group)"
    config.login_group_dn = "cn=dlcdb,cn=groups,dc=example,dc=org"
    config.staff_group_dn = "cn=dlcdb-staff,cn=groups,dc=example,dc=org"
    config.superuser_group_dn = "cn=dlcdb-admin,cn=groups,dc=example,dc=org"
    config.full_clean()
    config.save()
    return config
