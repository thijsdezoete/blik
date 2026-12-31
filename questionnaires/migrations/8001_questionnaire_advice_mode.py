from django.db import migrations, models
from django.utils.translation import gettext_lazy as _


class Migration(migrations.Migration):

    dependencies = [
        ("questionnaires", "0019_questionsection_uuid"),
    ]

    operations = [
        migrations.AddField(
            model_name="questionnaire",
            name="advice_mode",
            field=models.CharField(
                verbose_name=_("advice mode"),
                max_length=20,
                choices=[
                    (
                        "standard",
                        _("Standard: 5 development suggestions"),
                    ),
                    (
                        "balanced",
                        _("Balanced: 3 development + 2 strengths"),
                    ),
                ],
                default="standard",
            ),
        ),
    ]
