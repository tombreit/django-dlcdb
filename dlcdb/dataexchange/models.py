# SPDX-FileCopyrightText: 2024 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

import re
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from dlcdb.journal.models import JournalEntry

from ..core.models.abstracts import AuditBaseModel, SingletonBaseModel
from ..core.models.fields import EncryptedTextField


class OperationLogBase(AuditBaseModel):
    """Shared persistence for an operation's result log.

    Holds the human-readable per-row log produced by ``OperationReport`` plus a
    severity and a one-line counts summary, so any import/sync workflow can store
    its outcome the same way (see ``OperationReport.persist``).

    The audit ``user``/``username`` is whoever uploaded the file: they own the
    run, so it is stamped once on creation and never overwritten later (e.g. by
    the confirm step). Runs nobody triggered, like the scheduled HR sync, leave
    it empty.
    """

    class Status(models.TextChoices):
        SUCCESS = "success", "Success"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        blank=True,
        verbose_name="Status",
    )
    summary = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Zusammenfassung",
    )
    messages = models.TextField(
        blank=True,
        editable=False,
        verbose_name="DLCDB-Ausgaben",
    )

    class Meta:
        abstract = True
        ordering = ["-created_at"]

    def write_journal(self, *, event, user):
        """
        Copy the stored outcome into the journal, verbatim, as one entry.

        The row keeps only the latest attempt; the journal gets every one.
        ``user`` is whoever caused this event, not necessarily the row's user
        (the uploader): confirming an import is an event of its own.
        """
        return JournalEntry.objects.log(
            source=self.journal_source,
            event=event,
            level=JOURNAL_LEVELS.get(self.status, JournalEntry.Level.INFO),
            summary=self.summary,
            body=self.messages,
            user=user,
            subject=self,
        )


# OperationLogBase.Status -> JournalEntry.Level; an empty status (never confirmed) is INFO.
JOURNAL_LEVELS = {
    OperationLogBase.Status.SUCCESS: JournalEntry.Level.SUCCESS,
    OperationLogBase.Status.WARNING: JournalEntry.Level.WARNING,
    OperationLogBase.Status.ERROR: JournalEntry.Level.ERROR,
}


class ImporterList(OperationLogBase):
    journal_source = "dataexchange.import"

    VALID_COL_HEADERS = [
        "SAP_ID",
        "ROOM",
        "EDV_ID",
        "DEVICE_TYPE",
        "SERIAL_NUMBER",
        "MANUFACTURER",
        "SERIES",
        "SUPPLIER",
        "PURCHASE_DATE",
        "WARRANTY_EXPIRATION_DATE",
        "CONTRACT_EXPIRATION_DATE",
        "COST_CENTRE",
        "BOOK_VALUE",
        "NOTE",
        "MAC_ADDRESS",
        "EXTRA_MAC_ADDRESSES",
        "NICK_NAME",
        "IS_LENTABLE",
        "IS_LICENCE",
        "RECORD_TYPE",
        "RECORD_NOTE",
        "REMOVED_DATE",
        "ORDER_NUMBER",
        # LENT record columns:
        "LENDER_FIRST_NAME",
        "LENDER_LAST_NAME",
        "LENDER_EMAIL",
        "LENDER_OU",
        "LENT_START_DATE",
        "LENT_DESIRED_END_DATE",
        "LENT_END_DATE",
        "LENT_NOTE",
        "LENT_REASON",
        "LENT_ACCESSORIES",
    ]

    class ImportFormatChoices(models.TextChoices):
        INTERNALCSV = "INTCSV", _("Internal (CSV)")
        SAPCSV = "SAPCSV", _("SAP (CSV)")

    file = models.FileField(
        upload_to="imported_csv",
        verbose_name="CSV-Datei",
        help_text="Valide Spaltenköpfe: <br>{}".format("<br>".join(VALID_COL_HEADERS)),
    )
    note = models.TextField(
        null=True,
        blank=True,
        verbose_name="Anmerkung",
    )
    import_format = models.CharField(
        max_length=10,
        choices=ImportFormatChoices.choices,
        default=ImportFormatChoices.INTERNALCSV,
        help_text=f"Specifiy the format of the import file. Currently officially supported is only '{ImportFormatChoices.INTERNALCSV},'.",
    )
    tenant = models.ForeignKey(
        "tenants.tenant",
        # Like Device.tenant: a tenant with imports cannot be deleted. SET_NULL
        # would hide its imports from every tenant-scoped list.
        on_delete=models.PROTECT,
        # Nullable for legacy imports only; forms require a tenant.
        null=True,
        help_text=_("Import as given tenant."),
    )

    class Meta:
        verbose_name = _("Import file")
        verbose_name_plural = _("Import files")
        ordering = ["-modified_at", "-created_at"]

    def __str__(self):
        return f"{self.file}"

    @property
    def file_name(self):
        """
        The uploaded file's name without its upload folder, or "" without a
        file. ``__str__`` keeps the stored path: the journal records it as
        ``object_repr``.
        """
        return Path(self.file.name).name if self.file else ""

    def get_absolute_url(self):
        return reverse("dataexchange:importer_detail", args=[self.pk])


