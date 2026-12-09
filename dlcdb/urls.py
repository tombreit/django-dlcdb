# SPDX-FileCopyrightText: 2024 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path, reverse_lazy
from django.views.generic.base import RedirectView
from django.views.i18n import set_language

from dlcdb.accounts.forms import LoginForm
from dlcdb.core.views import error_views, media_views
from dlcdb.organization import views as organization_views
from dlcdb.theme import views as theme_views

admin.site.site_header = "DLCDB Admin"
admin.site.site_title = "DLCDB Admin"
admin.site.index_title = "DLCDB Administration"
admin.site.enable_nav_sidebar = False
admin.site.login_form = LoginForm
admin.site.logout_template = "accounts/logout.html"

media_prefix = settings.MEDIA_URL.lstrip("/")


urlpatterns = [
    path("_500/", error_views.raise_test_error),  # Superusers: check that ADMINS get error mails
    path("core/", include("dlcdb.core.urls")),
    path("dashboard/", include("dlcdb.dashboard.urls")),
    path("inventory/", include("dlcdb.inventory.urls")),
    path("licenses/", include("dlcdb.licenses.urls")),
    path("lending/", include("dlcdb.lending.urls")),
    path("notifications/", include("dlcdb.notifications.urls")),
    path("assets/", include("dlcdb.assets.urls")),
    path("rooms/", include("dlcdb.rooms.urls")),
    path("tenants/", include("dlcdb.tenants.urls")),
    path("persons/", include("dlcdb.persons.urls")),
    path("dataexchange/", include("dlcdb.dataexchange.urls")),
    path("journal/", include("dlcdb.journal.urls")),
    path("ldapadapter/", include("dlcdb.ldapadapter.urls")),
    path("organization/", include("dlcdb.organization.urls")),
    path("theme/", include("dlcdb.theme.urls")),
    path("settings/", theme_views.settings_index, name="settings"),
    path("smallstuff/", include("dlcdb.smallstuff.urls")),
    path("api/v2/", include("dlcdb.api.urls")),
    # Public: the language switcher shows on the login page too.
    path("i18n/setlang/", login_not_required(set_language), name="set_language"),
    path("favicon.ico", organization_views.favicon),
    # Uploaded and generated files, behind the login except for the regulations.
    path(f"{media_prefix}{media_views.PUBLIC_MEDIA_DIRECTORY}/<path:path>", media_views.public_media),
    path(f"{media_prefix}<path:path>", media_views.media),
    # The admin sends anonymous visitors here; query_string keeps their ?next=.
    path(
        "admin/login/",
        login_not_required(RedirectView.as_view(url=reverse_lazy("login"), query_string=True)),
        name="login",
    ),
    path("admin/logout/", RedirectView.as_view(url=reverse_lazy("logout")), name="logout"),
    # Ahead of the auth URLs: their login view, but with the email-or-username login form.
    path("accounts/login/", LoginView.as_view(authentication_form=LoginForm)),
    # Public: logging out with an expired session still shows the logged-out page.
    path("accounts/logout/", login_not_required(LogoutView.as_view())),
    path("accounts/", include("django.contrib.auth.urls")),
    path("accounts/", include("dlcdb.accounts.urls")),
    path("admin/", admin.site.urls),
    path("", RedirectView.as_view(url=reverse_lazy("dashboard:index")), name="dashboard"),
]

if settings.DEBUG:
    import debug_toolbar

    urlpatterns = [
        path("__debug__/", include(debug_toolbar.urls)),
    ] + urlpatterns
