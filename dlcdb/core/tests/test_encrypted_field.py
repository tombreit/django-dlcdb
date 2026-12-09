# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
The encrypting field, on the HR API token: stored encrypted, read plain, and what a
change of the secret key does to it.
"""

import pytest
from django.db.models import TextField
from django.db.models.functions import Cast

from dlcdb.dataexchange.models import UdbSyncConfiguration
from dlcdb.journal.models import JournalEntry

pytestmark = pytest.mark.django_db

TOKEN = "s3cret-token"
NEW_KEY = "a-new-secret-key-for-this-test"


def _save(token):
    config = UdbSyncConfiguration.load()
    config.api_token = token
    config.save()


def _stored():
    """The column as the database holds it: a plain TextField doesn't decrypt."""
    configs = UdbSyncConfiguration.objects.annotate(stored=Cast("api_token", TextField()))
    return configs.values_list("stored", flat=True).get()


def test_a_secret_is_stored_encrypted_and_read_plain():
    _save(TOKEN)

    assert TOKEN not in _stored()
    assert UdbSyncConfiguration.load().api_token == TOKEN


def test_an_empty_secret_is_stored_empty():
    _save("")

    assert _stored() == ""


def test_the_old_key_in_the_fallbacks_decrypts_until_a_save_encrypts_with_the_new_one(settings):
    _save(TOKEN)
    settings.SECRET_KEY, settings.SECRET_KEY_FALLBACKS = NEW_KEY, [settings.SECRET_KEY]

    UdbSyncConfiguration.load().save()
    settings.SECRET_KEY_FALLBACKS = []

    assert UdbSyncConfiguration.load().api_token == TOKEN


def test_a_secret_no_key_decrypts_counts_as_not_set_and_is_journaled(settings):
    _save(TOKEN)
    settings.SECRET_KEY = NEW_KEY

    assert UdbSyncConfiguration.load().api_token == ""
    assert JournalEntry.objects.get(source="core.models.fields").level == JournalEntry.Level.WARNING
