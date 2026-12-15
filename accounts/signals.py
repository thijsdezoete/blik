"""
Signal handlers for user registration
"""
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from core.models import Organization
from core.email import send_welcome_email
from .models import UserProfile

User = get_user_model()


# NOTE: Allauth signals removed - registration now only via Stripe or invitations
# User profile creation happens in:
# 1. Stripe webhook (subscriptions/views.py) - primary registration path
# 2. Invitation acceptance (accounts/invitation_views.py) - team member invites


@receiver(post_save, sender=UserProfile)
def add_person_of_user(sender, instance, created, **kwargs):
    """
    A user who is nobody in the organization yet becomes a person who can review others, and takes no seat.
    An admin makes them a reviewee when they get reviews. Somebody who is there stays what they are.
    """
    if not created:
        return
    from accounts.people import add_reviewer, find_person

    user = instance.user
    if find_person(instance.organization, user.email) is None:
        add_reviewer(instance.organization, email=user.email, name=user.get_full_name() or user.username)
