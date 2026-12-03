"""
Import Service for Blik Organization Data

This module provides functionality to import previously exported organization data,
enabling backup restoration, data migration, and organization cloning.
"""

import json
import re
from datetime import datetime
from django.conf import settings
from django.db import transaction
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.utils.crypto import get_random_string
from django.utils import timezone
from django.utils.translation import gettext as _
from core.languages import is_language
from questionnaires.action_items import add_action_item_keys
from questionnaires.answer_options import save_options
from questionnaires.legacy_config import move_texts_out_of_config
from questionnaires.shipped import TEMPLATE_NAMES
from questionnaires.translations import import_translations
from reviews.group_settings import (
    GroupError, MAX_GROUPS_ON, check_name_available, clean_name, clean_names, lock_and_ensure_groups,
)
from reviews.groups import (
    BUILT_IN, CHART_KINDS, OTHER, RESERVED_CODES, SELF, built_in_rows, by_code, forget_groups, group_from_row,
)
from reviews.models import CycleGroup, ReviewerGroup
from reviews.palette import PALETTE
from subscriptions.utils import NoCycleCredits


def validate_import_data(data):
    """
    Validate the structure and content of import data.

    Args:
        data: Parsed JSON data from import file

    Returns:
        dict: {
            'valid': bool,
            'errors': list of error messages,
            'warnings': list of warning messages
        }
    """
    errors = []
    warnings = []

    def add_warning(msg, **context):
        warnings.append(msg % context)

    # Check top-level structure
    if not isinstance(data, dict):
        errors.append(_('Import data must be a JSON object'))
        return {'valid': False, 'errors': errors, 'warnings': warnings}

    # Required top-level keys
    required_keys = ['organization']
    for key in required_keys:
        if key not in data:
            errors.append(_("Missing required top-level key: '%(key)s'") % {'key': key})

    # Validate organization structure
    if 'organization' in data:
        org_data = data['organization']
        if not isinstance(org_data, dict):
            errors.append(_("'%(key)s' must be an object") % {'key': 'organization'})
        else:
            if 'name' not in org_data:
                errors.append(_("Organization missing required field: '%(field)s'") % {'field': 'name'})
            if 'email' not in org_data:
                add_warning(_("Organization missing '%(field)s' field"), field='email')

    # Validate users structure
    if 'users' in data:
        if not isinstance(data['users'], list):
            errors.append(_("'%(key)s' must be an array") % {'key': 'users'})
        else:
            for idx, user in enumerate(data['users']):
                if not isinstance(user, dict):
                    errors.append(_('User at index %(index)s must be an object') % {'index': idx})
                    continue

                required_user_fields = ['username', 'email']
                for field in required_user_fields:
                    if field not in user:
                        errors.append(_("User at index %(index)s missing required field: '%(field)s'") % {'index': idx, 'field': field})

    # Validate reviewees structure
    if 'reviewees' in data:
        if not isinstance(data['reviewees'], list):
            errors.append(_("'%(key)s' must be an array") % {'key': 'reviewees'})
        else:
            for idx, reviewee in enumerate(data['reviewees']):
                if not isinstance(reviewee, dict):
                    errors.append(_('Reviewee at index %(index)s must be an object') % {'index': idx})
                    continue

                required_fields = ['name', 'email']
                for field in required_fields:
                    if field not in reviewee:
                        errors.append(_("Reviewee at index %(index)s missing required field: '%(field)s'") % {'index': idx, 'field': field})

    # Validate questionnaires structure
    if 'questionnaires' in data:
        if not isinstance(data['questionnaires'], list):
            errors.append(_("'%(key)s' must be an array") % {'key': 'questionnaires'})
        else:
            for idx, questionnaire in enumerate(data['questionnaires']):
                if not isinstance(questionnaire, dict):
                    errors.append(_('Questionnaire at index %(index)s must be an object') % {'index': idx})
                    continue

                if 'name' not in questionnaire:
                    errors.append(_("Questionnaire at index %(index)s missing '%(field)s'") % {'index': idx, 'field': 'name'})

                if 'sections' not in questionnaire:
                    add_warning(
                        _("Questionnaire at index %(index)s missing '%(field)s' (empty questionnaire)"),
                        index=idx,
                        field='sections',
                    )
                elif not isinstance(questionnaire['sections'], list):
                    errors.append(_("Questionnaire at index %(index)s '%(field)s' must be an array") % {'index': idx, 'field': 'sections'})
                else:
                    # Validate sections
                    for s_idx, section in enumerate(questionnaire['sections']):
                        if 'title' not in section:
                            errors.append(_("Questionnaire %(index)s section %(section)s missing '%(field)s'") % {'index': idx, 'section': s_idx, 'field': 'title'})
                        if 'questions' in section and not isinstance(section['questions'], list):
                            errors.append(_("Questionnaire %(index)s section %(section)s '%(field)s' must be an array") % {'index': idx, 'section': s_idx, 'field': 'questions'})

    if 'reviewer_groups' in data:
        if not isinstance(data['reviewer_groups'], list):
            errors.append(_("'%(key)s' must be an array") % {'key': 'reviewer_groups'})
        else:
            for idx, row in enumerate(data['reviewer_groups']):
                if not isinstance(row, dict):
                    errors.append(_('Reviewer group at index %(index)s must be an object') % {'index': idx})

    # Validate review_cycles structure
    if 'review_cycles' in data:
        if not isinstance(data['review_cycles'], list):
            errors.append(_("'%(key)s' must be an array") % {'key': 'review_cycles'})
        else:
            for idx, cycle in enumerate(data['review_cycles']):
                if not isinstance(cycle, dict):
                    errors.append(_('Review cycle at index %(index)s must be an object') % {'index': idx})
                    continue

                required_fields = ['reviewee', 'questionnaire', 'status']
                for field in required_fields:
                    if field not in cycle:
                        errors.append(_("Review cycle at index %(index)s missing '%(field)s'") % {'index': idx, 'field': field})

    # Validate reports structure
    if 'reports' in data:
        if not isinstance(data['reports'], list):
            errors.append(_("'%(key)s' must be an array") % {'key': 'reports'})
        else:
            for idx, report in enumerate(data['reports']):
                if not isinstance(report, dict):
                    errors.append(_('Report at index %(index)s must be an object') % {'index': idx})
                    continue

                if 'reviewee' not in report:
                    errors.append(_("Report at index %(index)s missing '%(field)s'") % {'index': idx, 'field': 'reviewee'})
                if 'report_data' not in report:
                    add_warning(
                        _("Report at index %(index)s missing '%(field)s' (empty report)"),
                        index=idx,
                        field='report_data',
                    )

    return {
        'valid': len(errors) == 0,
        'errors': errors,
        'warnings': warnings,
    }


