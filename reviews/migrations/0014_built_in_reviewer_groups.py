from django.db import migrations


def create_built_in_reviewer_groups(apps, schema_editor):
    Organization = apps.get_model('core', 'Organization')
    ReviewerGroup = apps.get_model('reviews', 'ReviewerGroup')
    database = schema_editor.connection.alias
    rows = [
        {'code': 'peer', 'kind': 'peer', 'colour': 'green', 'position': 1},
        {'code': 'manager', 'kind': 'manager', 'colour': 'amber', 'position': 2},
        {'code': 'direct_report', 'kind': 'direct_report', 'colour': 'blue', 'position': 3},
    ]
    for organization in Organization.objects.using(database).filter(reviewer_groups__isnull=True).iterator():
        ReviewerGroup.objects.using(database).bulk_create([
            ReviewerGroup(organization_id=organization.pk, **row) for row in rows
        ])


def delete_reviewer_groups(apps, schema_editor):
    ReviewerGroup = apps.get_model('reviews', 'ReviewerGroup')
    ReviewerGroup.objects.using(schema_editor.connection.alias).all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ('reviews', '0013_reviewergroup'),
    ]

    operations = [
        migrations.RunPython(create_built_in_reviewer_groups, delete_reviewer_groups),
    ]
