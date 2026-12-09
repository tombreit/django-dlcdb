# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.urls import path

from . import views

app_name = "ldapadapter"

urlpatterns = [
    path("", views.configuration, name="configuration"),
    path("check/", views.check, name="check"),
]
