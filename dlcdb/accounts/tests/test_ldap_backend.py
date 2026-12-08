# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Which Django user an LDAP login gets, whether the email or the account name was typed
in, what it does to a local password, and whether its session still gets it.
"""

from types import SimpleNamespace

import pytest

pytest.importorskip("django_auth_ldap", reason="django-auth-ldap comes with the `ldap` extra")

from django_auth_ldap.backend import _LDAPUser

from dlcdb.accounts.ldap_backends import EmailLDAPBackend
from dlcdb.accounts.models import CustomUser


def _entry(**attrs):
    return SimpleNamespace(attrs=attrs, AuthenticationFailed=_LDAPUser.AuthenticationFailed)


@pytest.mark.django_db
def test_an_account_name_login_finds_the_user_by_the_entrys_email():
    # Created on New user before the first LDAP login, the email in lower case.
    ada = CustomUser.objects.create_user(email="ada@example.com", username="ada")

    user, built = EmailLDAPBackend().get_or_build_user("alovelace", _entry(mail=["Ada@Example.com"]))

    assert (user, built) == (ada, False)


@pytest.mark.django_db
def test_a_new_ldap_user_is_built_with_the_entrys_email():
    user, built = EmailLDAPBackend().get_or_build_user("alovelace", _entry(mail=["ada@example.com"]))

    assert built
    assert user.email == "ada@example.com"


def test_an_entry_without_mail_fails_the_login():
    with pytest.raises(_LDAPUser.AuthenticationFailed):
        EmailLDAPBackend().get_or_build_user("alovelace", _entry())


@pytest.mark.django_db
def test_a_login_through_ldap_removes_a_local_password():
    ada = CustomUser.objects.create_user(email="ada@example.com", username="ada", password="local")

    assert EmailLDAPBackend().authenticate_ldap_user(SimpleNamespace(authenticate=lambda password: ada), "ldap") == ada

    ada.refresh_from_db()
    assert not ada.has_usable_password()


@pytest.mark.django_db
def test_a_login_through_ldap_keeps_the_other_sessions_of_an_account_without_a_password():
    # Each set_unusable_password() changes the session hash, which ends the user's other sessions.
    ada = CustomUser.objects.create_user(email="ada@example.com", username="ada")
    session_hash = ada.get_session_auth_hash()

    EmailLDAPBackend().authenticate_ldap_user(SimpleNamespace(authenticate=lambda password: ada), "ldap")

    ada.refresh_from_db()
    assert ada.get_session_auth_hash() == session_hash


@pytest.mark.django_db
def test_a_deactivated_user_loses_their_ldap_session():
    # Django loads a session's user through the backend that logged them in.
    ada = CustomUser.objects.create_user(email="ada@example.com", username="ada")
    assert EmailLDAPBackend().get_user(ada.pk) == ada

    ada.is_active = False
    ada.save()

    assert EmailLDAPBackend().get_user(ada.pk) is None
