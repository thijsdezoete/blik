"""Account and organization management services."""
import json
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.translation import gettext as _
from core.models import Organization
from accounts.models import UserProfile, Reviewee
from reviews.models import ReviewCycle, ReviewerToken, Response
from reports.models import Report
from questionnaires.models import Questionnaire
from questionnaires.translations import get_translations_data
from subscriptions.models import Subscription
from subscriptions.services import cancel_subscription_immediately


def export_organization_data(organization):
    """
    Export all data for an organization in JSON format (GDPR compliance).

    Args:
        organization: Organization instance

    Returns:
        dict: Complete organization data export
    """
    data = {
        'organization': {
            'name': organization.name,
            'email': organization.email,
            'created_at': organization.created_at.isoformat(),
        },
        'users': [],
        'reviewees': [],
        'questionnaires': [],
        'review_cycles': [],
        'reports': [],
        'reviewer_groups': list(organization.reviewer_groups.values(
            'code', 'name', 'names', 'kind', 'colour', 'position', 'is_on',
        )),
    }

    # Export users
    for profile in UserProfile.objects.for_organization(organization).select_related('user'):
        data['users'].append({
            'username': profile.user.username,
            'email': profile.user.email,
            'is_org_admin': profile.user.has_perm('accounts.can_manage_organization'),
            'can_create_cycles_for_others': profile.can_create_cycles_for_others,
            'created_at': profile.created_at.isoformat(),
        })

    # Export reviewees
    for reviewee in Reviewee.objects.for_organization(organization):
        data['reviewees'].append({
            'name': reviewee.name,
            'email': reviewee.email,
            'department': reviewee.department,
            'is_active': reviewee.is_active,
            'is_reviewee': reviewee.is_reviewee,
            'created_at': reviewee.created_at.isoformat(),
        })

    # Export questionnaires
    questionnaires = Questionnaire.objects.for_organization(organization)

    for questionnaire in questionnaires.prefetch_related(*Questionnaire.translation_lookups()):
        q_data = {
            'name': questionnaire.name,
            'description': questionnaire.description,
            'is_active': questionnaire.is_active,
            'source_language': questionnaire.source_language,
            'template_key': questionnaire.template_key,
            'translations': get_translations_data(questionnaire),
            'sections': []
        }
        for section in questionnaire.sections.all():
            s_data = {
                'title': section.title,
                'description': section.description,
                'order': section.order,
                'translations': get_translations_data(section),
                'questions': []
            }
            for question in section.questions.all():
                options = zip(question.options_data, question.options.all())
                s_data['questions'].append({
                    'question_text': question.question_text,
                    'question_type': question.question_type,
                    'config': question.config,
                    'options': [{**data, 'translations': get_translations_data(option)} for data, option in options],
                    'labels': question.labels,
                    'descriptions': question.descriptions,
                    'action_items': question.action_items,
                    'required': question.required,
                    'order': question.order,
                    'translations': get_translations_data(question),
                })
            q_data['sections'].append(s_data)
        data['questionnaires'].append(q_data)

    # Export review cycles
    for cycle in ReviewCycle.objects.for_organization(organization).select_related('reviewee', 'questionnaire'):
        cycle_data = {
            'reviewee': cycle.reviewee.name,
            'questionnaire': cycle.questionnaire.name,
            'status': cycle.status,
            'created_at': cycle.created_at.isoformat(),
            'tokens': [],
            'responses': [],
            'groups': list(cycle.groups.values(
                'code', 'name', 'names', 'kind', 'colour', 'position', 'collected',
            )),
        }

        # Export tokens (anonymized)
        for token in cycle.tokens.all():
            cycle_data['tokens'].append({
                'category': token.category,
                'invitation_sent_at': token.invitation_sent_at.isoformat() if token.invitation_sent_at else None,
                'completed_at': token.completed_at.isoformat() if token.completed_at else None,
            })

        # Export responses (anonymized - no email/reviewer info)
        for response in cycle.responses.all():
            cycle_data['responses'].append({
                'question_id': response.question.id,
                'category': response.category,
                'answer_data': response.answer_data,
            })

        data['review_cycles'].append(cycle_data)

    # Export reports
    for report in Report.objects.for_organization(organization).select_related('cycle'):
        data['reports'].append({
            'reviewee': report.cycle.reviewee.name,
            'generated_at': report.generated_at.isoformat(),
            'report_data': report.report_data,
        })

    return data


def delete_user_account(user):
    """
    Delete a user account and associated data.

    Args:
        user: User instance to delete

    Returns:
        bool: True if successful
    """
    # Get user profile if exists
    if hasattr(user, 'profile'):
        org = user.profile.organization

        # Check if this is the last admin user in the organization
        admin_profiles = UserProfile.objects.for_organization(org).select_related('user')
        admin_count = sum(1 for p in admin_profiles if p.user.has_perm('accounts.can_manage_organization'))

        if admin_count == 1 and user.has_perm('accounts.can_manage_organization'):
            raise ValueError(_('Cannot delete the last admin user. Delete the organization instead.'))

    # Delete user (cascades to profile, tokens, etc.)
    user.delete()

    return True


def delete_organization(organization):
    """
    Delete an organization and all associated data.
    Cancels Stripe subscription if exists.

    Args:
        organization: Organization instance to delete

    Returns:
        bool: True if successful
    """
    # Cancel subscription in Stripe if exists
    try:
        subscription = Subscription.objects.get(organization=organization)
        cancel_subscription_immediately(subscription)
    except Subscription.DoesNotExist:
        pass

    # Delete organization (cascades to all related data)
    # Django cascade will handle:
    # - UserProfile (and users if needed)
    # - Reviewees
    # - Questionnaires
    # - ReviewCycles -> ReviewerTokens -> Responses
    # - Reports
    # - Subscription
    # The cascade stops at UserProfile, so the users go separately. Otherwise their emails stay taken.
    user_ids = list(organization.users.values_list('user_id', flat=True))
    with transaction.atomic():
        # Cycles protect their questionnaire, so they go before the organization's questionnaires
        ReviewCycle.objects.filter(reviewee__organization=organization).delete()
        organization.delete()
        User.objects.filter(pk__in=user_ids).delete()

    return True


def create_user_with_email_as_username(email, password=None, **extra_fields):
    """
    Create a user with email as username.

    This is the centralized function for user creation across the application
    to ensure consistency and avoid username conflicts.

    Args:
        email: User's email address (will also be used as username)
        password: Password for the user (if None, a random password will be generated)
        **extra_fields: Additional fields to pass to create_user (first_name, last_name, etc.)

    Returns:
        tuple: (user, generated_password) where generated_password is None if password was provided,
               or the randomly generated password string if password was None

    Raises:
        ValueError: If email is not provided or user already exists
    """
    if not email:
        raise ValueError(_('Email is required'))

    email = email.strip().lower()

    # Check if user with this email already exists
    if User.objects.filter(email__iexact=email).exists():
        raise ValueError(_('User with email %(email)s already exists') % {'email': email})

    # Use email as username
    username = email

    # Generate random password if not provided
    generated_password = None
    if password is None:
        password = get_random_string(16)
        generated_password = password  # Store for return value

    # Create user
    user = User.objects.create_user(
        username=username,
        email=email,
        password=password,
        **extra_fields
    )

    return user, generated_password
