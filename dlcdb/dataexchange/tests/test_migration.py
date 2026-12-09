# SPDX-FileCopyrightText: 2024 Thomas Breitner
#
# SPDX-License-Identifier: EUPL-1.2

"""
Verify that moving ``ImporterList`` / ``RemoverList`` from ``core`` to the
``dataexchange`` app preserves existing data.

The only database-level operation in the whole move is the table rename in
``dataexchange.0002_rename_tables`` (everything else is state-only). This test
exercises exactly that boundary: it rewinds to the state *just before* the
rename (tables still named ``core_*``), seeds rows — including a ``Device``
whose ``imported_by`` FK points at an ``ImporterList`` — then migrates forward
across the rename and asserts every row and the FK survived, and that the
tables now carry the ``dataexchange_*`` names. Finally it checks the rename is
reversible.
"""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import TextField
from django.db.models.functions import Cast

from dlcdb.dataexchange.models import UdbSyncConfiguration

BEFORE_RENAME = [("dataexchange", "0001_initial")]
AFTER_RENAME = [("dataexchange", "0002_rename_tables")]


def _migrate(targets):
    """Migrate to ``targets`` and return the apps registry for the resulting DB state."""
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor._create_project_state(with_applied_migrations=True).apps


def _table_names():
    return set(connection.introspection.table_names())


@pytest.mark.django_db(transaction=True)
def test_table_move_preserves_data():
    # --- Arrange: rewind to the state just before the physical rename ---
    old_apps = _migrate(BEFORE_RENAME)

    Tenant = old_apps.get_model("tenants", "Tenant")
    ImporterList = old_apps.get_model("dataexchange", "ImporterList")
    RemoverList = old_apps.get_model("dataexchange", "RemoverList")
    Device = old_apps.get_model("core", "Device")

    # Tables still carry their original core_* names at this point.
    assert "core_importerlist" in _table_names()
    assert "core_removerlist" in _table_names()

    tenant = Tenant.objects.create(name="MigTestTenant")
    importer = ImporterList.objects.create(
        file="imported_csv/seed.csv",
        import_format="INTCSV",
        tenant=tenant,
    )
    remover = RemoverList.objects.create(file="toremove_csv/seed.csv")
    device = Device.objects.create(
        edv_id="MIG-DEVICE-1",
        tenant=tenant,
        username="",
        imported_by=importer,
    )

    importer_pk, remover_pk, device_pk = importer.pk, remover.pk, device.pk
    importer_count = ImporterList.objects.count()
    remover_count = RemoverList.objects.count()

    # --- Act: apply the rename ---
    new_apps = _migrate(AFTER_RENAME)

    NewImporterList = new_apps.get_model("dataexchange", "ImporterList")
    NewRemoverList = new_apps.get_model("dataexchange", "RemoverList")
    NewDevice = new_apps.get_model("core", "Device")

    # --- Assert: rows survived under the same PKs ---
    assert NewImporterList.objects.count() == importer_count
    assert NewRemoverList.objects.count() == remover_count
    assert NewImporterList.objects.filter(pk=importer_pk).exists()
    assert NewRemoverList.objects.filter(pk=remover_pk).exists()

    # --- Assert: the Device.imported_by relationship is intact ---
    migrated_device = NewDevice.objects.get(pk=device_pk)
    assert migrated_device.imported_by_id == importer_pk

    # --- Assert: tables now carry the dataexchange_* names ---
    tables = _table_names()
    assert "dataexchange_importerlist" in tables
    assert "dataexchange_removerlist" in tables
    assert "core_importerlist" not in tables
    assert "core_removerlist" not in tables

    # --- Assert: the rename is reversible (data + names restored) ---
    reverted_apps = _migrate(BEFORE_RENAME)
    RevertedImporterList = reverted_apps.get_model("dataexchange", "ImporterList")
    assert "core_importerlist" in _table_names()
    assert "dataexchange_importerlist" not in _table_names()
    assert RevertedImporterList.objects.filter(pk=importer_pk).exists()

    # Leave the schema at head so the test DB stays consistent for other tests.
    _migrate(AFTER_RENAME)


BEFORE_TENANT_DERIVATION = [("dataexchange", "0007_operationlog_audit_user")]
AFTER_TENANT_DERIVATION = [("dataexchange", "0008_importerlist_tenant_protect")]


@pytest.mark.django_db(transaction=True)
def test_legacy_imports_get_the_tenant_of_their_devices():
    """
    0008 gives a legacy import without tenant the tenant of its devices, but only
    when all of them share exactly one.
    """
    old_apps = _migrate(BEFORE_TENANT_DERIVATION)
    Tenant = old_apps.get_model("tenants", "Tenant")
    ImporterList = old_apps.get_model("dataexchange", "ImporterList")
    Device = old_apps.get_model("core", "Device")

    tenant_a = Tenant.objects.create(name="A")
    tenant_b = Tenant.objects.create(name="B")
    imports = {
        name: ImporterList.objects.create(file=f"imported_csv/{name}.csv", import_format="INTCSV", tenant=tenant)
        for name, tenant in [
            ("one-tenant", None),
            ("two-tenants", None),
            ("device-without-tenant", None),
            ("no-devices", None),
            ("already-assigned", tenant_b),
        ]
    }
    for edv_id, tenant, name in [
        ("ONE-1", tenant_a, "one-tenant"),
        ("ONE-2", tenant_a, "one-tenant"),
        ("TWO-1", tenant_a, "two-tenants"),
        ("TWO-2", tenant_b, "two-tenants"),
        ("ORPHAN-1", None, "device-without-tenant"),
        ("ORPHAN-2", tenant_a, "device-without-tenant"),
        ("ASSIGNED-1", tenant_a, "already-assigned"),
    ]:
        Device.objects.create(edv_id=edv_id, tenant=tenant, username="", imported_by=imports[name])

    new_apps = _migrate(AFTER_TENANT_DERIVATION)

    tenant_names = dict(new_apps.get_model("dataexchange", "ImporterList").objects.values_list("file", "tenant__name"))
    assert tenant_names == {
        "imported_csv/one-tenant.csv": "A",
        "imported_csv/two-tenants.csv": None,
        "imported_csv/device-without-tenant.csv": None,
        "imported_csv/no-devices.csv": None,
        "imported_csv/already-assigned.csv": "B",
    }


BEFORE_ENCRYPTION = [("dataexchange", "0014_translatable_names")]
AFTER_ENCRYPTION = [("dataexchange", "0015_udbsyncconfiguration_api_token_encrypted")]


@pytest.mark.django_db(transaction=True)
def test_the_hr_token_is_encrypted_and_decrypted_on_the_way_back():
    old_apps = _migrate(BEFORE_ENCRYPTION)
    old_apps.get_model("dataexchange", "UdbSyncConfiguration").objects.create(api_token="s3cret-token")

    _migrate(AFTER_ENCRYPTION)
    stored = UdbSyncConfiguration.objects.annotate(stored=Cast("api_token", TextField())).values_list("stored")
    assert "s3cret-token" not in stored.get()[0]
    assert UdbSyncConfiguration.objects.get().api_token == "s3cret-token"

    reverted_apps = _migrate(BEFORE_ENCRYPTION)
    assert reverted_apps.get_model("dataexchange", "UdbSyncConfiguration").objects.get().api_token == "s3cret-token"

    _migrate(AFTER_ENCRYPTION)
