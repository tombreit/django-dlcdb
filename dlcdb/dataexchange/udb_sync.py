# SPDX-FileCopyrightText: 2024 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Periodic pull sync of persons/contracts from an UDB instance.

Configuration is admin-managed via ``UdbSyncConfiguration`` (endpoint, filters,
API token, enabled toggle). The *requested fields* below are code-owned on
purpose: the per-contract loop reads a fixed set of keys, so the field
projection must not drift from what the importer consumes — that drift is what
previously produced ``KeyError: 'contract_planned_checkin'``.

The sync is resilient per contract: one malformed contract is recorded as an
ERROR row in the returned ``OperationReport`` and the loop continues, instead of
aborting the whole run.
"""

import hashlib
import json
import logging
import re
import urllib.error
import urllib.request

from django.conf import settings
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import IntegrityError, transaction
from django.utils.timezone import localtime, now

from dlcdb.core.models import OrganizationalPosition, OrganizationalUnit, Person, Record, Room
from dlcdb.core.utils.helpers import delete_photo_file, save_base64img_as_fileimg
from dlcdb.journal.cleanup import collapse_repeat
from dlcdb.journal.models import JournalEntry
from dlcdb.theme.similar import comparable_name

from .models import JOURNAL_LEVELS, UdbSyncConfiguration, UdbSyncRun
from .reporting import OperationReport, Outcome

logger = logging.getLogger(__name__)


class UdbSyncError(Exception):
    """The HR source could not be read; the message says why."""


# Seconds to wait for the UDB server to respond before giving up. Prevents a
# hung UDB instance from blocking the periodic huey task indefinitely.
UDB_REQUEST_TIMEOUT = 30

# How many UdbSyncRun rows to keep. The periodic task runs every 10 minutes, so
# without pruning the table would grow ~144 rows/day.
MAX_STORED_SYNC_RUNS = 50

# Code-owned request filters. These are stable business rules, not per-deploy
# config: only contracts in an active/checked-out state, and never test-data
# persons. Kept in code (not the admin) so they cannot drift into pulling test
# or inactive records.
UDB_SYNC_FILTERS = "present=True&person__person_is_test_data=False"

# Code-owned request field projection. These MUST stay in sync with the keys
# read in `_process_contract()` below. They are intentionally not configurable
# in the admin (see UdbSyncConfiguration docstring).
UDB_SYNC_CONTRACT_FIELDS = (
    "person,contract_planned_checkin,contract_planned_checkout,"
    "contract_organization_unit,contract_contract_type,contract_organizational_positions"
)
UDB_SYNC_PERSON_FIELDS = (
    "person_first_name,person_last_name,person_email_internal_business,person_email_private,id,person_image"
)

# The type of the contract resource that names the person's room. At CSL it is
# a workplace in a room ("Gü-235-02"); the room number rule of the
# UdbSyncConfiguration maps it to a DLCDB room number (`map_room_number`).
# The request asks the HR API for resources of this type (`assigned-resources`);
# a JSON dump ignores the query, so `_hr_room()` checks the type again.
UDB_ROOM_RESOURCE_TYPE = "arbeitsplatz"

# Person fields a contract can change. Compared before/after the upsert to tell a
# real UPDATED from an UNCHANGED row. `udb_data_updated_at` is deliberately absent:
# it is stamped on every run and would make every row look changed. The positions,
# a many-to-many, are compared by name in `_process_contract`.
COMPARED_PERSON_FIELDS = (
    "first_name",
    "last_name",
    "email",
    "udb_person_uuid",
    "udb_person_first_name",
    "udb_person_last_name",
    "udb_person_email_internal_business",
    "udb_contract_planned_checkin",
    "udb_contract_planned_checkout",
    "udb_contract_contract_type",
    "photo",
    "udb_person_image_hash",
    "organizational_unit",
    "room",
    "deleted_at",
    "deleted_by",
)


def build_request_url(config):
    """Append the code-owned filters and field projection to the admin-provided URL.

    ``config.url`` is the complete source URL without a query string — either the
    UDB contracts API endpoint or a ready-made JSON dump of the same response.
    The query is appended either way; a static JSON file simply ignores the
    unknown params. The URL is used verbatim (no path injection, trailing slash
    preserved) so the operator stays in full control of the endpoint.
    """
    params = [
        UDB_SYNC_FILTERS,
        f"contract-fields={UDB_SYNC_CONTRACT_FIELDS}",
        f"person-fields={UDB_SYNC_PERSON_FIELDS}",
        f"assigned-resources={UDB_ROOM_RESOURCE_TYPE}",
    ]
    return f"{config.url}?{'&'.join(p for p in params if p)}"


def map_room_number(hr_room, config):
    """
    The DLCDB room number for a room as HR names it, by the rule in ``config``:
    ``re.sub(room_number_pattern, room_number_replacement, hr_room)``. At CSL,
    where HR names a workplace in a room, ``^(\\w)\\w*-(\\d+)-\\d+$`` and
    ``\\1\\2`` turn Gü-235-02 into G235. Without a pattern the value is used as
    it is; a value the pattern does not match comes back unchanged.
    """
    hr_room = hr_room.strip()
    if not config.room_number_pattern:
        return hr_room
    return re.sub(config.room_number_pattern, config.room_number_replacement, hr_room).strip()


def _hr_room(contract):
    """
    The room HR names for the contract and the URL of its room plan, from the
    first resource of type ``UDB_ROOM_RESOURCE_TYPE``; empty strings when HR
    names none. The plan URL is the first ``resource_info`` value that is a URL:
    CSL's key for it ("Mapongo-URL") is CSL's own.
    """
    for resource in contract.get("resources") or []:
        if (resource.get("resource_type") or {}).get("slug_id") != UDB_ROOM_RESOURCE_TYPE:
            continue
        hr_room = (resource.get("resource") or "").strip()
        if not hr_room:
            continue
        values = (info.get("value") for info in resource.get("resource_info") or [])
        return hr_room, next((value for value in values if _is_url(value)), "")
    return "", ""


_validate_url = URLValidator(schemes=["http", "https"])


def _is_url(value):
    """A http(s) URL that fits ``Room.website``."""
    try:
        _validate_url(value)
    except ValidationError:
        return False
    return len(value) <= Room._meta.get_field("website").max_length


def _rooms_by_number():
    """
    The active rooms, keyed by their number the way the add pages compare
    numbers (``theme.similar.comparable_name``): HR's G235 finds room "G 235".
    Read once per run; the sync creates no rooms.
    """
    return {comparable_name(room.number): room for room in Room.objects.order_by("number")}


def _resolve_room(contract, config, rooms):
    """
    The DLCDB room HR names for the contract, the URL of its room plan, and,
    when HR names a room DLCDB does not have, why the person gets none. ``rooms``
    is ``_rooms_by_number()``; a deactivated room counts as missing.
    """
    hr_room, plan_url = _hr_room(contract)
    if not hr_room:
        return None, "", ""
    room_number = map_room_number(hr_room, config)
    room = rooms.get(comparable_name(room_number))
    if room is None:
        mapped = f" → {room_number}" if room_number != hr_room else ""
        return None, "", f"HR room {hr_room}{mapped}: no such room in DLCDB"
    return room, plan_url, ""


def import_udb_persons():
    """Fetch contracts from the configured UDB instance and upsert Person rows.

    Returns an ``OperationReport`` (``None`` when the sync is disabled).
    """
    config = UdbSyncConfiguration.load()

    if not config.enabled:
        logger.info("[UDB] UDB integration disabled in UdbSyncConfiguration. Exit.")
        return None

    report = OperationReport(operation="UDB person sync", context=config.url)
    try:
        if not config.url:
            raise UdbSyncError("UDB integration is enabled but `url` is not set in UdbSyncConfiguration.")

        request_url = build_request_url(config)
        headers = {"X-API-KEY": config.api_token} if config.api_token else {}
        url_request = urllib.request.Request(request_url, headers=headers)

        person_images_dir = settings.MEDIA_DIR / settings.PERSON_IMAGE_UPLOAD_DIR
        person_images_dir.mkdir(parents=True, exist_ok=True)

        contracts = _fetch_contracts(url_request)

        # Background sync has no request user; attribute the Person upserts to a
        # dedicated "udb-sync" actor so they show up in the admin History tab like
        # manual edits do. Keyed on email (the unique USERNAME_FIELD on CustomUser)
        # so it never collides with another blank-email service user.
        log_user, _ = get_user_model().objects.get_or_create(
            email="udb-sync@dlcdb.invalid",
            defaults={"username": "udb-sync", "is_active": False},
        )

        rooms = _rooms_by_number()

        for index, contract in enumerate(contracts, start=1):
            identifier = _contract_identifier(contract)
            try:
                # Each contract gets its own savepoint: a failed DB write (e.g. a
                # name-uniqueness collision) is rolled back in isolation so it does
                # not poison the transaction for the contracts that follow.
                with transaction.atomic():
                    room, plan_url, room_problem = _resolve_room(contract, config, rooms)
                    outcome, detail = _process_contract(
                        contract,
                        room=room,
                        plan_url=plan_url,
                        person_images_dir=person_images_dir,
                        log_user_id=log_user.pk,
                    )
                # The person is saved, without a room: the contract's row notes it.
                detail = "; ".join(part for part in (detail, room_problem) if part)
                report.add(row=index, identifier=identifier, outcome=outcome, detail=detail)
            except Exception as exc:
                # One bad contract must not abort the whole run. Not journaled:
                # the run's journal entry lists the contract.
                logger.error(f"Failed to import UDB contract {identifier}: {exc}", extra={"journal": False})
                report.add(row=index, identifier=identifier, outcome=Outcome.ERROR, detail=str(exc))
    except Exception as exc:
        # A run-level failure (no url, unreachable server, bad JSON). Record it as
        # a failed run so the reason survives, then re-raise for the caller.
        # Not journaled: the run's journal entry ("sync_failed") carries the reason.
        logger.error(f"[UDB] sync failed: {exc}", extra={"journal": False})
        report.add(row=0, identifier="<sync>", outcome=Outcome.ERROR, detail=str(exc))
        _store_run(report, event="sync_failed")
        raise

    logger.info(f"[UDB] {report.counts_summary()}")
    _store_run(report, event="synced")
    return report


def _store_run(report, *, event):
    """
    Persist the report as a UdbSyncRun, journal it, and prune to the most
    recent runs.

    Every run is journaled, so the latest entry says that the sync runs. A run
    that left every person unchanged is INFO, below the runs that changed
    something. A run that repeats the two before it replaces the later one: the
    144 quiet runs of a day leave two entries, and a missing room or a failing
    contract shows when it was first seen and that it still is.
    """
    run = report.persist(UdbSyncRun())
    unchanged = all(row.outcome is Outcome.UNCHANGED for row in report.rows)
    entry = JournalEntry.objects.log(
        source=run.journal_source,
        event=event,
        level=JournalEntry.Level.INFO if unchanged else JOURNAL_LEVELS.get(report.level, JournalEntry.Level.INFO),
        summary=run.summary,
        body=run.messages,
        subject=run,
    )
    collapse_repeat(entry)
    stale_run_ids = list(UdbSyncRun.objects.values_list("pk", flat=True)[MAX_STORED_SYNC_RUNS:])
    UdbSyncRun.objects.filter(pk__in=stale_run_ids).delete()


def _fetch_contracts(url_request):
    """
    Fetch and parse the UDB response, returning the list of contracts.

    A source that cannot be read raises ``UdbSyncError``, whose message says
    why: the sync run stores it, so nobody needs the traceback.
    """
    url = url_request.full_url
    try:
        logger.debug(f"Requesting {url}")
        with urllib.request.urlopen(url_request, timeout=UDB_REQUEST_TIMEOUT) as response:
            data = response.read()
    except urllib.error.HTTPError as http_error:
        # The server's response body usually explains *why* the request was
        # rejected (e.g. invalid/missing API key, malformed query). Surface it.
        with http_error:
            body = http_error.read().decode("utf-8", errors="replace")
        raise UdbSyncError(
            f"UDB request to {url} failed: HTTP {http_error.code} {http_error.reason}. Server response: {body}"
        ) from http_error
    except urllib.error.URLError as url_error:
        # DNS failure, connection refused, SSL errors, etc.
        raise UdbSyncError(
            f"Could not reach UDB at {url}: {url_error.reason}. "
            "Check the UDB Sync Configuration `url` and network connectivity."
        ) from url_error
    except TimeoutError as timeout_error:
        raise UdbSyncError(
            f"UDB server at {url} did not respond within {UDB_REQUEST_TIMEOUT} seconds."
        ) from timeout_error

    try:
        udb_obj = json.loads(data.decode("utf-8"))
        return udb_obj["results"]["contracts"]
    except json.JSONDecodeError as decode_error:
        snippet = data.decode("utf-8", errors="replace")[:500]
        raise UdbSyncError(
            f"UDB response from {url} is not valid JSON: {decode_error}. Response starts with: {snippet}"
        ) from decode_error
    except KeyError as key_error:
        raise UdbSyncError(
            f"Unexpected UDB JSON structure: missing key {key_error}. Top-level keys present: {list(udb_obj.keys())}"
        ) from key_error


def _contract_identifier(contract):
    """Best-effort human identifier for logging/reporting, tolerant of bad data."""
    person = contract.get("person") or {}
    uuid = person.get("id", "?")
    last_name = person.get("person_last_name", "?")
    first_name = person.get("person_first_name", "?")
    return f"uuid={uuid} {last_name}/{first_name}"


def _match_person(udb_person_uuid, first_name, last_name, claim_emails):
    """Find the local Person a UDB contract refers to, most-reliable key first.

    1. Stable remote id (``udb_person_uuid``) — survives name changes.
    2. Claim an un-synced local person (``udb_person_uuid IS NULL``) by email.
    3. Claim an un-synced local person (``udb_person_uuid IS NULL``) by name (iexact).

    Tiers 2/3 are restricted to rows WITHOUT a uuid so we never steal a uuid that
    already belongs to a different UDB person — that reassignment is what produced
    the ``UNIQUE(udb_person_uuid)`` failures. Soft-deleted rows are included so a
    returning person is restored (the upsert defaults reset deleted_at/deleted_by).
    """
    qs = Person.with_softdeleted_objects

    person = qs.filter(udb_person_uuid=udb_person_uuid).first()
    if person:
        return person

    unsynced = qs.filter(udb_person_uuid__isnull=True)
    if claim_emails:
        person = unsynced.filter(email__in=claim_emails).first()
        if person:
            return person

    return unsynced.filter(first_name__iexact=first_name, last_name__iexact=last_name).first()


def _describe(person):
    """One person, the way a human needs it to resolve a conflict."""
    link = f"HR uuid {person.udb_person_uuid}" if person.udb_person_uuid else "no HR link"
    state = "deactivated" if person.deleted_at else "active"
    return f'#{person.pk} "{person}" ({link}, {state}, created {localtime(person.created_at):%Y-%m-%d})'


def _email_holder(email, *, exclude):
    """The other person, deactivated ones included, whose e-mail is ``email``."""
    if not email:
        return None
    holders = Person.with_softdeleted_objects.filter(email=email)
    if exclude is not None:
        holders = holders.exclude(pk=exclude.pk)
    return holders.first()


def _merge_duplicate(duplicate, *, into, log_user_id):
    """
    Move everything that refers to ``duplicate`` over to ``into``, then delete it.

    The same e-mail address means the same person: ``duplicate`` holds the HR
    e-mail of ``into`` but has no HR link, so the person was created twice --
    before the sync claimed people by e-mail, the name claim missed variants
    like "Gabi"/"Gabriele". Every relation to Person is moved, so nothing points
    at the deleted row. Returns the note for the run report.
    """
    moved = []
    for relation in Person._meta.related_objects:
        field = relation.field.name
        related = relation.related_model._base_manager.filter(**{field: duplicate})
        count = related.count()
        if not count:
            continue
        if relation.many_to_many:
            for obj in related:
                getattr(obj, field).remove(duplicate)
                getattr(obj, field).add(into)
        else:
            related.update(**{field: into})
        moved.append(f"{count} {relation.related_model._meta.label}")

    note = f"merged duplicate person {_describe(duplicate)} with the same e-mail {duplicate.email}"
    if moved:
        note += f"; moved {', '.join(moved)}"
    _log_admin_history(into, log_user_id=log_user_id, action_flag=CHANGE, message=f"UDB sync {note}.")
    # Person.delete() only deactivates; the duplicate must go, or it keeps the e-mail.
    duplicate.hard_delete()
    return note


def _unique_value_holders(values, *, exclude):
    """
    Who already holds one of the unique values the sync writes, as text for the
    report: the database error alone names the constraint, not the person.
    """
    checks = [
        (f"e-mail {values.get('email')!r}", {"email": values.get("email")}),
        (
            f"HR e-mail {values['udb_person_email_internal_business']!r}",
            {"udb_person_email_internal_business": values["udb_person_email_internal_business"]},
        ),
        (
            f'name "{values["last_name"]}, {values["first_name"]}"',
            {"first_name__iexact": values["first_name"], "last_name__iexact": values["last_name"]},
        ),
        (
            f'HR name "{values["udb_person_last_name"]}, {values["udb_person_first_name"]}"',
            {
                "udb_person_first_name__iexact": values["udb_person_first_name"],
                "udb_person_last_name__iexact": values["udb_person_last_name"],
            },
        ),
    ]
    found = []
    for label, lookup in checks:
        if not all(lookup.values()):
            continue
        holders = Person.with_softdeleted_objects.filter(**lookup)
        if exclude is not None:
            holders = holders.exclude(pk=exclude.pk)
        found += [f"{label} is used by {_describe(holder)}" for holder in holders]
    return "; ".join(found)


def _log_admin_history(obj, *, log_user_id, action_flag, message):
    """Record a row in the admin History (LogEntry) for a sync-driven change.

    The admin History tab normally only reflects changes made through the admin;
    writing a LogEntry here makes UDB sync edits visible there too, attributed to
    the background "udb-sync" actor.
    """
    LogEntry.objects.log_actions(log_user_id, [obj], action_flag, change_message=message, single_object=True)


def _sync_room_website(room, plan_url, *, log_user_id):
    """
    Keep the room's website on the room plan HR links, overwriting another one.
    Returns a note for the report, or "" when nothing changed.
    """
    if room is None or not plan_url or room.website == plan_url:
        return ""
    old_website = room.website
    room.website = plan_url
    room.stamp_user(get_user_model().objects.get(pk=log_user_id))
    # Only what the sync changed: an edit of the room's other fields made
    # meanwhile stays.
    room.save(update_fields=["website", "user", "username", "modified_at"])
    _log_admin_history(
        room,
        log_user_id=log_user_id,
        action_flag=CHANGE,
        message=f"Changed by UDB sync: website: {old_website!r} -> {plan_url!r}",
    )
    return f"room {room.number}: website {old_website or '(empty)'} → {plan_url}"


def _sync_lent_end_dates(person, new_checkout, *, log_user_id):
    """Propagate a changed UDB contract end date onto the person's open lendings.

    Only lendings that opted in (``sync_lent_end_date=True``) and are currently out
    (the device's active LENT record, ``lent_end_date IS NULL``) follow the
    contract. We query ``Record`` directly with explicit filters rather than the
    ``LentRecord`` proxy manager, whose ``device__is_lentable=True`` filter would
    silently drop otherwise-valid lendings.

    The write is intentionally a direct ``save()`` that bypasses
    ``LentRecord.clean()``, so we re-check here the bound the form would otherwise
    enforce, and skip (with a log) rather than raise mid-sync: a contract end
    before the lending's start date makes no sense.

    ``new_checkout`` is None-safe: a cleared contract end is not propagated (we
    never blank out a desired return date).
    """
    if not new_checkout:
        return

    lendings = Record.objects.filter(
        person=person,
        record_type=Record.LENT,
        is_active=True,
        lent_end_date__isnull=True,
        sync_lent_end_date=True,
    )
    for lending in lendings:
        if lending.lent_desired_end_date == new_checkout:
            continue
        if lending.lent_start_date and new_checkout < lending.lent_start_date:
            logger.warning(
                f"[UDB] Skipping lent-date sync for record {lending.pk}: "
                f"contract end {new_checkout} precedes lent start {lending.lent_start_date}."
            )
            continue

        old = lending.lent_desired_end_date
        lending.lent_desired_end_date = new_checkout
        lending.save(update_fields=["lent_desired_end_date"])
        _log_admin_history(
            lending,
            log_user_id=log_user_id,
            action_flag=CHANGE,
            message=f"Synced desired return date from UDB contract end: {old!r} -> {new_checkout!r}",
        )


def _process_contract(contract, *, room, plan_url, person_images_dir, log_user_id):
    """Upsert a single Person from one UDB contract.

    Required keys are accessed by subscript (a missing one raises and is reported
    as an ERROR row by the caller). Genuinely optional keys use ``.get()``.

    ``room`` and ``plan_url`` come from ``_resolve_room``: the person's room
    follows HR, and so does the room's website.
    """
    person = contract["person"]

    # Required: identity + contract dates. A missing key here is a hard error.
    udb_person_uuid = person["id"]
    udb_person_first_name = person["person_first_name"]
    udb_person_last_name = person["person_last_name"]
    udb_contract_planned_checkin = contract["contract_planned_checkin"]
    udb_contract_planned_checkout = contract["contract_planned_checkout"]

    # Optional fields — tolerate absence/None.
    udb_person_email_internal_business = person.get("person_email_internal_business", "")
    udb_person_email_private = person.get("person_email_private", "")
    udb_contract_organization_unit = (contract.get("contract_organization_unit") or {}).get("name", "")
    udb_contract_contract_type = (contract.get("contract_contract_type") or {}).get("name", "")

    # In HR's order, once each, without blank names.
    position_names = (
        (position.get("name") or "").strip() for position in contract.get("contract_organizational_positions") or []
    )
    position_names = list(dict.fromkeys(name for name in position_names if name))

    logger.debug(
        f"Processing UDB person uuid={udb_person_uuid}, "
        f"last name={udb_person_last_name}, first name={udb_person_first_name}"
    )

    udb_organizational_unit = None
    if udb_contract_organization_unit:
        udb_organizational_unit, _ = OrganizationalUnit.objects.get_or_create(name=udb_contract_organization_unit)
    positions = [OrganizationalPosition.objects.get_or_create(name=name)[0] for name in position_names]

    # Match by stable remote id first, then claim an un-synced local person by
    # email, then by name (empty emails are dropped so they never match a
    # NULL/empty local email).
    claim_emails = [e for e in (udb_person_email_internal_business, udb_person_email_private) if e]
    existing = _match_person(udb_person_uuid, udb_person_first_name, udb_person_last_name, claim_emails)

    # Snapshot the compared fields before the upsert (None for a new person).
    # `.values()` returns DB-typed values (foreign keys as ids), so comparing it
    # against the post-save snapshot below is apples-to-apples.
    values_before = (
        Person.with_softdeleted_objects.filter(pk=existing.pk).values(*COMPARED_PERSON_FIELDS).first()
        if existing
        else None
    )
    position_names_before = (
        sorted(existing.organizational_positions.values_list("name", flat=True)) if existing else None
    )

    # The image file path is deterministic (`{uuid}.jpg`), so it never reflects a
    # content change on its own. Hash the source base64 instead: it is both the
    # change signal and the gate that lets us skip rewriting an unchanged image.
    udb_person_image = person.get("person_image")
    udb_person_image_hash = (
        hashlib.md5(udb_person_image.encode("utf-8"), usedforsecurity=False).hexdigest() if udb_person_image else ""
    )
    udb_person_image_path_relative = (
        f"{settings.PERSON_IMAGE_UPLOAD_DIR}/{udb_person_uuid}.jpg" if udb_person_image else ""
    )

    image_changed = udb_person_image and (
        values_before is None or values_before["udb_person_image_hash"] != udb_person_image_hash
    )
    if image_changed:
        logger.debug(f"Converting image for {udb_person_uuid}...")
        save_base64img_as_fileimg(
            base64string=udb_person_image,
            to_filepath=f"{person_images_dir}/{udb_person_uuid}.jpg",
        )

    defaults = dict(
        # Follow UDB: the local name tracks the current UDB name.
        first_name=udb_person_first_name,
        last_name=udb_person_last_name,
        udb_person_uuid=udb_person_uuid,
        udb_person_first_name=udb_person_first_name,
        udb_person_last_name=udb_person_last_name,
        udb_person_email_internal_business=udb_person_email_internal_business,
        udb_contract_planned_checkin=udb_contract_planned_checkin,
        udb_contract_planned_checkout=udb_contract_planned_checkout,
        udb_contract_contract_type=udb_contract_contract_type,
        udb_data_updated_at=now(),
        photo=udb_person_image_path_relative,
        udb_person_image_hash=udb_person_image_hash,
        organizational_unit=udb_organizational_unit,
        room=room,
        deleted_at=None,
        deleted_by=None,
    )

    # Backfill the local email from UDB only when ours is empty, so a person we
    # can actually contact gets an address — but never overwrite a manually
    # maintained local address. The unique constraint still applies; a clash is
    # caught per-contract and reported.
    if udb_person_email_internal_business and (existing is None or not existing.email):
        defaults["email"] = udb_person_email_internal_business

    # Another person already holds that e-mail. Without an HR link of its own it
    # is this person, created twice: merge it in. With an HR link, HR itself
    # lists two people with this address (an unlinked holder would have been
    # claimed by e-mail above); merging would only move the clash to the other
    # contract.
    merge_note = ""
    holder = _email_holder(defaults.get("email"), exclude=existing)
    if holder is not None:
        if existing is None or holder.udb_person_uuid:
            this = (
                "this person is new in DLCDB"
                if existing is None
                else f"this person is {_describe(existing)}, e-mail {existing.email or '(empty)'}"
            )
            raise ValueError(
                f"E-mail {defaults['email']} from HR is already used by {_describe(holder)}; {this}. "
                "HR lists both with this address: correct it in HR."
            )
        merge_note = _merge_duplicate(holder, into=existing, log_user_id=log_user_id)

    try:
        # A savepoint of its own: after a clash the holders can still be queried.
        with transaction.atomic():
            if existing is None:
                existing = Person.with_softdeleted_objects.create(**defaults)
                created = True
            else:
                for field, value in defaults.items():
                    setattr(existing, field, value)
                existing.save()
                created = False
    except IntegrityError as integrity_error:
        # Keep the database's text (it names the violated constraint) and add
        # who already holds the clashing value, prefixed with the person so the
        # reported row identifies who clashed.
        holders = _unique_value_holders(defaults, exclude=existing)
        raise IntegrityError(
            f"Integrity error for {udb_person_last_name}/{udb_person_first_name}: {integrity_error}"
            + (f". {holders}" if holders else "")
        ) from integrity_error
    existing.organizational_positions.set(positions)

    website_note = _sync_room_website(room, plan_url, log_user_id=log_user_id)

    if created:
        _log_admin_history(existing, log_user_id=log_user_id, action_flag=ADDITION, message="Added by UDB sync.")
        return Outcome.CREATED, website_note

    values_after = Person.with_softdeleted_objects.filter(pk=existing.pk).values(*COMPARED_PERSON_FIELDS).first()
    changes = [
        (field, values_before[field], values_after[field])
        for field in COMPARED_PERSON_FIELDS
        if values_before[field] != values_after[field]
    ]
    if sorted(position_names) != position_names_before:
        changes.append(("organizational_positions", position_names_before, sorted(position_names)))
    # A photo HR replaced (a hand-uploaded one, say) or no longer has.
    if values_before["photo"] != values_after["photo"]:
        delete_photo_file(values_before["photo"])

    # When the contract end date moved, push it onto the person's opted-in open
    # lendings (a brand-new person, handled above, has none). Use the post-save,
    # DB-typed value from `values_after` (a `date`), not the raw JSON string.
    if any(field == "udb_contract_planned_checkout" for field, _old, _new in changes):
        _sync_lent_end_dates(existing, values_after["udb_contract_planned_checkout"], log_user_id=log_user_id)

    if not changes and not website_note:
        return Outcome.UNCHANGED, ""

    change_summary = ""
    if changes:
        # Build an `old -> new` summary so the admin History tab shows what actually
        # changed, not just which fields. repr() keeps empty/None vs a value
        # unambiguous (e.g. `email: '' -> 'ada@example.org'`).
        change_summary = ", ".join(f"{field}: {old!r} -> {new!r}" for field, old, new in changes)
        _log_admin_history(
            existing,
            log_user_id=log_user_id,
            action_flag=CHANGE,
            message=f"Changed by UDB sync: {change_summary}",
        )

    # The detailed diff is only useful for debugging, so keep it out of routine
    # logs; a merge and a changed room website are always worth reading.
    detail = "; ".join(part for part in (merge_note, change_summary if settings.DEBUG else "", website_note) if part)
    return Outcome.UPDATED, detail
