"""
Raise the stored events from INFO to SUCCESS: something happened (a user, group
or settings change, an admin action, a copied import, the cleanup's own record).
INFO is left to entries in which nothing changed, the only ones the cleanup
removes by age: the HR sync runs, among them old runs copied without a status.

After the migrations that copied older logs into the journal at INFO.
Self-contained, as data migrations must be. The reverse does nothing: which
entries were INFO is not recorded.
"""

from django.db import migrations, models

# JournalEntry.Level
SUCCESS, INFO = 5, 6


def raise_events(apps, schema_editor):
    JournalEntry = apps.get_model("journal", "JournalEntry")
    JournalEntry.objects.filter(level=INFO).exclude(source="dataexchange.hr_sync").update(level=SUCCESS)


class Migration(migrations.Migration):
    dependencies = [
        ("journal", "0002_journalentry_subject_index"),
        ("core", "0078_copy_admin_actions_to_journal"),
        ("dataexchange", "0011_copy_hr_sync_runs_to_journal"),
    ]

    operations = [
        migrations.AlterField(
            model_name="journalentry",
            name="level",
            field=models.PositiveSmallIntegerField(
                choices=[(2, "Critical"), (3, "Error"), (4, "Warning"), (5, "Success"), (6, "Info")],
                default=5,
                verbose_name="Level",
            ),
        ),
        migrations.RunPython(raise_events, migrations.RunPython.noop),
    ]
