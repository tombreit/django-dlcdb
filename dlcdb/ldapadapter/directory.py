# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Reading the directory outside a login: the groups to mirror, for the LDAP groups
list, and the Test on Settings › LDAP.
"""

import ldap
from django.contrib.auth import get_user_model
from django.utils.translation import gettext as _
from django_auth_ldap.backend import _LDAPUser
from django_auth_ldap.config import LDAPSearch

from .backends import CONNECTION_OPTIONS, GROUP_TYPE, EmailLDAPBackend, ldap_settings
from .models import LdapConfiguration


class LdapSearchFailed(Exception):
    """The directory couldn't be searched; the message says why, for the page."""


def group_names(config=None):
    """
    The names of the groups the group search finds, read as mirroring reads them
    (``LDAPSearch``, the group type's name attribute): exactly as LDAP returns them,
    since mirroring compares them case-sensitively. Asks for the name attribute
    only: otherwise every group's member list comes along.

    ``config``: the saved settings, or unsaved ones to test.
    """
    if config is None:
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


def check(config, username):
    """
    Settings › LDAP's Test of ``config``, saved or not: the bind and the number of
    groups the group search finds; with a ``username``, what its login would get.
    Read through django-auth-ldap's ``_LDAPUser`` like a login, without one:
    ``populate_user`` would save the user and mirror its groups.
    """
    result = {"group_count": len(group_names(config)), "username": username}
    if not username:
        return result
    settings = ldap_settings(config)
    backend = EmailLDAPBackend()
    backend._settings = settings
    ldap_user = _LDAPUser(backend, username=username)
    try:
        # None for no entry or several; the library journals a failed search.
        if ldap_user.dn is None:
            return result
        mail = ldap_user.attrs.get("mail", [None])[0]
        account_name = ldap_user.attrs.get(settings.USER_ATTR_MAP["username"], [None])[0]
        result |= {
            "dn": ldap_user.dn,
            "mail": mail,
            "may_log_in": settings.REQUIRE_GROUP.resolve(ldap_user),
            "staff": settings.USER_FLAGS_BY_GROUP["is_staff"].resolve(ldap_user),
            "superuser": settings.USER_FLAGS_BY_GROUP["is_superuser"].resolve(ldap_user),
            "groups": [
                (name, name in settings.MIRROR_GROUPS) for name in sorted(ldap_user.group_names, key=str.casefold)
            ],
        }
    except ldap.LDAPError as error:
        raise LdapSearchFailed(_("The LDAP server answers: %(reason)s.") % {"reason": _reason(error)}) from error
    finally:
        if ldap_user._connection is not None:
            ldap_user._connection.unbind_s()

    # The login takes the account with the entry's email, and gives it the account name.
    users = get_user_model().objects
    result["account"] = users.filter(email__iexact=mail).first() if mail else None
    result["account_name"] = account_name
    result["account_name_taken_by"] = (
        users.filter(username=account_name).exclude(email__iexact=mail or "").first() if account_name else None
    )
    return result


def _connect(config):
    connection = ldap.initialize(config.server_uri, bytes_mode=False)
    for option, value in CONNECTION_OPTIONS.items():
        connection.set_option(option, value)
    return connection


def _reason(error):
    """python-ldap's description of ``error``, e.g. "Can't contact LDAP server"."""
    details = error.args[0] if error.args and isinstance(error.args[0], dict) else {}
    return details.get("desc", type(error).__name__)
