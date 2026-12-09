# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The LDAP backend: when it asks LDAP at all, which Django user an LDAP login gets
(whether the email or the account name was typed in), what it does to a local
password, and whether its session still gets the user.
"""

from types import SimpleNamespace
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django_auth_ldap.backend import LDAPBackend, _LDAPUser

from dlcdb.ldapadapter.backends import EmailLDAPBackend
from dlcdb.ldapadapter.models import LdapConfiguration

pytestmark = pytest.mark.django_db


def _entry(**attrs):
    return SimpleNamespace(attrs=attrs, AuthenticationFailed=_LDAPUser.AuthenticationFailed)


@pytest.fixture
def ada():
    # Created on New user before the first LDAP login, the email in lower case.
    return get_user_model().objects.create_user(email="ada@example.com", username="ada")


@pytest.fixture
def library_login():
    """django-auth-ldap's login, which would contact the server."""
    with mock.patch.object(LDAPBackend, "authenticate", autospec=True, return_value=None) as authenticate:
        yield authenticate


def test_a_login_asks_ldap_with_the_saved_settings(ldap_config, library_login):
    backend = EmailLDAPBackend()

    backend.authenticate(None, username="ada", password="ldap")

    library_login.assert_called_once()
    assert backend.settings.BIND_PASSWORD == "bind-s3cret"


def test_while_ldap_is_off_a_login_doesnt_ask_ldap(ldap_config, library_login):
    ldap_config.enabled = False
    ldap_config.save()

    assert EmailLDAPBackend().authenticate(None, username="ada", password="ldap") is None
    library_login.assert_not_called()


def test_without_a_readable_bind_password_a_login_doesnt_ask_ldap(ldap_config, library_login, settings):
    settings.SECRET_KEY = "another-secret-key-for-this-test"

    assert EmailLDAPBackend().authenticate(None, username="ada", password="ldap") is None
    library_login.assert_not_called()


def test_an_account_name_login_finds_the_user_by_the_entrys_email(ada):
    user, built = EmailLDAPBackend().get_or_build_user("alovelace", _entry(mail=["Ada@Example.com"]))

    assert (user, built) == (ada, False)


def test_a_new_ldap_user_is_built_with_the_entrys_email():
    user, built = EmailLDAPBackend().get_or_build_user("alovelace", _entry(mail=["ada@example.com"]))

    assert built
    assert user.email == "ada@example.com"


def test_an_entry_without_mail_fails_the_login():
    with pytest.raises(_LDAPUser.AuthenticationFailed):
        EmailLDAPBackend().get_or_build_user("alovelace", _entry())


def test_a_login_through_ldap_removes_a_local_password(ada):
    ada.set_password("local")
    ada.save()

    assert EmailLDAPBackend().authenticate_ldap_user(SimpleNamespace(authenticate=lambda password: ada), "ldap") == ada

    ada.refresh_from_db()
    assert not ada.has_usable_password()


def test_a_login_through_ldap_keeps_the_other_sessions_of_an_account_without_a_password(ada):
    # Each set_unusable_password() changes the session hash, which ends the user's other sessions.
    session_hash = ada.get_session_auth_hash()

    EmailLDAPBackend().authenticate_ldap_user(SimpleNamespace(authenticate=lambda password: ada), "ldap")

    ada.refresh_from_db()
    assert ada.get_session_auth_hash() == session_hash


@pytest.mark.usefixtures("ldap_config")
def test_a_deactivated_user_loses_their_ldap_session(ada):
    # Django loads a session's user through the backend that logged them in.
    assert EmailLDAPBackend().get_user(ada.pk) == ada

    ada.is_active = False
    ada.save()

    assert EmailLDAPBackend().get_user(ada.pk) is None


def test_switching_ldap_off_ends_the_ldap_sessions(ldap_config, ada):
    LdapConfiguration.objects.update(enabled=False)

    assert EmailLDAPBackend().get_user(ada.pk) is None


@pytest.mark.usefixtures("ldap_config")
def test_a_permission_check_costs_no_query(ada, django_assert_num_queries):
    # Django asks every backend at each failed has_perm.
    with django_assert_num_queries(0):
        assert not EmailLDAPBackend().has_perm(ada, "core.view_device")
