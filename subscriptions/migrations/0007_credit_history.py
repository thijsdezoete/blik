from django.db import migrations, models
from django.db.models import F


def set_cycles_given(apps, schema_editor):
    RoundPurchase = apps.get_model('subscriptions', 'RoundPurchase')
    RoundPurchase.objects.update(cycles_given=F('cycles_remaining'))
    RoundPurchase.objects.exclude(free_signup_inbox__isnull=True).exclude(free_signup_inbox='').update(cycles_given=1)


class Migration(migrations.Migration):

    dependencies = [
        ('subscriptions', '0006_roundpurchase_free_signup_inbox'),
    ]

    operations = [
        migrations.AddField(
            model_name='checkoutfulfilment',
            name='stripe_customer_id',
            field=models.CharField(blank=True, max_length=255, verbose_name='Stripe customer ID'),
        ),
        migrations.AddField(
            model_name='roundpurchase',
            name='cycles_given',
            field=models.PositiveIntegerField(
                blank=True, default=0, help_text='Empty: the same as the review cycles remaining.',
                verbose_name='review cycles given',
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='roundpurchase',
            name='note',
            field=models.CharField(
                blank=True, help_text='The customer sees this note on the Billing page.', max_length=255,
                verbose_name='note',
            ),
        ),
        migrations.RunPython(set_cycles_given, migrations.RunPython.noop),
    ]