def generate_import_preview(data):
    """
    Generate a preview summary of what will be imported.

    Args:
        data: Parsed JSON data from import file

    Returns:
        dict: Preview information for display to user
    """
    preview = {
        'organization_name': data.get('organization', {}).get('name', _('Unknown')),
        'organization_email': data.get('organization', {}).get('email', _('Not specified')),
        'counts': {
            'users': len(data.get('users', [])),
            'reviewees': len(data.get('reviewees', [])),
            'questionnaires': len(data.get('questionnaires', [])),
            'review_cycles': len(data.get('review_cycles', [])),
            'reports': len(data.get('reports', [])),
        },
        'questionnaire_details': [],
        'total_questions': 0,
    }

    # Add questionnaire details
    for q in data.get('questionnaires', []):
        sections_count = len(q.get('sections', []))
        questions_count = sum(
            len(s.get('questions', []))
            for s in q.get('sections', [])
        )

        preview['questionnaire_details'].append({
            'name': q.get('name', _('Unnamed')),
            'sections': sections_count,
            'questions': questions_count,
        })
        preview['total_questions'] += questions_count

    return preview


def import_reviewees(organization, reviewees_data, conflict_resolution='skip'):
    """
    Import reviewees into organization.

    Args:
        organization: Organization instance
        reviewees_data: List of reviewee dicts from export
        conflict_resolution: 'skip', 'overwrite', or 'duplicate'

    Returns:
        dict: Import result with counts and warnings
    """
    from accounts.models import Reviewee

    result = {
        'created': 0,
        'updated': 0,
        'skipped': 0,
        'warnings': [],
        'errors': [],
    }

    def add_warning(msg, **context):
        result['warnings'].append(msg % context)

    for reviewee_data in reviewees_data:
        try:
            name = reviewee_data['name']
            email = reviewee_data['email']

            # Check if reviewee exists (match by email within organization)
            existing = Reviewee.objects.filter(
                organization=organization,
                email=email
            ).first()

            if existing:
                if conflict_resolution == 'skip':
                    result['skipped'] += 1
                    continue

                elif conflict_resolution == 'overwrite':
                    existing.name = name
                    existing.department = reviewee_data.get('department', '')
                    existing.is_active = reviewee_data.get('is_active', True)
                    existing.save()
                    result['updated'] += 1
                    continue

                elif conflict_resolution == 'duplicate':
                    # Create with modified email
                    original_email = email
                    email = f"imported_{email}"
                    add_warning(
                        _('Created duplicate reviewee: %(name)s with email %(email)s (original: %(original)s)'),
                        name=name,
                        email=email,
                        original=original_email,
                    )

            # Create new reviewee
            Reviewee.objects.create(
                organization=organization,
                name=name,
                email=email,
                department=reviewee_data.get('department', ''),
                is_active=reviewee_data.get('is_active', True),
            )
            result['created'] += 1

        except Exception as e:
            result['errors'].append(_('Failed to import reviewee %(reviewee)s: %(error)s') % {
                'reviewee': reviewee_data.get('email', _('unknown')), 'error': str(e),
            })

    return result


