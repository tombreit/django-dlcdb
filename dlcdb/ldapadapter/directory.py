# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""Reading the directory outside a login: the groups to mirror, for the LDAP groups list."""

import ldap
from django.utils.translation import gettext as _
from django_auth_ldap.config import LDAPSearch

from .backends import CONNECTION_OPTIONS, GROUP_TYPE
from .models import LdapConfiguration


class LdapSearchFailed(Exception):
    """The directory couldn't be searched; the message says why, for the page."""


def group_names():
    """
    The names of the groups the group search finds, read as mirroring reads them
    (``LDAPSearch``, the group type's name attribute): exactly as LDAP returns them,
    since mirroring compares them case-sensitively. Asks for the name attribute
    only: otherwise every group's member list comes along.
    """
    config = LdapConfiguration.load()
    # Never bind anonymously: an empty password is one that can't be decrypted.
    if not config.bind_password:
        raise LdapSearchFailed(_("The bind password can't be read: enter it again on Settings › LDAP."))
    group_type = GROUP_TYPE[config.variant]()
    search = LDAPSearch(config.groups_dn, ldap.SCOPE_SUBTREE, config.group_filter, [group_type.name_attr])

    connection = _connect(config)
    try:
        connection.simple_bind_s(config.bind_dn, config.bind_password)
        results = search.execute(connection)
    except ldap.SIZELIMIT_EXCEEDED as error:
        # Active Directory returns at most 1000 entries to a search without paging.
        raise LdapSearchFailed(
            _("The group search finds more groups than the server returns: narrow the group filter on Settings › LDAP.")
        ) from error
    except ldap.LDAPError as error:
        raise LdapSearchFailed(_("The LDAP server answers: %(reason)s.") % {"reason": _reason(error)}) from error
    finally:
        connection.unbind_s()
    return set(filter(None, map(group_type.group_name_from_info, results)))


def _connect(config):
    connection = ldap.initialize(config.server_uri, bytes_mode=False)
    for option, value in CONNECTION_OPTIONS.items():
        connection.set_option(option, value)
    return connection


def _reason(error):
    """python-ldap's description of ``error``, e.g. "Can't contact LDAP server"."""
    details = error.args[0] if error.args and isinstance(error.args[0], dict) else {}
    return details.get("desc", type(error).__name__)
