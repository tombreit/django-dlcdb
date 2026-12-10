# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

from django.urls import path

from . import views

app_name = "journal"

urlpatterns = [
    path("", views.journal_index, name="index"),
    path("cleanup/", views.journal_cleanup, name="cleanup"),
    path("cleanup/old/", views.journal_cleanup_old, name="cleanup_old"),
    path("<int:pk>/", views.journal_detail, name="detail"),
]