def import_questionnaires(organization, questionnaires_data, conflict_resolution='skip'):
    """
    Import questionnaires with sections and questions.

    Args:
        organization: Organization instance
        questionnaires_data: List of questionnaire dicts from export
        conflict_resolution: 'skip', 'overwrite', or 'duplicate'

    Returns:
        dict: Import result with counts and warnings
    """
    from questionnaires.models import Questionnaire, QuestionSection, Question

    result = {
        'created': 0,
        'updated': 0,
        'skipped': 0,
        'warnings': [],
        'errors': [],
        'questionnaire_map': {},  # name -> instance for later reference
    }

    def add_warning(msg, **context):
        result['warnings'].append(msg % context)

    for q_data in questionnaires_data:
        try:
            name = q_data['name']
            source_language = q_data.get('source_language')

            # Exports from before translations are in the default language
            if not is_language(source_language):
                source_language = settings.LANGUAGE_CODE

            template_key = q_data.get('template_key')

            if not isinstance(template_key, str) or template_key not in TEMPLATE_NAMES:
                template_key = ''

            # Check if questionnaire exists
            existing = Questionnaire.objects.filter(
                organization=organization,
                name=name
            ).first()

            questionnaire_to_update = None

            if existing:
                if conflict_resolution == 'skip':
                    result['skipped'] += 1
                    result['questionnaire_map'][name] = existing
                    continue

                elif conflict_resolution == 'overwrite':
                    # Delete existing sections/questions and recreate
                    existing.sections.all().delete()
                    existing.translations.all().delete()
                    questionnaire_to_update = existing

                elif conflict_resolution == 'duplicate':
                    # Create with modified name
                    original_name = name
                    name = _('%(name)s (imported)') % {'name': name}
                    add_warning(
                        _('Created duplicate questionnaire: %(name)s (original: %(original)s)'),
                        name=name,
                        original=original_name,
                    )

            # Create or update questionnaire
            if questionnaire_to_update:
                questionnaire = questionnaire_to_update
                questionnaire.description = q_data.get('description', '')
                questionnaire.is_active = q_data.get('is_active', True)
                questionnaire.source_language = source_language
                questionnaire.template_key = template_key
                questionnaire.save()
                result['updated'] += 1
            else:
                questionnaire = Questionnaire.objects.create(
                    organization=organization,
                    name=name,
                    description=q_data.get('description', ''),
                    is_active=q_data.get('is_active', True),
                    source_language=source_language,
                    template_key=template_key,
                )
                result['created'] += 1

            import_translations(questionnaire, q_data.get('translations'), source_language)

            # Store mapping
            result['questionnaire_map'][q_data['name']] = questionnaire

            # Import sections and questions
            for section_data in q_data.get('sections', []):
                section = QuestionSection.objects.create(
                    questionnaire=questionnaire,
                    title=section_data['title'],
                    description=section_data.get('description', ''),
                    order=section_data.get('order', 0),
                )
                import_translations(section, section_data.get('translations'), source_language)

                # Import questions
                for question_data in section_data.get('questions', []):
                    question = Question.objects.create(
                        section=section,
                        question_text=question_data['question_text'],
                        question_type=question_data.get('question_type', 'text'),
                        config=question_data.get('config', {}),
                        labels=question_data.get('labels', {}),
                        descriptions=question_data.get('descriptions', {}),
                        action_items=add_action_item_keys(question_data.get('action_items') or []),
                        required=question_data.get('required', False),
                        order=question_data.get('order', 0),
                    )
                    import_translations(question, question_data.get('translations'), source_language)
                    options = question_data.get('options', [])
                    save_options(question, [(None, option['label'], option.get('weight')) for option in options])

                    for option, option_data in zip(question.options.all(), options):
                        import_translations(option, option_data.get('translations'), source_language)

                    # Older exports keep the options and labels in the config
                    move_texts_out_of_config(question)

        except Exception as e:
            result['errors'].append(_('Failed to import questionnaire %(questionnaire)s: %(error)s') % {
                'questionnaire': q_data.get('name', _('unknown')), 'error': str(e),
            })

    return result


