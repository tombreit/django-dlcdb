# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.contrib.auth import BACKEND_SESSION_KEY
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from dlcdb.theme.settings_page import settings_page

from . import directory
from .forms import LdapConfigurationForm
from .models import LdapConfiguration

# What the session of a login through LDAP stores (AUTHENTICATION_BACKENDS).
BACKEND = "dlcdb.ldapadapter.backends.EmailLDAPBackend"


# Keeps the bind password out of error reports.
@sensitive_post_parameters("bind_password")
def configuration(request):
    """Settings › LDAP, for superusers only: see ``LdapConfiguration``."""
    _superusers_only(request)
    return settings_page(
        request,
        LdapConfigurationForm,
        icon="bi-diagram-3",
        template="ldapadapter/configuration.html",
        form_kwargs={"via_ldap": request.session.get(BACKEND_SESSION_KEY) == BACKEND},
    )


@require_POST
@sensitive_post_parameters("bind_password")
def check(request):
    """
    The Test on Settings › LDAP (htmx): the values in the form, saved or not, also
    while LDAP is off. They are checked as if it were on, since a login needs them
    all; an empty password field means the stored password, as at Save, unless the
    server URI changed. Returns the result card; nothing is saved.
    """
    _superusers_only(request)
    data = request.POST.copy()
    data["enabled"] = "on"
    form = LdapConfigurationForm(data, instance=LdapConfiguration.load())
    context = {"form": form}
    if form.is_valid():
        try:
            context["result"] = directory.check(form.instance, request.POST.get("user", "").strip())
        except directory.LdapSearchFailed as error:
            context["failure"] = str(error)
    return TemplateResponse(request, "ldapadapter/includes/_check_result.html", context)


def _superusers_only(request):
    if not request.user.is_superuser:
        raise PermissionDenied(_("Only superusers may open the LDAP settings."))