class RemoverList(OperationLogBase):
    journal_source = "dataexchange.decommission"

    VALID_COL_HEADERS = [
        "SAP_ID",
        "EDV_ID",
        "NOTE",
        "DISPOSITION_STATE",
        "REMOVED_INFO",
        "REMOVED_DATE",
        "USERNAME",
    ]

    file = models.FileField(
        upload_to="toremove_csv",
        verbose_name="CSV-Datei",
        help_text="Valide Spaltenköpfe: <br>{}".format("<br>".join(VALID_COL_HEADERS)),
    )
    note = models.TextField(
        blank=True,
        verbose_name="Anmerkung",
    )

    class Meta:
        verbose_name = _("Decommissioning file")
        verbose_name_plural = _("Decommissioning files")
        ordering = ["-modified_at", "-created_at"]

    def __str__(self):
        return f"{self.file}"


class UdbSyncConfiguration(SingletonBaseModel):
    """
    Admin-managed configuration for the periodic UDB person sync.

    Operators own the source URL and the API token here (no redeploy needed).
    The request *filters* and *fields* (``contract-fields`` / ``person-fields``)
    are intentionally NOT configurable: they are stable business rules and the
    sync code reads a fixed set of keys, so both live in code (see
    ``udb_sync.UDB_SYNC_FILTERS`` / ``UDB_SYNC_CONTRACT_FIELDS`` / ``UDB_SYNC_PERSON_FIELDS``). ``clean()``
    keeps the admin-owned ``url`` from colliding with that code-owned query.

    The room HR names for a person is not always a DLCDB room number as it is
    (at CSL it names a workplace in a room: Gü-235-02 for room G235). How to map
    it differs per institute, so the rule is configured here:
    ``room_number_pattern`` and ``room_number_replacement`` (see
    ``udb_sync.map_room_number``).
    """

    enabled = models.BooleanField(
        default=False,
        verbose_name=_("Enabled"),
        help_text=_("Off: the periodic sync and the management command exit at once."),
    )
    url = models.URLField(
        blank=True,
        verbose_name=_("HR API URL"),
        help_text=format_lazy(
            _(
                "The complete URL of the HR contracts endpoint or of a JSON dump, without a query string, "
                "e.g. {url}. The code appends filters and fields; a static JSON file ignores them."
            ),
            url="https://hr.example.org/api/external_interface/contracts/",
        ),
    )
    api_token = EncryptedTextField(
        max_length=255,
        blank=True,
        verbose_name=_("HR API token"),
        help_text=_("Sent as the X-API-KEY header."),
    )
    room_number_pattern = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Room number pattern"),
        help_text=_(
            "A regular expression (Python syntax) matched against the room HR names for a person, "
            "e.g. ^(\\w)\\w*-(\\d+[a-z]?)(?:-\\d+)?$. Leave empty if HR names the DLCDB room numbers as they are."
        ),
    )
    room_number_replacement = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Room number replacement"),
        help_text=_(
            "The DLCDB room number for a room the pattern matches; \\1, \\2, … insert the pattern's "
            "groups. With \\1\\2 and the pattern above, Gü-235-02 from HR becomes room G235."
        ),
    )

    class Meta:
        verbose_name = _("HR API sync configuration")
        verbose_name_plural = _("HR API sync configuration")

    def __str__(self):
        return "HR API Sync Configuration"

    def clean(self):
        super().clean()
        if "?" in self.url:
            raise ValidationError(
                {"url": _("Provide the URL without a query string (“?…”): the code appends the query.")}
            )
        self._clean_room_number_rule()

    def _clean_room_number_rule(self):
        if not self.room_number_pattern:
            if self.room_number_replacement:
                raise ValidationError({"room_number_pattern": _("The replacement needs a pattern.")})
            return
        try:
            regex = re.compile(self.room_number_pattern)
        except re.error as error:
            raise ValidationError(
                {"room_number_pattern": _("Invalid regular expression: %(error)s") % {"error": error}}
            ) from error
        # sub() checks the replacement's group references even when nothing
        # matches; an unknown group name raises IndexError.
        try:
            regex.sub(self.room_number_replacement, "")
        except (re.error, IndexError) as error:
            raise ValidationError(
                {"room_number_replacement": _("Invalid replacement: %(error)s") % {"error": error}}
            ) from error


class UdbSyncRun(OperationLogBase):
    """One stored result per UDB sync run.

    The sync runs headless (periodic huey task / admin action), so there is no
    uploaded file row to hang the log on like the import/remove workflows have.
    Each run — successful or failed — gets its own row here, keeping a short
    history so a transient failure is not lost on the next run.
    """

    journal_source = "dataexchange.hr_sync"

    class Meta:
        verbose_name = _("HR sync run")
        verbose_name_plural = _("HR sync runs")
        ordering = ["-created_at"]

    def __str__(self):
        return f"HR API Sync Run {timezone.localtime(self.created_at):%Y-%m-%d %H:%M} ({self.status or 'pending'})"
