from io import StringIO
from unittest.mock import patch

import stripe
from django.core.management import call_command
from django.test import TestCase, override_settings

from core.factories import OrganizationFactory
from subscriptions.admin import RoundPurchaseInlineForm
from subscriptions.billing import live_details
from subscriptions.models import CheckoutFulfilment, RoundPurchase
from subscriptions.testing import grant, patch_line_items, subscribe
from subscriptions.utils import consume_cycle_credits, stripe_customer_ids

BILLING = dict(STRIPE_SECRET_KEY='sk_test_x', STRIPE_WEBHOOK_SECRET='whsec_x',
               STRIPE_PRICE_ID_SAAS='price_saas', STRIPE_PRICE_ID_ENTERPRISE='price_ent',
               STRIPE_PRICE_ID_SINGLE='price_single')


def checkout(organization, session_id, customer='', outcome='fulfilled'):
    return CheckoutFulfilment.objects.create(
        stripe_session_id=session_id, organization=organization,
        stripe_customer_id=customer, outcome=outcome,
    )


def invoice(number, created):
    return {'number': number, 'created': created, 'total': 4598, 'currency': 'eur', 'status': 'paid',
            'invoice_pdf': f'https://stripe.example/{number}.pdf', 'hosted_invoice_url': f'https://stripe.example/{number}'}


class CyclesGivenTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()

    def test_a_new_purchase_remembers_how_many_credits_it_gave(self):
        self.assertEqual(grant(self.org, 20).cycles_given, 20)

    def test_spending_credits_does_not_change_the_number_given(self):
        purchase = grant(self.org, 20)
        consume_cycle_credits(self.org, 7)
        purchase.refresh_from_db()
        self.assertEqual((purchase.cycles_given, purchase.cycles_remaining), (20, 13))

    def test_a_number_given_set_by_hand_is_kept(self):
        purchase = RoundPurchase.objects.create(organization=self.org, cycles_given=10, cycles_remaining=4)
        self.assertEqual(purchase.cycles_given, 10)


class SourceTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()

    def test_a_purchase_with_a_checkout_is_a_purchase(self):
        purchase = RoundPurchase.objects.create(organization=self.org, fulfilment=checkout(self.org, 'cs_1'))
        self.assertEqual(purchase.source, 'purchase')

    def test_the_free_signup_credit_is_a_free_signup(self):
        purchase = RoundPurchase.objects.create(
            organization=self.org, cycles_remaining=1, free_signup_inbox='admin@acme.example')
        self.assertEqual(purchase.source, 'free_signup')

    def test_credits_added_in_admin_are_a_grant(self):
        self.assertEqual(grant(self.org).source, 'grant')


class StripeCustomerIdsTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(stripe_customer_id='cus_first')

    def test_the_customers_of_all_fulfilled_checkouts_follow_the_organizations_own(self):
        checkout(self.org, 'cs_1', 'cus_first')
        checkout(self.org, 'cs_2', 'cus_second')
        checkout(self.org, 'cs_3', 'cus_second')
        self.assertEqual(stripe_customer_ids(self.org), ['cus_first', 'cus_second'])

    def test_rejected_checkouts_and_checkouts_without_a_customer_do_not_count(self):
        checkout(self.org, 'cs_1', 'cus_rejected', outcome='rejected_existing_account')
        checkout(self.org, 'cs_2', '')
        self.assertEqual(stripe_customer_ids(self.org), ['cus_first'])

    def test_checkouts_of_other_organizations_do_not_count(self):
        checkout(OrganizationFactory(), 'cs_1', 'cus_other')
        self.assertEqual(stripe_customer_ids(self.org), ['cus_first'])

    def test_an_organization_without_a_customer_has_none(self):
        self.assertEqual(stripe_customer_ids(OrganizationFactory()), [])

    def test_a_subscriber_without_its_own_customer_uses_the_subscriptions_one(self):
        org = OrganizationFactory()
        subscribe(org)
        self.assertEqual(stripe_customer_ids(org), [f'cus_org{org.pk}'])


@override_settings(**BILLING)
class InvoicesOfAllCustomersTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(stripe_customer_id='cus_first')
        grant(self.org)
        checkout(self.org, 'cs_2', 'cus_second')

    def numbers(self, invoices_of):
        def listed(customer, limit):
            if isinstance(invoices_of[customer], Exception):
                raise invoices_of[customer]
            return {'data': invoices_of[customer]}
        with patch('subscriptions.billing.stripe.Invoice.list', side_effect=listed):
            return [i['number'] for i in live_details(self.org, None)['invoices']]

    def test_invoices_of_every_customer_are_listed_newest_first(self):
        self.assertEqual(self.numbers({
            'cus_first': [invoice('A-3', 1_700_000_300), invoice('A-1', 1_700_000_100)],
            'cus_second': [invoice('B-2', 1_700_000_200)],
        }), ['A-3', 'B-2', 'A-1'])

    def test_a_customer_that_stripe_no_longer_knows_does_not_hide_the_other_invoices(self):
        self.assertEqual(self.numbers({
            'cus_first': stripe.InvalidRequestError('No such customer', 'customer', code='resource_missing'),
            'cus_second': [invoice('B-2', 1_700_000_200)],
        }), ['B-2'])


@override_settings(**BILLING)
class BackfillCheckoutsTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(stripe_customer_id='cus_first')
        self.fulfilment = checkout(self.org, 'cs_2')
        self.purchase = RoundPurchase.objects.create(
            organization=self.org, fulfilment=self.fulfilment, cycles_given=0, cycles_remaining=0)
        patch_line_items(self, quantity=2)

    def run_command(self, *args):
        with patch('subscriptions.management.commands.backfill_stripe_customers.stripe.checkout.Session.retrieve',
                   return_value={'id': 'cs_2', 'customer': 'cus_second'}):
            call_command('backfill_stripe_customers', *args, stdout=StringIO())
        self.fulfilment.refresh_from_db()
        self.purchase.refresh_from_db()

    def test_past_checkouts_get_their_customer_and_the_credits_they_gave(self):
        self.run_command()
        self.assertEqual(self.fulfilment.stripe_customer_id, 'cus_second')
        self.assertEqual((self.purchase.cycles_given, self.purchase.cycles_remaining), (20, 0))

    def test_a_dry_run_changes_nothing(self):
        self.run_command('--dry-run')
        self.assertEqual(self.fulfilment.stripe_customer_id, '')
        self.assertEqual(self.purchase.cycles_given, 0)


class InlineFormTests(TestCase):
    def test_a_new_row_left_at_the_default_values_is_still_saved(self):
        form = RoundPurchaseInlineForm(data={'cycles_remaining': '10', 'cycles_given': '', 'note': ''},
                                       initial={'cycles_remaining': 10})
        self.assertTrue(form.has_changed())

    def test_an_untouched_existing_row_is_not_saved_again(self):
        purchase = grant(OrganizationFactory())
        form = RoundPurchaseInlineForm(
            instance=purchase, data={'cycles_remaining': '10', 'cycles_given': '10', 'note': ''})
        self.assertFalse(form.has_changed())