def _read_group_rows(rows, warnings, *, flag):
    """Keep file codes, but leave out rows that cannot be stored safely."""
    valid = []
    if not isinstance(rows, list):
        warnings.append(_("'%(key)s' must be an array") % {
            'key': 'groups' if flag == 'collected' else 'reviewer_groups',
        })
        return valid
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            warnings.append(_('Reviewer group at index %(index)s must be an object') % {'index': index})
            continue
        code = row.get('code', '')
        valid_code = isinstance(code, str) and re.fullmatch(r'[a-z0-9_]{1,20}', code)
        try:
            if not valid_code:
                raise ValueError
            built_in = by_code(BUILT_IN).get(code)
            kind = built_in.kind if flag == 'collected' and built_in else row.get('kind')
            is_self = flag == 'collected' and code == SELF and kind == SELF
            if not is_self and (code in RESERVED_CODES or kind not in (*CHART_KINDS, OTHER)):
                raise ValueError
            enabled = row.get(flag, True)
            if not isinstance(enabled, bool):
                raise ValueError
            if is_self:
                cleaned = {'code': SELF, 'kind': SELF, 'collected': enabled}
            else:
                name, names = row.get('name', ''), row.get('names', {})
                position = row.get('position', 1)
                if (not isinstance(name, str) or not isinstance(names, dict)
                        or any(not isinstance(value, str) for value in names.values())
                        or type(position) is not int or not 1 <= position <= 32767):
                    raise ValueError
                cleaned = {
                    'code': code, 'kind': kind,
                    'name': clean_name(name, built_in=code in by_code(BUILT_IN)),
                    'names': clean_names(names), 'position': position,
                    'colour': row.get('colour') if isinstance(row.get('colour'), str) else '',
                    flag: enabled,
                }
            valid.append(cleaned)
        except ValueError:
            warnings.append(_('Skipped reviewer group %(code)s: invalid group data.') % {
                'code': code if valid_code else index,
            })
    ordered = {}
    for row in sorted(valid, key=lambda row: row.get('position', 0)):
        if row['code'] in ordered:
            warnings.append(_('Skipped reviewer group %(code)s: duplicate code.') % {'code': row['code']})
        else:
            ordered[row['code']] = row
    return list(ordered.values())


@transaction.atomic
def import_reviewer_groups(organization, rows) -> dict:
    locked = lock_and_ensure_groups(organization)
    result = {'imported': 0, 'warnings': []}
    rows = _read_group_rows(rows, result['warnings'], flag='is_on')
    existing = {row.code: row for row in locked.reviewer_groups.all()}
    incoming = {row['code'] for row in rows}
    active = [row for code, row in existing.items() if row.is_on and code not in incoming]
    changed = []
    for data in rows:
        code = data['code']
        row = ReviewerGroup(organization=organization, **data)
        if code in existing:
            row.pk = existing[code].pk
            row.created_at = existing[code].created_at
            if code in by_code(BUILT_IN):
                row.kind = existing[code].kind
        if row.is_on:
            try:
                if len(active) >= MAX_GROUPS_ON:
                    raise GroupError(_('At most 8 groups can be on.'))
                check_name_available(group_from_row(row), [group_from_row(other) for other in active])
            except GroupError as error:
                row.is_on = False
                result['warnings'].append(_('Reviewer group %(code)s was imported as off: %(reason)s') % {
                    'code': code, 'reason': str(error),
                })
        available = [colour for colour in PALETTE if colour not in {other.colour for other in active}]
        if row.colour not in PALETTE or row.colour not in available:
            row.colour = next(iter(available or PALETTE))
        changed.append(row)
        if row.is_on:
            active.append(row)

    if rows and not active:
        # Preserve the built-ins as they were, including their names and colours.
        restored = {code for code in existing if code in by_code(BUILT_IN)}
        if not any(existing[code].is_on for code in restored):
            restored.update(code for code, row in existing.items() if row.is_on)
        changed = [existing[row.code] if row.code in restored else row for row in changed]
        result['warnings'].append(_('Kept the existing reviewer groups on: at least one group must stay on.'))
    for row in changed:
        row.save()
    result['imported'] = len(changed)
    forget_groups(organization)
    return result


def _free_cycle_group_colour(used):
    available = [colour for colour in PALETTE if colour not in used]
    return next(iter(available or PALETTE))


