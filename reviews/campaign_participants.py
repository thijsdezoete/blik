"""Participant selection and preview for assessment campaigns."""

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models.functions import Lower

from accounts.models import Reviewee
from accounts.org_import import (
    guess_mapping,
    map_rows,
    read_table,
)
from reviews.models import ReviewCycle


def normalize_participant(name, email, department=''):
    """Validate and normalise one participant."""
    name = ' '.join((name or '').split())
    email = (email or '').strip().lower()
    department = (department or '').strip()

    if not name:
        raise ValidationError('Participant name is required.')

    if len(name) > 255:
        raise ValidationError('Participant name is too long.')

    try:
        validate_email(email)
    except ValidationError:
        raise ValidationError(
            f'Invalid participant email: {email}'
        )

    if len(department) > 255:
        raise ValidationError('Department name is too long.')

    return {
        'name': name,
        'email': email,
        'department': department,
    }


def participants_from_csv(raw):
    """Read the existing Blik Org Chart CSV format."""
    headers, rows = read_table(raw)

    if not rows:
        raise ValidationError('The CSV contains no participants.')

    mapping = guess_mapping(headers)
    mapped, errors = map_rows(headers, rows, mapping)

    if errors:
        raise ValidationError(errors)

    return [
        normalize_participant(
            row['name'],
            row['email'],
            row.get('department', ''),
        )
        for row in mapped
    ]


def participants_from_existing(organization, ids):
    """Select existing employees belonging to this organisation."""
    try:
        selected_ids = set(int(pk) for pk in ids)
    except (TypeError, ValueError):
        raise ValidationError('Invalid employee selection.')

    if not selected_ids:
        return []

    employees = list(
        Reviewee.objects.filter(
            organization=organization,
            is_active=True,
            pk__in=selected_ids,
        )
    )

    if len(employees) != len(selected_ids):
        raise ValidationError(
            'One or more employees are unavailable.'
        )

    return [
        normalize_participant(
            person.name,
            person.email,
            person.department,
        )
        for person in employees
    ]


def preview_participants(organization, questionnaire, participants):
    """Classify participants without modifying the database."""
    if questionnaire.organization_id != organization.id:
        raise ValidationError(
            'Questionnaire belongs to another organisation.'
        )

    if not questionnaire.is_active:
        raise ValidationError('Questionnaire is archived.')

    seen = set()
    result = []

    emails = {
        row['email'].lower()
        for row in participants
    }

    existing = {
        person.email.lower(): person
        for person in Reviewee.objects.filter(
            organization=organization,
        ).annotate(
            email_lower=Lower('email')
        ).filter(
            email_lower__in=emails
        )
    }

    active_reviewee_ids = set(
        ReviewCycle.objects.filter(
            reviewee__organization=organization,
            status='active',
        ).values_list('reviewee_id', flat=True)
    )

    for row in participants:
        email = row['email'].lower()
        person = existing.get(email)

        if email in seen:
            status = 'duplicate'
        elif person and person.id in active_reviewee_ids:
            status = 'already_active'
        elif person and not person.is_active:
            status = 'inactive'
        else:
            status = 'ready'

        seen.add(email)

        result.append({
            **row,
            'reviewee_id': person.id if person else None,
            'status': status,
            'is_new_employee': person is None,
        })

    return result


# Session-based selection shared by existing, manual and CSV entry.
# No employee or review-cycle records are created at this stage.

CAMPAIGN_SELECTION_KEY = 'campaign_participant_selection'


def save_participant_selection(request, campaign, participants):
    """Save a campaign-specific selection pending confirmation."""
    request.session[CAMPAIGN_SELECTION_KEY] = {
        'campaign_id': campaign.pk,
        'organization_id': campaign.organization_id,
        'participants': participants,
    }
    request.session.modified = True


def load_participant_selection(request, campaign):
    """Return only a selection belonging to this campaign."""
    saved = request.session.get(CAMPAIGN_SELECTION_KEY, {})

    if (
        saved.get('campaign_id') != campaign.pk
        or saved.get('organization_id') != campaign.organization_id
    ):
        return []

    return saved.get('participants', [])


def clear_participant_selection(request):
    """Remove the selection after successful cycle creation."""
    request.session.pop(CAMPAIGN_SELECTION_KEY, None)
    request.session.modified = True


def merge_participant_selection(existing, additions):
    """Combine entry methods without silently discarding duplicates.

    Duplicate emails are retained for the confirmation preview,
    where administrators can see and resolve them.
    """
    return [*existing, *additions]
