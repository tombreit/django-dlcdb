# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Settings › Email: superusers only, the password never in the browser, the
default mailer sending through the saved server, and the test mail.
"""

import pytest
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core import mail
from django.forms.models import model_to_dict
from django.test import override_settings
from django.urls import reverse

from dlcdb.notifications.backends import TIMEOUT
from dlcdb.notifications.forms import EmailConfigurationForm
from dlcdb.notifications.models import EmailConfiguration

pytestmark = pytest.mark.django_db

URL = reverse("notifications:email_configuration")
TEST_URL = reverse("notifications:send_test_email")

# The test runner replaces every mailer with locmem; these tests need the real one.
PAGE_MAILER = override_settings(MAILERS={"default": {"BACKEND": "dlcdb.notifications.backends.EmailBackend"}})


@pytest.fixture
def superuser_client(client):
    client.force_login(
        get_user_model().objects.create_superuser(email="root@example.com", username="root", password="local")
    )
    return client


@pytest.fixture
def email_config(db):
    config = EmailConfiguration.load()
    config.host = "smtp.example.org"
    config.port = 587
    config.use_tls = True
    config.username = "dlcdb"
    config.password = "smtp-s3cret"
    config.save()
    return config


def _post(client, config, **fields):
    """The saved settings with ``fields`` changed; the password field empty, as the page sends it."""
    data = {**model_to_dict(config, fields=EmailConfigurationForm.Meta.fields), "password": "", **fields}
    return client.post(URL, {name: value for name, value in data.items() if value is not False})


@PAGE_MAILER
def test_without_settings_mail_goes_where_django_sends_it_by_default():
    mailer = mail.mailers.default

    assert (mailer.host, mailer.port, mailer.use_tls, mailer.use_ssl) == ("localhost", 25, False, False)


@PAGE_MAILER
@pytest.mark.usefixtures("email_config")
def test_mail_goes_through_the_saved_server():
    mailer = mail.mailers.default

    assert (mailer.host, mailer.port, mailer.use_tls, mailer.timeout) == ("smtp.example.org", 587, True, TIMEOUT)
    assert (mailer.username, mailer.password) == ("dlcdb", "smtp-s3cret")


def test_only_superusers_open_the_page(client, make_user):
    client.force_login(make_user("notifications.view_message", is_staff=True))

    assert client.get(URL).status_code == 403
    assert client.post(URL, {"host": "smtp.evil.example.net", "port": 25}).status_code == 403
    assert client.post(TEST_URL).status_code == 403
    assert EmailConfiguration.load().host == "localhost"


@pytest.mark.usefixtures("email_config")
def test_the_stored_password_never_reaches_the_browser(superuser_client):
    content = superuser_client.get(URL).content.decode()

    assert "smtp-s3cret" not in content
    assert f'placeholder="{EmailConfigurationForm.PASSWORD_MASK}"' in content


def test_an_empty_password_field_keeps_the_password(superuser_client, email_config):
    _post(superuser_client, email_config, port=25)

    assert (EmailConfiguration.load().port, EmailConfiguration.load().password) == (25, "smtp-s3cret")


def test_a_changed_host_needs_the_password_again(superuser_client, email_config):
    response = _post(superuser_client, email_config, host="smtp.evil.example.net")

    assert "password" in response.context["form"].errors
    assert EmailConfiguration.load().host == "smtp.example.org"


def test_starttls_and_ssl_exclude_each_other(superuser_client, email_config):
    response = _post(superuser_client, email_config, use_ssl=True)

    assert "use_ssl" in response.context["form"].errors


def test_the_test_mail_goes_to_the_superuser(superuser_client):
    response = superuser_client.post(TEST_URL)

    assert response.url == URL
    assert mail.outbox[0].to == ["root@example.com"]
    assert [str(message) for message in get_messages(response.wsgi_request)] == ["Test mail sent to root@example.com."]


@PAGE_MAILER
def test_a_failed_test_mail_shows_the_error(superuser_client, email_config):
    # Nothing listens on port 1: the connection is refused at once.
    email_config.host, email_config.port, email_config.use_tls = "127.0.0.1", 1, False
    email_config.save()

    response = superuser_client.post(TEST_URL)

    [message] = get_messages(response.wsgi_request)
    assert message.level == messages.ERROR
    assert str(message).startswith("The test mail failed: ")