def _import_cycle_groups(cycle, rows, warnings):
    valid_rows = _read_group_rows(rows, warnings, flag='collected')
    if not isinstance(rows, list):
        return
    cycle.groups.exclude(code=SELF).delete()
    used = set()
    for data in valid_rows:
        if data['code'] == SELF:
            cycle.groups.filter(code=SELF).update(collected=data['collected'])
            continue
        if data['colour'] not in PALETTE:
            data['colour'] = _free_cycle_group_colour(used)
        used.add(data['colour'])
        CycleGroup.objects.create(cycle=cycle, **data)
    forget_groups(cycle)


def import_review_cycles(organization, cycles_data, questionnaire_map, conflict_resolution='skip'):
    """
    Import review cycles with tokens and responses.

    Args:
        organization: Organization instance
        cycles_data: List of cycle dicts from export
        questionnaire_map: Dict mapping questionnaire names to instances
        conflict_resolution: 'skip', 'overwrite', or 'duplicate'

    Returns:
        dict: Import result with counts and warnings
    """
    from reviews.models import ReviewCycle, ReviewerToken, Response
    from accounts.models import Reviewee
    from questionnaires.models import Questionnaire

    result = {
        'created': 0,
        'skipped': 0,
        'warnings': [],
        'errors': [],
        'imported_cycles': [],  # Track imported cycles for report attachment
    }

    def add_warning(msg, **context):
        result['warnings'].append(msg % context)

    for cycle_data in cycles_data:
        try:
            # Find referenced reviewee
            reviewee_name = cycle_data['reviewee']
            reviewee = Reviewee.objects.filter(
                organization=organization,
                name=reviewee_name
            ).first()

            if not reviewee:
                add_warning(_("Reviewee '%(name)s' not found - skipping cycle"), name=reviewee_name)
                result['skipped'] += 1
                continue

            # Find referenced questionnaire
            questionnaire_name = cycle_data['questionnaire']
            questionnaire = questionnaire_map.get(questionnaire_name)

            if not questionnaire:
                # Try to find in database
                questionnaire = Questionnaire.objects.filter(
                    organization=organization,
                    name=questionnaire_name
                ).first()

            if not questionnaire:
                add_warning(_("Questionnaire '%(name)s' not found - skipping cycle"), name=questionnaire_name)
                result['skipped'] += 1
                continue

            # The cycle and its tokens together: a token past the free reviewer cap fails the row.
            with transaction.atomic():
                # Create cycle (always create new - don't try to match existing)
                status = cycle_data.get('status', 'active')
                cycle = ReviewCycle.objects.create(
                    reviewee=reviewee,
                    questionnaire=questionnaire,
                    status=status,
                    # History: the finalize_reports cron must not email about it
                    report_finalized_at=timezone.now() if status == 'completed' else None,
                )

                if 'groups' in cycle_data:
                    _import_cycle_groups(cycle, cycle_data['groups'], result['warnings'])
                token_codes = {token.get('category') for token in cycle_data.get('tokens', [])}
                for row in built_in_rows():
                    if row['code'] in token_codes and not cycle.groups.filter(code=row['code']).exists():
                        used_colours = set(cycle.groups.values_list('colour', flat=True))
                        if row['colour'] in used_colours:
                            row['colour'] = _free_cycle_group_colour(used_colours)
                        used_positions = set(cycle.groups.values_list('position', flat=True))
                        if row['position'] in used_positions:
                            row['position'] = max(used_positions) + 1
                        CycleGroup.objects.create(cycle=cycle, collected=True, **row)
                forget_groups(cycle)

                # Import tokens
                for token_data in cycle_data.get('tokens', []):
                    invitation_sent_at = token_data.get('invitation_sent_at')
                    completed_at = token_data.get('completed_at')

                    # Parse timestamps if they're strings
                    if invitation_sent_at and isinstance(invitation_sent_at, str):
                        invitation_sent_at = timezone.datetime.fromisoformat(invitation_sent_at.replace('Z', '+00:00'))
                    if completed_at and isinstance(completed_at, str):
                        completed_at = timezone.datetime.fromisoformat(completed_at.replace('Z', '+00:00'))

                    ReviewerToken.objects.create(
                        cycle=cycle,
                        category=token_data['category'],
                        invitation_sent_at=invitation_sent_at,
                        completed_at=completed_at,
                    )

            # Note: Response import is intentionally skipped in this version
            # Responses reference question IDs which change on import
            # To properly import responses, implement UUID-based question matching
            if cycle_data.get('responses'):
                add_warning(
                    _('Skipped %(count)s responses for cycle - response import requires UUID-based question matching'),
                    count=len(cycle_data['responses']),
                )

            result['created'] += 1
            result['imported_cycles'].append(cycle)  # Track for report attachment

        except NoCycleCredits:
            # Not a per-row problem: abort the import so nothing is half-imported.
            raise
        except Exception as e:
            result['errors'].append(_('Failed to import review cycle: %(error)s') % {'error': str(e)})

    return result


