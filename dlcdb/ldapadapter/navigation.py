# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.utils.translation import gettext_lazy as _

nav_entries = [
    {
        "slot": "nav_settings",
        "order": 40,
        "label": _("LDAP"),
        "group": "access",
        "description": _("Log in with the accounts of a directory: the server, and the groups that let users in"),
        "search_terms": _("Active Directory, AD, Univention, OpenLDAP, directory, login, bind"),
        "icon": "bi bi-diagram-3",
        "url": "ldapadapter:configuration",
        # Not a permission, which the group pages would offer: whoever changes these
        # settings could point DLCDB at their own directory and log in as a superuser.
        "superuser_only": True,
    },
]
