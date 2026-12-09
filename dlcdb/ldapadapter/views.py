# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.contrib.auth import BACKEND_SESSION_KEY
from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters

from dlcdb.theme.settings_page import settings_page

from .forms import LdapConfigurationForm

# What the session of a login through LDAP stores (AUTHENTICATION_BACKENDS).
BACKEND = "dlcdb.ldapadapter.backends.EmailLDAPBackend"


# Keeps the bind password out of error reports.
@sensitive_post_parameters("bind_password")
def configuration(request):
    """Settings › LDAP, for superusers only: see ``LdapConfiguration``."""
    if not request.user.is_superuser:
        raise PermissionDenied(_("Only superusers may open the LDAP settings."))
    return settings_page(
        request,
        LdapConfigurationForm,
        icon="bi-diagram-3",
        form_kwargs={"via_ldap": request.session.get(BACKEND_SESSION_KEY) == BACKEND},
    )
