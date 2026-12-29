"""Turn a completed Stripe Checkout session into an account and what it paid for.

Called by both the webhook and the success page, in either order and possibly
at the same time. One CheckoutFulfilment row per session makes that safe.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone

import stripe
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils import translation
from django.utils.translation import gettext as _

from core.languages import user_language
from core.url import get_absolute_url

from accounts.models import UserProfile
from accounts.permissions import assign_organization_admin
from accounts.services import create_user_with_email_as_username
from core.models import Organization
from .models import (
    CheckoutFulfilment, OneTimeLoginToken, Plan, RoundPurchase, Subscription,
)
from .utils import CREDITS_PER_PACK, canonical_inbox

logger = logging.getLogger(__name__)

PLAN_TYPES = ('saas', 'enterprise', 'single')


@dataclass
class Account:
    """What a checkout resolved to."""
    organization: Organization
    user: User = None
    user_created: bool = False
    password: str = None      # generated password, only when user_created
    rejection: str = None     # a CheckoutFulfilment outcome, or None


def _period(sub):
    """(start, end) timestamps. Newer Stripe API versions keep them on the
    subscription item; fall back to the old top-level fields, then trial dates."""
    item = (sub.get('items') or {}).get('data') or [{}]
    item = item[0]
    start = item.get('current_period_start') or sub.get('current_period_start') or sub.get('trial_start') or sub.get('created')
    end = item.get('current_period_end') or sub.get('current_period_end') or sub.get('trial_end')
    return start, end


def _ts(value):
    return datetime.fromtimestamp(value, tz=dt_timezone.utc) if value else None


def _create_organization(user, name, email):
    organization = Organization.objects.create(name=name, email=email)
    UserProfile.objects.create(
        user=user, organization=organization, can_create_cycles_for_others=True,
    )
    assign_organization_admin(user)
    return organization


# A free signup gets this many review-cycle credits. After that the billing page sells packs or a subscription.
FREE_SIGNUP_CREDITS = 1


@transaction.atomic
def free_signup(email, name):
    """A new user and organization with FREE_SIGNUP_CREDITS credits; None when the email has an account
    or its inbox already had a free credit (see canonical_inbox).

    Raises IntegrityError when the same email or inbox signs up at the same moment.
    """
    inbox = canonical_inbox(email)
    if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        return None
    if RoundPurchase.objects.filter(free_signup_inbox=inbox).exists():
        return None
    user, password = create_user_with_email_as_username(
        email=email, password=None, is_active=True,
    )
    organization = _create_organization(user, name or email, email)
    RoundPurchase.objects.create(
        organization=organization, cycles_remaining=FREE_SIGNUP_CREDITS, free_signup_inbox=inbox,
    )
    return Account(organization=organization, user=user, user_created=True, password=password)


def resolve_checkout_account(session):
    """Find or create the organization this checkout pays for.

    Must run inside a transaction. See the account resolution table in the spec.
    """
    is_subscription = session['mode'] == 'subscription'

    # In-app: start_checkout sets client_reference_id and metadata.user_id. A
    # Payment Link visitor can set client_reference_id from the URL, but not
    # metadata, so the reference only counts when metadata names a member of
    # that same organization.
    organization_id = session.get('client_reference_id')
    user_id = (session.get('metadata') or {}).get('user_id')
    if organization_id and user_id:
        profile = (UserProfile.objects.filter(user_id=user_id).first()
                   if str(user_id).isdigit() else None)
        if profile is not None and str(profile.organization_id) == str(organization_id):
            organization = Organization.objects.select_for_update().get(pk=profile.organization_id)
            account = Account(organization=organization, user=profile.user)
            if is_subscription and Subscription.objects.filter(
                    organization=organization).exclude(status='canceled').exists():
                account.rejection = 'rejected_duplicate_subscription'
            return account

    # Anonymous: all we have is the email typed into Stripe Checkout.
    details = session['customer_details']
    email = details['email']
    name = details.get('name') or email
    user = User.objects.filter(
        Q(email__iexact=email) | Q(username__iexact=email)
    ).order_by('date_joined').first()

    if user is None:
        user, password = create_user_with_email_as_username(
            email=email, password=None, is_active=True,
        )
        return Account(organization=_create_organization(user, name, email),
                       user=user, user_created=True, password=password)

    profile = UserProfile.objects.filter(user=user).select_related('organization').first()
    if profile is None:
        # A superuser, or a user whose organization was deleted. Reuse the
        # user as-is: credentials and active flag are not touched.
        return Account(organization=_create_organization(user, name, user.email), user=user)

    if is_subscription:
        # An anonymous checkout must never change an existing organization's billing.
        return Account(organization=profile.organization, user=user,
                       rejection='rejected_existing_account')
    return Account(organization=profile.organization, user=user)


def _packs(session):
    """Packs paid for in a single-round session: the quantity of its one line item."""
    items = stripe.checkout.Session.list_line_items(session['id'], limit=1)
    return items['data'][0]['quantity'] if items['data'] else 1


@transaction.atomic
def _fulfil(session, plan_type, stripe_subscription):
    """All writes for one session, or none. Returns (fulfilment, created, account)."""
    fulfilment, created = CheckoutFulfilment.objects.get_or_create(
        stripe_session_id=session['id'],
    )
    if not created:
        # Already processed. A concurrent caller waits on the unique index
        # until the first one commits, then lands here.
        return fulfilment, False, None
    fulfilment.stripe_customer_id = session.get('customer') or ''

    # A subscription session fulfilled before CheckoutFulfilment existed has no
    # row, but its Subscription is on file. Replaying it must not look like a
    # second subscription and cancel the customer's live one.
    if stripe_subscription is not None:
        known = Subscription.objects.filter(
            stripe_subscription_id=session['subscription']).first()
        if known is not None:
            fulfilment.organization = known.organization
            fulfilment.save()
            return fulfilment, False, None

    account = resolve_checkout_account(session)

    if account.rejection:
        # Still in trial, so nothing was charged. Inside the transaction: if
        # the cancel fails, everything rolls back and the event is retried.
        if stripe_subscription['status'] != 'canceled':
            stripe.Subscription.cancel(session['subscription'])
    elif stripe_subscription is not None:
        start, end = _period(stripe_subscription)
        # A returning subscriber replaces its canceled row; only canceled ones get here.
        Subscription.objects.update_or_create(
            organization=account.organization,
            defaults=dict(
                plan=Plan.objects.get(plan_type=plan_type),
                stripe_customer_id=session['customer'],
                stripe_subscription_id=session['subscription'],
                status=stripe_subscription.get('status', 'trialing'),
                current_period_start=_ts(start),
                current_period_end=_ts(end),
                cancel_at_period_end=False,
                canceled_at=None,
                trial_start=_ts(stripe_subscription.get('trial_start')),
                trial_end=_ts(stripe_subscription.get('trial_end')),
                trial_reminder_3_days_sent_at=None,
                trial_reminder_1_day_sent_at=None,
            ),
        )
    else:
        RoundPurchase.objects.create(
            organization=account.organization, fulfilment=fulfilment,
            cycles_remaining=CREDITS_PER_PACK * _packs(session),
        )

    if not account.rejection and session.get('customer') and not account.organization.stripe_customer_id:
        account.organization.stripe_customer_id = session['customer']
        account.organization.save(update_fields=['stripe_customer_id'])

    if account.user_created:
        OneTimeLoginToken.objects.create(
            user=account.user, fulfilment=fulfilment,
            expires_at=timezone.now() + timedelta(hours=1),
        )

    fulfilment.outcome = account.rejection or 'fulfilled'
    fulfilment.organization = account.organization
    fulfilment.user = account.user
    fulfilment.user_created = account.user_created
    fulfilment.save()
    return fulfilment, True, account


def _send_emails(fulfilment, account, stripe_subscription_id):
    """After commit, once. A failure is logged and never undoes the grant.

    A new user gets the welcome email. An existing organization that starts a
    subscription gets the trial confirmation instead.
    """
    try:
        if account.user_created:
            from core.email import send_welcome_email
            send_welcome_email(account.user, account.organization, password=account.password)
        elif fulfilment.outcome == 'rejected_existing_account':
            from core.email import send_email
            with translation.override(user_language(account.user)):
                send_email(
                    subject=_('You already have a Blik360 account'),
                    message=render_to_string('emails/existing_account.txt', {
                        'user': account.user,
                        'login_url': get_absolute_url('login'),
                    }),
                    recipient_list=[account.user.email],
                )
        elif fulfilment.outcome == 'fulfilled' and stripe_subscription_id:
            from .emails import send_subscription_confirmed_email
            subscription = Subscription.objects.get(stripe_subscription_id=stripe_subscription_id)
            send_subscription_confirmed_email(subscription, 'started')
    except Exception:
        logger.exception("Checkout %s was fulfilled but its email failed",
                         fulfilment.stripe_session_id)


def fulfil_checkout(session):
    """Idempotently fulfil a completed Checkout session.

    Returns the CheckoutFulfilment, or None when the session is not ours or
    not paid. Raises on failure, with nothing written, so the caller can retry.
    """
    plan_type = (session.get('metadata') or {}).get('plan_type')
    if plan_type not in PLAN_TYPES:
        logger.warning("Ignoring checkout session %s: no known plan_type", session.get('id'))
        return None

    if session.get('status') != 'complete':
        logger.warning("Ignoring checkout session %s: not complete", session.get('id'))
        return None

    is_subscription = session['mode'] == 'subscription'
    if not is_subscription and session.get('payment_status') != 'paid':
        logger.warning("Ignoring unpaid checkout session %s", session.get('id'))
        return None

    stripe_subscription = None
    if is_subscription:
        stripe_subscription = stripe.Subscription.retrieve(session['subscription']).to_dict()

    try:
        fulfilment, created, account = _fulfil(session, plan_type, stripe_subscription)
    except IntegrityError:
        # Another checkout created the same user at the same moment. Its
        # transaction has committed by now, so a second pass finds that user.
        fulfilment, created, account = _fulfil(session, plan_type, stripe_subscription)

    if created:
        _send_emails(fulfilment, account, session['subscription'] if is_subscription else None)
    return fulfilment
