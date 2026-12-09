# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
A text field stored encrypted, for the secrets DLCDB sends elsewhere (the HR API
token): a copy of the database reveals them only together with the secret key.
"""

import base64
import logging

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.db import models
from django.utils.crypto import salted_hmac

logger = logging.getLogger(__name__)

# Derives the keys, so they differ from every other use of the secret key (sessions,
# signed values). Never change it: every stored secret would become unreadable.
KEY_SALT = "dlcdb.core.models.fields.EncryptedTextField"


def _fernet():
    """Encrypts with SECRET_KEY; decrypts with it or one of SECRET_KEY_FALLBACKS."""
    return MultiFernet(
        [
            Fernet(base64.urlsafe_b64encode(salted_hmac(KEY_SALT, "", secret=key, algorithm="sha256").digest()))
            for key in [settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS]
        ]
    )


def encrypt(value):
    return _fernet().encrypt(value.encode()).decode() if value else value


def decrypt(value):
    """The plain value, or ``None`` if none of the keys decrypts it."""
    try:
        return _fernet().decrypt(value).decode() if value else value
    except InvalidToken:
        return None


class EncryptedTextField(models.TextField):
    """
    Plain in Python, encrypted in the database (Fernet); empty stays empty. A value
    none of the keys decrypts (a new SECRET_KEY without the old one in
    SECRET_KEY_FALLBACKS, a database from another instance) reads as empty and logs
    a warning: its page asks for it again, and the next save drops it.

    Lookups would compare the encrypted value: filter only for empty.
    """

    def from_db_value(self, value, expression, connection):
        plain = decrypt(value)
        if plain is None:
            logger.warning("%s can't be decrypted with SECRET_KEY or SECRET_KEY_FALLBACKS: it counts as not set.", self)
            return ""
        return plain

    def get_db_prep_save(self, value, connection):
        return super().get_db_prep_save(encrypt(value), connection)
