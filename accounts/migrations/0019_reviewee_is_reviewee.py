from django.db import migrations, models


class Migration(migrations.Migration):
    """Everybody who is there now stays a reviewee: nobody recorded who was added only as a reviewer."""

    dependencies = [
        ('accounts', '0018_org_admins_are_not_staff'),
    ]

    operations = [
        migrations.AddField(
            model_name='reviewee',
            name='is_reviewee',
            field=models.BooleanField(
                default=True, help_text='Gets reviews. Without it the person only reviews others.',
                verbose_name='reviewee'),
        ),
    ]
