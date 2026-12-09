# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
DLCDB's wrapper around python-ldap and django-auth-ldap: the LDAP settings
(Settings › LDAP, ``LdapConfiguration``), the login through LDAP
(``backends.EmailLDAPBackend``), and the group search and the Test (``directory``).

- Nothing outside this app imports ``ldap`` or ``django_auth_ldap``. The other apps
  ask through the functions in ``models.py`` (``is_enabled``, ``is_ldap_account``,
  ``mirrored_group_ids``, ``set_mirrored``) and in ``directory.py`` (``group_names``,
  which raises ``LdapSearchFailed``). Dependencies run one way: ``accounts`` →
  ``ldapadapter`` → ``core``.
- The modules without UI (``models.py``, ``backends.py``, ``directory.py``) import
  no DLCDB app except ``dlcdb.core.models``; the user model comes through
  ``get_user_model()``. The UI (forms, views, templates, navigation) uses ``theme``,
  ``journal`` and ``core.utils``, like every app.
- Our classes are ``Ldap…``; the library's ``LDAP…`` names appear only in this app.
  No module is named ``ldap.py``: it would shadow python-ldap.
"""