def import_users(organization, users_data, conflict_resolution='skip', send_welcome_email=False):
    """
    Import users and create profiles.

    Args:
        organization: Organization instance
        users_data: List of user dicts from export
        conflict_resolution: 'skip', 'overwrite', or 'duplicate'
        send_welcome_email: Whether to send password reset emails

    Returns:
        dict: Import result with counts and warnings
    """
    from accounts.models import UserProfile
    from accounts.permissions import assign_organization_admin

    result = {
        'created': 0,
        'updated': 0,
        'skipped': 0,
        'warnings': [],
        'errors': [],
    }

    def add_warning(msg, **context):
        result['warnings'].append(msg % context)

    for user_data in users_data:
        try:
            username = user_data['username']
            email = user_data['email']

            # Check if user exists. Usernames are global, so a match can be a
            # user of another organization: never update that user.
            existing_user = User.objects.filter(username=username).first()
            in_organization = existing_user is not None and UserProfile.objects.filter(
                user=existing_user,
                organization=organization
            ).exists()

            if existing_user and not in_organization and conflict_resolution != 'duplicate':
                result['skipped'] += 1
                add_warning(_("Username '%(username)s' belongs to another organization - skipped"), username=username)
                continue

            # Email is used for login and password reset, so it must stay unique
            # to one user.
            email_owner = User.objects.filter(email__iexact=email).first()
            creates_user = not existing_user or conflict_resolution == 'duplicate'

            if email_owner and creates_user:
                result['skipped'] += 1
                add_warning(
                    _("Email '%(email)s' is already used by another user - skipped user %(username)s"),
                    email=email,
                    username=username,
                )
                continue

            if existing_user:
                if conflict_resolution == 'skip':
                    result['skipped'] += 1
                    continue

                elif conflict_resolution == 'overwrite':
                    # Update email if changed
                    if existing_user.email != email:
                        if email_owner and email_owner != existing_user:
                            result['skipped'] += 1
                            add_warning(
                                _("Email '%(email)s' is already used by another user - skipped user %(username)s"),
                                email=email,
                                username=username,
                            )
                            continue
                        existing_user.email = email
                        existing_user.save()
                    result['updated'] += 1

                    # Update profile if exists
                    try:
                        profile = existing_user.profile
                        profile.can_create_cycles_for_others = user_data.get('can_create_cycles_for_others', False)
                        profile.save()
                    except UserProfile.DoesNotExist:
                        pass

                    continue

                elif conflict_resolution == 'duplicate':
                    # Create with modified username
                    original_username = username
                    username = f"{original_username}_imported"
                    suffix = 2
                    while User.objects.filter(username=username).exists():
                        username = f"{original_username}_imported{suffix}"
                        suffix += 1
                    add_warning(
                        _('Created user with modified username: %(username)s (original: %(original)s)'),
                        username=username,
                        original=original_username,
                    )

            # Create new user with random password
            user = User.objects.create_user(
                username=username,
                email=email,
                password=get_random_string(16),
            )

            # Create profile
            profile = UserProfile.objects.create(
                user=user,
                organization=organization,
                can_create_cycles_for_others=user_data.get('can_create_cycles_for_others', False),
            )

            # Through the group, like every other path that creates an admin.
            # A direct grant of can_manage_organization alone left out the
            # other admin permissions and every one added to the group later.
            if user_data.get('is_org_admin', False):
                assign_organization_admin(user)

            result['created'] += 1
            add_warning(
                _("User '%(username)s' created with random password. "
                  "They will need to use password reset to access their account."),
                username=username,
            )

        except Exception as e:
            result['errors'].append(_('Failed to import user %(username)s: %(error)s') % {
                'username': user_data.get('username', _('unknown')), 'error': str(e),
            })

    return result


