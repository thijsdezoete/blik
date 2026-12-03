from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reviews', '0017_remove_cycle_group_columns'),
    ]

    operations = [
        migrations.AddField(
            model_name='reviewergroup',
            name='names',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name='cyclegroup',
            name='names',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
