import uuid

from django.db import migrations


GROUPS = (
    ('self', '', 0),
    ('peer', 'green', 1),
    ('manager', 'amber', 2),
    ('direct_report', 'blue', 3),
)
BATCH_SIZE = 1000


def copy_cycle_groups(apps, schema_editor):
    ReviewCycle = apps.get_model('reviews', 'ReviewCycle')
    CycleGroup = apps.get_model('reviews', 'CycleGroup')
    database = schema_editor.connection.alias
    rows = []
    for cycle in ReviewCycle.objects.using(database).iterator(chunk_size=BATCH_SIZE):
        for code, colour, position in GROUPS:
            rows.append(CycleGroup(
                cycle_id=cycle.pk, code=code, kind=code, name='', colour=colour, position=position,
                collected=getattr(cycle, f'include_{code}'),
                invitation_token=getattr(cycle, f'invitation_token_{code}') or uuid.uuid4(),
            ))
        if len(rows) >= BATCH_SIZE:
            CycleGroup.objects.using(database).bulk_create(rows, batch_size=BATCH_SIZE)
            rows = []
    if rows:
        CycleGroup.objects.using(database).bulk_create(rows, batch_size=BATCH_SIZE)


def restore_cycle_columns(apps, schema_editor):
    ReviewCycle = apps.get_model('reviews', 'ReviewCycle')
    CycleGroup = apps.get_model('reviews', 'CycleGroup')
    database = schema_editor.connection.alias
    ReviewCycle.objects.using(database).update(**{f'include_{code}': False for code, _, _ in GROUPS})
    for row in CycleGroup.objects.using(database).filter(code__in=[code for code, _, _ in GROUPS]).iterator(
        chunk_size=BATCH_SIZE
    ):
        ReviewCycle.objects.using(database).filter(pk=row.cycle_id).update(**{
            f'include_{row.code}': row.collected,
            f'invitation_token_{row.code}': row.invitation_token,
        })
    CycleGroup.objects.using(database).all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ('reviews', '0015_cyclegroup'),
    ]

    operations = [
        migrations.RunPython(copy_cycle_groups, restore_cycle_columns),
    ]