def import_reports(organization, reports_data, questionnaire_map, conflict_resolution='skip', imported_cycles=None):
    """
    Import generated reports.

    If cycles were imported in the same operation, attaches reports to those cycles.
    Otherwise, creates new cycles for each report to maintain data separation.

    Args:
        organization: Organization instance
        reports_data: List of report dicts from export
        questionnaire_map: Dict mapping questionnaire names to instances
        conflict_resolution: 'skip', 'overwrite', or 'duplicate'
        imported_cycles: List of cycles created in this import operation (optional)

    Returns:
        dict: Import result with counts and warnings
    """
    from reports.models import Report
    from reviews.models import ReviewCycle
    from accounts.models import Reviewee
    from questionnaires.models import Questionnaire

    result = {
        'created': 0,
        'skipped': 0,
        'warnings': [],
        'errors': [],
    }

    def add_warning(msg, **context):
        result['warnings'].append(msg % context)

    # Build map of imported cycles for quick lookup
    cycle_map = {}  # (reviewee_name, questionnaire_name) -> cycle
    if imported_cycles:
        for cycle in imported_cycles:
            key = (cycle.reviewee.name, cycle.questionnaire.name)
            cycle_map[key] = cycle

    for report_data in reports_data:
        try:
            # Find reviewee
            reviewee_name = report_data['reviewee']
            reviewee = Reviewee.objects.filter(
                organization=organization,
                name=reviewee_name
            ).first()

            if not reviewee:
                add_warning(_("Reviewee '%(name)s' not found for report - skipping"), name=reviewee_name)
                result['skipped'] += 1
                continue

            # Try to find a questionnaire for this cycle
            questionnaire = None
            questionnaire_name = report_data.get('questionnaire_name')

            if questionnaire_name:
                # Try from map first (if imported in same operation)
                questionnaire = questionnaire_map.get(questionnaire_name)

                # Try from database
                if not questionnaire:
                    questionnaire = Questionnaire.objects.filter(
                        organization=organization,
                        name=questionnaire_name
                    ).first()

            # If no questionnaire specified, use organization's default or first active
            if not questionnaire:
                questionnaire = Questionnaire.objects.filter(
                    organization=organization,
                    is_active=True
                ).order_by('-is_default', 'created_at').first()

            if not questionnaire:
                add_warning(_('No questionnaire found for report (reviewee: %(name)s) - skipping'), name=reviewee_name)
                result['skipped'] += 1
                continue

            # Try to find a matching imported cycle first
            cycle = None
            if questionnaire_name:
                cycle_key = (reviewee_name, questionnaire_name)
                cycle = cycle_map.get(cycle_key)

            # If no matching imported cycle, create a new one
            if not cycle:
                # Parse generated_at timestamp
                generated_at = report_data.get('generated_at')
                if generated_at and isinstance(generated_at, str):
                    generated_at = timezone.datetime.fromisoformat(generated_at.replace('Z', '+00:00'))

                cycle = ReviewCycle.objects.create(
                    reviewee=reviewee,
                    questionnaire=questionnaire,
                    status='completed',  # Reports are for completed cycles
                    report_finalized_at=timezone.now(),  # history: the finalize_reports cron must not email about it
                )

            # Check if report already exists for this cycle
            if hasattr(cycle, 'report'):
                if conflict_resolution == 'skip':
                    result['skipped'] += 1
                    continue
                elif conflict_resolution == 'overwrite':
                    cycle.report.delete()

            # Parse generated_at timestamp
            generated_at = report_data.get('generated_at')
            if generated_at and isinstance(generated_at, str):
                generated_at = timezone.datetime.fromisoformat(generated_at.replace('Z', '+00:00'))

            # Create report attached to the cycle
            Report.objects.create(
                cycle=cycle,
                report_data=report_data.get('report_data', {}),
                available=True,
                generated_at=generated_at or timezone.now(),
            )
            result['created'] += 1

        except NoCycleCredits:
            # Not a per-row problem: abort the import so nothing is half-imported.
            raise
        except Exception as e:
            result['errors'].append(_('Failed to import report: %(error)s') % {'error': str(e)})

    return result


