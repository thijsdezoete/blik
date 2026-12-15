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
def create_reviewee_from_user(sender, instance, created, **kwargs):
    """
    A user who is nobody in the organization yet becomes a reviewee, so that team members are in the list.
    Somebody who is there stays what they are: an accepted invitation makes them a reviewee itself.
    """
    if not created:
        return
    from accounts.people import find_person, make_reviewee

    user = instance.user
    if find_person(instance.organization, user.email) is None:
        make_reviewee(instance.organization, email=user.email, name=user.get_full_name() or user.username)
