from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('reviews', '0021_reviewcycle_send_report_email'),
        ('core', '0010_organization_default_language'),
    ]

    operations = [
        migrations.CreateModel(
            name='Campaign',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name='ID',
                    ),
                ),
                (
                    'created_at',
                    models.DateTimeField(
                        auto_now_add=True,
                        verbose_name='created at',
                    ),
                ),
                (
                    'updated_at',
                    models.DateTimeField(
                        auto_now=True,
                        verbose_name='updated at',
                    ),
                ),
                (
                    'name',
                    models.CharField(max_length=255, verbose_name='name'),
                ),
                (
                    'description',
                    models.TextField(blank=True, verbose_name='description'),
                ),
                (
                    'start_date',
                    models.DateField(
                        blank=True,
                        null=True,
                        verbose_name='start date',
                    ),
                ),
                (
                    'end_date',
                    models.DateField(
                        blank=True,
                        null=True,
                        verbose_name='end date',
                    ),
                ),
                (
                    'is_archived',
                    models.BooleanField(
                        default=False,
                        verbose_name='archived',
                    ),
                ),
                (
                    'organization',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='campaigns',
                        to='core.organization',
                        verbose_name='organization',
                    ),
                ),
            ],
            options={
                'db_table': 'campaigns',
                'ordering': ['-created_at'],
                'verbose_name': 'campaign',
                'verbose_name_plural': 'campaigns',
            },
        ),
        migrations.AddField(
            model_name='reviewcycle',
            name='campaign',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='review_cycles',
                to='reviews.campaign',
                verbose_name='campaign',
            ),
        ),
    ]
