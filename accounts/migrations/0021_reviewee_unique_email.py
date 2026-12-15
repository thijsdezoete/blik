import django.db.models.functions.text
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0020_merge_people_by_email'),
    ]

    operations = [
        migrations.AlterUniqueTogether(
            name='reviewee',
            unique_together=set(),
        ),
        migrations.AddConstraint(
            model_name='reviewee',
            constraint=models.UniqueConstraint(
                models.F('organization'), django.db.models.functions.text.Lower('email'),
                name='reviewee_unique_email'),
        ),
    ]
