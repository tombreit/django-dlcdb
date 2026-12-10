# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Password reset by mail, with Django's views and our templates: local accounts only.
LDAP accounts have no usable password, and Django mails none to them.
"""

import re

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse

pytestmark = pytest.mark.django_db

URL = reverse("password_reset")


def test_the_login_page_links_the_password_reset(client):
    assert URL in client.get(reverse("login")).content.decode()


def test_a_local_account_resets_its_password_by_mail(client):
    get_user_model().objects.create_user(email="local@example.com", username="local", password="old-pw")

    response = client.post(URL, {"email": "local@example.com"})

    assert response.url == reverse("password_reset_done")
    [message] = mail.outbox
    assert message.to == ["local@example.com"]
    # The link sets the token in the session and redirects to the form without it.
    form_url = client.get(re.search(r"https?://[^/\s]+(/accounts/reset/\S+)", message.body)[1]).url
    response = client.post(form_url, {"new_password1": "a-new-Passw0rd", "new_password2": "a-new-Passw0rd"})
    assert response.url == reverse("password_reset_complete")
    assert client.login(username="local@example.com", password="a-new-Passw0rd")


def test_an_ldap_account_gets_no_mail(client):
    get_user_model().objects.create_user(email="ldap@example.com", username="ldap", password=None)

    response = client.post(URL, {"email": "ldap@example.com"})

    assert response.url == reverse("password_reset_done")
    assert not mail.outbox
