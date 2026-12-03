from django.db import migrations


CODES = ('self', 'peer', 'manager', 'direct_report')


def copy_review_setup_flags(apps, schema_editor):
    ReviewSetup = apps.get_model('accounts', 'ReviewSetup')
    database = schema_editor.connection.alias
    for saved in ReviewSetup.objects.using(database).iterator():
        saved.left_out = [code for code in CODES if not getattr(saved, f'include_{code}')]
        saved.save(using=database, update_fields=['left_out'])


def restore_review_setup_flags(apps, schema_editor):
    ReviewSetup = apps.get_model('accounts', 'ReviewSetup')
    database = schema_editor.connection.alias
    for saved in ReviewSetup.objects.using(database).iterator():
        ReviewSetup.objects.using(database).filter(pk=saved.pk).update(**{
            f'include_{code}': code not in saved.left_out for code in CODES
        })


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0015_reviewsetup_left_out'),
    ]

    operations = [
        migrations.RunPython(copy_review_setup_flags, restore_review_setup_flags),
    ]
