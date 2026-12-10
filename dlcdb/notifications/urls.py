# SPDX-FileCopyrightText: 2026 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("<int:pk>/delete/", views.delete, name="delete"),
    path("<int:pk>/toggle/", views.toggle, name="toggle"),
    path("<int:pk>/trigger/", views.trigger, name="trigger"),
    path("email/", views.email_configuration, name="email_configuration"),
    path("email/test/", views.send_test_email, name="send_test_email"),
    path("", views.index, name="index"),
]
