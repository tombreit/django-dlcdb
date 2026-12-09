# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The login through LDAP: django-auth-ldap's backend, with its settings from
``LdapConfiguration`` instead of Django's settings.
"""

import ldap
from django_auth_ldap.backend import LDAPBackend
from django_auth_ldap.config import ActiveDirectoryGroupType, LDAPGroupQuery, LDAPSearch, LDAPSettings, PosixGroupType

from .models import LdapConfiguration, is_enabled

# In seconds: a stalled server must not hold a worker. Active Directory returns
# referrals at the domain root, which the bind account can't follow.
CONNECTION_OPTIONS = {ldap.OPT_NETWORK_TIMEOUT: 5, ldap.OPT_TIMEOUT: 10, ldap.OPT_REFERRALS: 0}

# By directory type: the attribute with the account name, and the group type.
ACCOUNT_NAME = {"msad": "sAMAccountName", "openldap": "uid"}
GROUP_TYPE = {"msad": ActiveDirectoryGroupType, "openldap": PosixGroupType}


def ldap_settings(config):
    """django-auth-ldap's settings (its ``AUTH_LDAP_*``), from ``config``."""
    account_name = ACCOUNT_NAME[config.variant]
    superusers = LDAPGroupQuery(config.superuser_group_dn)
    staff = superusers | LDAPGroupQuery(config.staff_group_dn)
    login = staff | LDAPGroupQuery(config.login_group_dn)
    return LDAPSettings(
        defaults={
            "SERVER_URI": config.server_uri,
            "BIND_DN": config.bind_dn,
            "BIND_PASSWORD": config.bind_password,
            "CONNECTION_OPTIONS": CONNECTION_OPTIONS,
            # Users log in with their email address or their account name.
            "USER_SEARCH": LDAPSearch(
                config.users_dn, ldap.SCOPE_SUBTREE, f"(|(mail=%(user)s)({account_name}=%(user)s))"
            ),
            # The default, stated: each login takes the names, the email and the flags from LDAP.
            "ALWAYS_UPDATE_USER": True,
            "USER_ATTR_MAP": {"first_name": "givenName", "last_name": "sn", "email": "mail", "username": account_name},
            "REQUIRE_GROUP": login,
            # LDAP owns Active: a login activates an account that was deactivated in DLCDB.
            "USER_FLAGS_BY_GROUP": {"is_active": login, "is_staff": staff, "is_superuser": superusers},
            # The login group and the flags read their groups by DN, but need the group
            # search too; mirroring finds the user's groups with it.
            "GROUP_TYPE": GROUP_TYPE[config.variant](),
            "GROUP_SEARCH": LDAPSearch(config.groups_dn, ldap.SCOPE_SUBTREE, config.group_filter),
            # Only the ticked groups: their members come from LDAP, and with the
            # membership their permissions and tenants (no FIND_GROUP_PERMS).
            "MIRROR_GROUPS": frozenset(config.mirrored_groups.values_list("name", flat=True)),
        }
    )


class EmailLDAPBackend(LDAPBackend):
    """
    Users log in with their email address or their account name (``USER_SEARCH``);
    either way, their Django user is the one with the entry's email address. The
    stock lookup goes by what was typed in, so an account name would get a second user.

    Django creates a backend object for each login, session and permission check,
    so a change of the LDAP settings applies at the next login, in every worker.
    While LDAP is off, the backend lets no one in and ends the sessions it started.
    """

    @property
    def settings(self):
        # Never the library's own, from Django's settings: they would fall back to ldap://localhost.
        if self._settings is None:
            self._settings = ldap_settings(LdapConfiguration.load())
        return self._settings

    def authenticate(self, request, username=None, password=None, **kwargs):
        config = LdapConfiguration.objects.filter(enabled=True).first()
        # While LDAP is on, an empty bind password is one that can't be decrypted
        # (another SECRET_KEY): never bind anonymously.
        if config is None or not config.bind_password:
            return None
        self._settings = ldap_settings(config)
        return super().authenticate(request, username=username, password=password, **kwargs)

    def get_or_build_user(self, username, ldap_user):
        # ldap_user.attrs is a case-insensitive dict; the lookup is email__iexact (USERNAME_FIELD).
        mail = ldap_user.attrs.get("mail")
        if not mail:
            raise ldap_user.AuthenticationFailed("the LDAP entry has no mail attribute")
        return super().get_or_build_user(mail[0], ldap_user)

    def authenticate_ldap_user(self, ldap_user, password):
        # An account logs in through LDAP or with a password, not both: a password would
        # let it in past LDAP. Only a usable one is removed, because each removal changes
        # the session hash and so ends the user's other sessions.
        user = super().authenticate_ldap_user(ldap_user, password)
        if user is not None and user.has_usable_password():
            user.set_unusable_password()
            user.save(update_fields=["password"])
        return user

    def get_user(self, user_id):
        # One query per request of an LDAP session: the switch only, not the settings.
        if not is_enabled():
            return None
        # Like ModelBackend: a deactivated user's session ends with their next request.
        user = super().get_user(user_id)
        return user if user and user.is_active else None

    def get_group_permissions(self, user, obj=None):
        # Django asks every backend at each failed has_perm, and the library would read
        # its settings for it: a query per check. Permissions come only through DLCDB's
        # groups, which ModelBackend answers for.
        return set()