def import_organization_data(
    organization,
    data,
    mode='merge',
    conflict_resolution='skip',
    import_options=None,
    importing_user=None
):
    """
    Main function to import organization data from exported JSON.

    Args:
        organization: Target Organization instance
        data: Parsed JSON data from export file
        mode: 'merge' (validate mode handled separately)
        conflict_resolution: 'skip', 'overwrite', or 'duplicate'
        import_options: Dict specifying what to import
        importing_user: User performing the import (for audit logging)

    Returns:
        dict: {
            'success': bool,
            'summary': str,
            'details': dict,
            'errors': list,
            'warnings': list,
        }
    """

    result = {
        'success': False,
        'summary': '',
        'details': {},
        'errors': [],
        'warnings': [],
    }

    # Default import options
    import_options = import_options or {
        'users': False,  # Don't import users by default
        'reviewees': True,
        'questionnaires': True,
        'cycles': True,
        'reports': False,  # Don't import reports by default
    }

    try:
        # Use database transaction for atomicity
        with transaction.atomic():

            # Step 1: Validate data
            validation = validate_import_data(data)
            if not validation['valid']:
                result['errors'] = validation['errors']
                result['warnings'] = validation.get('warnings', [])
                return result

            # Add any validation warnings
            result['warnings'].extend(validation.get('warnings', []))

            # Step 2: Import in dependency order

            # Track imported entities for relationship building
            questionnaire_map = {}

            if 'reviewer_groups' in data and (import_options.get('cycles') or import_options.get('questionnaires')):
                group_result = import_reviewer_groups(organization, data['reviewer_groups'])
                result['details']['reviewer_groups'] = group_result
                result['warnings'].extend(group_result['warnings'])

            # 2.1 Import Reviewees
            if import_options.get('reviewees'):
                reviewee_result = import_reviewees(
                    organization,
                    data.get('reviewees', []),
                    conflict_resolution
                )
                result['details']['reviewees'] = reviewee_result
                result['warnings'].extend(reviewee_result.get('warnings', []))
                result['errors'].extend(reviewee_result.get('errors', []))

            # 2.2 Import Questionnaires
            if import_options.get('questionnaires'):
                questionnaire_result = import_questionnaires(
                    organization,
                    data.get('questionnaires', []),
                    conflict_resolution
                )
                result['details']['questionnaires'] = questionnaire_result
                result['warnings'].extend(questionnaire_result.get('warnings', []))
                result['errors'].extend(questionnaire_result.get('errors', []))
                questionnaire_map = questionnaire_result.get('questionnaire_map', {})

            # 2.3 Import Users (optional)
            if import_options.get('users'):
                user_result = import_users(
                    organization,
                    data.get('users', []),
                    conflict_resolution
                )
                result['details']['users'] = user_result
                result['warnings'].extend(user_result.get('warnings', []))
                result['errors'].extend(user_result.get('errors', []))

            # 2.4 Import Review Cycles (if dependencies met)
            imported_cycles = []
            if import_options.get('cycles'):
                if import_options.get('reviewees') and import_options.get('questionnaires'):
                    cycle_result = import_review_cycles(
                        organization,
                        data.get('review_cycles', []),
                        questionnaire_map,
                        conflict_resolution
                    )
                    result['details']['cycles'] = cycle_result
                    result['warnings'].extend(cycle_result.get('warnings', []))
                    result['errors'].extend(cycle_result.get('errors', []))
                    imported_cycles = cycle_result.get('imported_cycles', [])
                else:
                    result['warnings'].append(
                        _('Skipped cycle import: requires both reviewees and questionnaires to be imported')
                    )

            # 2.5 Import Reports (if enabled)
            if import_options.get('reports'):
                # If cycles were imported, attach reports to those cycles
                # Otherwise, create new cycles for reports to keep data separate
                report_result = import_reports(
                    organization,
                    data.get('reports', []),
                    questionnaire_map,
                    conflict_resolution,
                    imported_cycles=imported_cycles if imported_cycles else None
                )
                result['details']['reports'] = report_result
                result['warnings'].extend(report_result.get('warnings', []))
                result['errors'].extend(report_result.get('errors', []))

            # Step 3: Generate summary
            type_labels = {
                'reviewees': _('Reviewees'),
                'questionnaires': _('Questionnaires'),
                'users': _('Users'),
                'cycles': _('Cycles'),
                'reports': _('Reports'),
            }
            summary_parts = []
            for data_type, type_result in result['details'].items():
                created = type_result.get('created', 0)
                updated = type_result.get('updated', 0)
                skipped = type_result.get('skipped', 0)

                parts = []
                if created > 0:
                    parts.append(_('%(count)s created') % {'count': created})
                if updated > 0:
                    parts.append(_('%(count)s updated') % {'count': updated})
                if skipped > 0:
                    parts.append(_('%(count)s skipped') % {'count': skipped})

                if parts:
                    summary_parts.append(f"{type_labels[data_type]}: {', '.join(parts)}")

            result['summary'] = "; ".join(summary_parts) if summary_parts else _('No data imported')
            result['success'] = True

            # If there were critical errors, raise exception to rollback
            if result['errors']:
                raise Exception(_('Import failed with errors: %(errors)s') % {'errors': '; '.join(result['errors'][:3])})

    except Exception as e:
        result['success'] = False
        if str(e) not in [err for err in result['errors']]:
            result['errors'].append(str(e))
        # Transaction will automatically rollback

    return result
