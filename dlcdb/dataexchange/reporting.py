# SPDX-FileCopyrightText: Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Unified per-row result reporting for the import, decommissioning and HR sync
workflows.

A single ``OperationReport`` collects one ``RowResult`` per CSV row or contract.
It renders a short, severity-aware summary for Django toast messages
(``short_html``) and is journaled as one entry, with a detailed plaintext log as
its details (``journal``, ``detailed``).
"""

from dataclasses import dataclass, field
from enum import Enum

from django.conf import settings
from django.utils import timezone
from django.utils.html import format_html

from dlcdb.journal.models import JournalEntry


class Outcome(str, Enum):
    CREATED = "CREATED"
    UPDATED = "UPDATED"
    UNCHANGED = "UNCHANGED"
    SKIPPED = "SKIPPED"
    REMOVED = "REMOVED"
    ERROR = "ERROR"


# OperationReport.level -> JournalEntry.Level
JOURNAL_LEVELS = {
    "success": JournalEntry.Level.SUCCESS,
    "warning": JournalEntry.Level.WARNING,
    "error": JournalEntry.Level.ERROR,
}


@dataclass
class RowResult:
    row: int
    identifier: str
    outcome: Outcome
    detail: str = ""


@dataclass
class OperationReport:
    operation: str
    context: str = ""
    dry_run: bool = False
    rows: list[RowResult] = field(default_factory=list)

    def add(self, *, row, identifier, outcome, detail=""):
        self.rows.append(RowResult(row=row, identifier=identifier, outcome=outcome, detail=detail))

    @property
    def rows_in_file_order(self):
        """Rows sorted by their source line.

        The importer records a row when it fails (during the build pass) or when
        it is written (during the write pass), so insertion order interleaves the
        two. Readers want the order of the file in front of them.
        """
        return sorted(self.rows, key=lambda row: row.row)

    @property
    def counts(self):
        result = {outcome: 0 for outcome in Outcome}
        for row in self.rows:
            result[row.outcome] += 1
        return result

    @property
    def level(self):
        counts = self.counts
        if counts[Outcome.ERROR]:
            return "error"
        if counts[Outcome.SKIPPED]:
            return "warning"
        return "success"

    def counts_summary(self):
        # Canonical order, non-zero outcomes only.
        parts = [f"{count} {outcome.value.lower()}" for outcome, count in self.counts.items() if count]
        return ", ".join(parts) if parts else "no rows"

    def short_html(self):
        prefix = "Dry run — " if self.dry_run else ""
        return format_html(
            "{}{}: {}.<br>Per-row details are in the journal.",
            prefix,
            self.operation,
            self.counts_summary(),
        )

    def detailed(self, *, verbose=True):
        """Plaintext log for the journal entry's details.

        The counts line always reflects every row (so totals stay honest). When
        ``verbose`` is False, UNCHANGED rows are left out of the per-row listing
        to keep routine runs readable — the changed/created/error rows still show,
        and so does an UNCHANGED row with a note (the HR sync's missing room).
        """
        header = f"{self.operation}{' (dry run)' if self.dry_run else ''} {timezone.localtime():%Y-%m-%d %H:%M}"
        if self.context:
            header = f"{header} — {self.context}"
        counts_line = "  ".join(f"{outcome.value.title()}: {count}" for outcome, count in self.counts.items() if count)

        lines = [header, counts_line or "no rows", ""]
        for row in self.rows_in_file_order:
            if not verbose and row.outcome is Outcome.UNCHANGED and not row.detail:
                continue
            detail = f" ({row.detail})" if row.detail else ""
            lines.append(f"[row {row.row}] {row.identifier}  {row.outcome.value}{detail}")
        return "\n".join(lines)

    def journal(self, *, source, event, user=None, subject=None):
        """
        Journal this report as one entry and return it: the counts as summary,
        the per-row log as details (verbose only with ``settings.DEBUG``). A
        report in which nothing changed is INFO, below the ones that did.
        """
        unchanged = all(row.outcome is Outcome.UNCHANGED for row in self.rows)
        return JournalEntry.objects.log(
            source=source,
            event=event,
            level=JournalEntry.Level.INFO if unchanged else JOURNAL_LEVELS[self.level],
            summary=self.counts_summary(),
            body=self.detailed(verbose=settings.DEBUG),
            user=user,
            subject=subject,
        )
