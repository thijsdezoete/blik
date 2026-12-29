"""One-off: give every paying organization its Stripe customer, so invoices and the portal work.

Subscribers get the customer of their subscription. Round buyers get the
customer of their newest checkout, read from Stripe. Organizations that
already have one are not changed.

Every past checkout also gets its own Stripe customer, and its round purchase
the number of credits it gave. Safe to run more than once.
"""
import stripe
from django.conf import settings
from django.core.management.base import BaseCommand

from core.models import Organization
from subscriptions.fulfilment import _packs
from subscriptions.models import CheckoutFulfilment, Subscription
from subscriptions.utils import CREDITS_PER_PACK


class Command(BaseCommand):
    help = 'Set the Stripe customer of organizations and past checkouts, and the credits each past purchase gave'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Show what would change, change nothing')

    def handle(self, *args, dry_run=False, **options):
        stripe.api_key = settings.STRIPE_SECRET_KEY
        for organization in Organization.objects.filter(stripe_customer_id=''):
            customer_id = (Subscription.objects.filter(organization=organization).exclude(status='canceled')
                           .values_list('stripe_customer_id', flat=True).first())
            if not customer_id:
                customer_id = self._from_checkouts(organization)
            if not customer_id:
                continue
            self.stdout.write(f'{organization.pk} {organization.name}: {customer_id}')
            if not dry_run:
                organization.stripe_customer_id = customer_id
                organization.save(update_fields=['stripe_customer_id'])
        self._checkouts(dry_run)

    def _checkouts(self, dry_run):
        for fulfilment in CheckoutFulfilment.objects.filter(stripe_customer_id='').select_related('round_purchase'):
            purchase = getattr(fulfilment, 'round_purchase', None)
            try:
                session = stripe.checkout.Session.retrieve(fulfilment.stripe_session_id)
                given = CREDITS_PER_PACK * _packs(session) if purchase else None
            except stripe.StripeError as e:
                self.stderr.write(f'{fulfilment.stripe_session_id}: {e}')
                continue
            customer_id = session['customer'] or ''
            self.stdout.write(f'{fulfilment.stripe_session_id}: customer {customer_id}, credits given {given}')
            if dry_run:
                continue
            fulfilment.stripe_customer_id = customer_id
            fulfilment.save(update_fields=['stripe_customer_id'])
            if purchase:
                purchase.cycles_given = given
                purchase.save(update_fields=['cycles_given'])

    def _from_checkouts(self, organization):
        fulfilments = (CheckoutFulfilment.objects
                       .filter(organization=organization, outcome='fulfilled')
                       .order_by('-created_at'))
        for fulfilment in fulfilments:
            try:
                customer_id = stripe.checkout.Session.retrieve(fulfilment.stripe_session_id)['customer']
            except stripe.StripeError as e:
                self.stderr.write(f'{fulfilment.stripe_session_id}: {e}')
                continue
            if customer_id:
                return customer_id
        return None
