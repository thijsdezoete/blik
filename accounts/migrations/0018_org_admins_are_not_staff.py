from django.db import migrations
from django.db.models import Q


def clear_staff_status(apps, schema_editor):
    """Take the Django admin away from the admins of customer organizations.

    Every organization admin used to get is_staff, which is only for the
    operator of the installation. Superusers keep it.
    """
    User = apps.get_model('auth', 'User')
    admins = User.objects.filter(
        Q(groups__name='Organization Admin')
        | Q(user_permissions__codename='can_manage_organization',
            user_permissions__content_type__app_label='accounts'),
        is_staff=True, is_superuser=False,
    )
    User.objects.filter(pk__in=admins.values('pk')).update(is_staff=False)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0017_remove_review_setup_flags'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(clear_staff_status, migrations.RunPython.noop),
    ]
