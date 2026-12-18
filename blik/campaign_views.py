from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from accounts.permissions import login_required, is_organization_admin
from django.db import transaction
from django.db.models.functions import Lower
from django.core.validators import validate_email
from questionnaires.models import Questionnaire
from subscriptions.utils import cycle_credits, employee_headroom

from reviews.models import Campaign, ReviewCycle
from reviews.campaign_launch import campaign_readiness, launch_campaign
from accounts.models import Reviewee, OrgUnit, OrgUnitMembership
from django.core.exceptions import ValidationError
from reviews.campaign_participants import (
    preview_participants,
    clear_participant_selection,

    normalize_participant,
    participants_from_existing,
    participants_from_csv,
    load_participant_selection,
    save_participant_selection,
    merge_participant_selection,
)


class CampaignForm(forms.ModelForm):
    class Meta:
        model = Campaign
        fields = [
            'name',
            'description',
            'start_date',
            'end_date',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
            }),
            'start_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
            }, format='%Y-%m-%d'),
            'end_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
            }, format='%Y-%m-%d'),
        }

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get('start_date')
        end = cleaned.get('end_date')

        if start and end and end < start:
            raise forms.ValidationError(
                _('End date cannot be before start date.')
            )

        return cleaned


def campaign_admin(request):
    if not request.organization:
        raise PermissionDenied

    if not is_organization_admin(request.user):
        raise PermissionDenied

    return request.organization


@login_required
def campaign_list(request):
    org = campaign_admin(request)

    campaigns = Campaign.objects.filter(
        organization=org
    ).order_by('is_archived', '-created_at')

    return render(
        request,
        'admin_dashboard/campaign_list.html',
        {'campaigns': campaigns},
    )


@login_required
def campaign_create(request):
    org = campaign_admin(request)

    form = CampaignForm(
        request.POST if request.method == 'POST' else None
    )

    if request.method == 'POST' and form.is_valid():
        campaign = form.save(commit=False)
        campaign.organization = org
        campaign.save()

        messages.success(request, _('Campaign created.'))
        return redirect('campaign_list')

    return render(
        request,
        'admin_dashboard/campaign_form.html',
        {
            'form': form,
            'heading': _('Create Campaign'),
        },
    )


@login_required
def campaign_edit(request, campaign_id):
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
    )

    form = CampaignForm(
        request.POST if request.method == 'POST' else None,
        instance=campaign,
    )

    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('Campaign updated.'))
        return redirect('campaign_list')

    return render(
        request,
        'admin_dashboard/campaign_form.html',
        {
            'form': form,
            'heading': _('Edit Campaign'),
            'campaign': campaign,
        },
    )


@login_required
@require_POST
def campaign_archive(request, campaign_id):
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
    )

    campaign.is_archived = not campaign.is_archived
    campaign.save(update_fields=['is_archived', 'updated_at'])

    messages.success(
        request,
        _('Campaign status updated.'),
    )

    return redirect('campaign_list')


@login_required
def campaign_detail(request, campaign_id):
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
    )

    from blik import dashboard as dashboard_state

    cycles = list(
        dashboard_state.with_progress(
            campaign.review_cycles
            .select_related('reviewee', 'questionnaire')
            .prefetch_related(
                'questionnaire__sections__questions',
                'groups',
            )
        ).order_by('reviewee__name', 'id')
    )

    available_cycles = (
        ReviewCycle.objects
        .filter(
            reviewee__organization=org,
            campaign__isnull=True,
        )
        .select_related('reviewee')
        .order_by('reviewee__name', 'id')
    )

    # Check whether each reviewee has a cycle in any campaign.
    from django.db.models import Exists, OuterRef

    campaign_history = ReviewCycle.objects.filter(
        reviewee_id=OuterRef('reviewee_id'),
        campaign__isnull=False,
    )

    available_cycles = available_cycles.annotate(
        participant_has_campaign=Exists(campaign_history)
    )

    employees = list(
        Reviewee.objects.filter(
            organization=org,
            is_active=True,
        ).order_by('name', 'pk')
    )

    units = list(
        OrgUnit.objects.filter(
            organization=org,
        ).order_by('name', 'pk')
    )

    memberships = OrgUnitMembership.objects.filter(
        unit__organization=org,
    ).values_list('reviewee_id', 'unit_id')

    employee_units = {}

    for reviewee_id, unit_id in memberships:
        employee_units.setdefault(reviewee_id, []).append(unit_id)

    for employee in employees:
        employee.campaign_unit_ids = ','.join(
            str(pk) for pk in employee_units.get(employee.pk, [])
        )

    pending_participants = load_participant_selection(
        request, campaign
    )

    selected_emails = {
        person['email'].lower()
        for person in pending_participants
    }

    for employee in employees:
        employee.campaign_selected = employee.email.lower() in selected_emails

    from questionnaires.models import Questionnaire

    available_questionnaires = (
        Questionnaire.objects.filter(
            review_cycles__in=available_cycles,
            organization=org,
        )
        .distinct()
        .order_by('name')
    )

    return render(
        request,
        'admin_dashboard/campaign_detail.html',
        {
            'campaign': campaign,
            'employees': employees,
            'units': units,
            'pending_participants': pending_participants,
            'cycles': cycles,
            'available_cycles': available_cycles,
            'available_questionnaires': available_questionnaires,
            'total_cycles': len(cycles),
            'active_cycles': sum(
                cycle.status == 'active'
                for cycle in cycles
            ),
            'completed_cycles': sum(
                cycle.status == 'completed'
                for cycle in cycles
            ),
        },
    )


@login_required
@require_POST
def campaign_assign_cycle(request, campaign_id):
    """Atomically assign one or more existing cycles to a campaign."""
    org = campaign_admin(request)

    # Support the new checkbox form and older single-cycle requests.
    submitted = request.POST.getlist('cycle_ids')
    if not submitted:
        single = request.POST.get('cycle_id')
        if single:
            submitted = [single]

    try:
        cycle_ids = list(dict.fromkeys(
            int(value) for value in submitted
        ))
    except (TypeError, ValueError):
        raise PermissionDenied(_('Invalid review cycle selection.'))

    if not cycle_ids or any(pk <= 0 for pk in cycle_ids):
        raise PermissionDenied(_('Select at least one review cycle.'))

    with transaction.atomic():
        campaign = get_object_or_404(
            Campaign.objects.select_for_update(),
            pk=campaign_id,
            organization=org,
        )

        if campaign.is_archived:
            raise PermissionDenied(
                _('Archived campaigns cannot accept review cycles.')
            )

        cycles = list(
            ReviewCycle.objects.select_for_update().filter(
                pk__in=cycle_ids,
                reviewee__organization=org,
                campaign__isnull=True,
            ).select_related('reviewee')
        )

        if len(cycles) != len(cycle_ids):
            if len(cycle_ids) == 1:
                raise Http404
            raise PermissionDenied(
                _('One or more selected cycles are unavailable.')
            )

        for cycle in cycles:
            cycle.campaign = campaign
            cycle.save(update_fields=['campaign', 'updated_at'])

    messages.success(
        request,
        _('Review cycles added to campaign.'),
    )

    return redirect('campaign_detail', campaign_id=campaign.id)



@login_required
@require_POST
def campaign_remove_cycle(request, campaign_id, cycle_id):
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
    )

    with transaction.atomic():
        cycle = get_object_or_404(
            ReviewCycle.objects.select_for_update(),
            pk=cycle_id,
            campaign=campaign,
            reviewee__organization=org,
        )

        cycle.campaign = None
        cycle.save(update_fields=['campaign', 'updated_at'])

    messages.success(
        request,
        _('Review cycle removed from campaign.'),
    )

    return redirect('campaign_detail', campaign_id=campaign.id)


@login_required
@require_POST
def campaign_add_participants(request, campaign_id):
    """Add participants to the campaign's pending selection."""
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
        is_archived=False,
    )

    method = request.POST.get('entry_method')

    error_occurred = False

    try:
        if method == 'existing':
            additions = participants_from_existing(
                org,
                request.POST.getlist('reviewee_ids'),
            )

        elif method == 'manual':
            first = request.POST.get('first_name', '').strip()
            last = request.POST.get('last_name', '').strip()

            additions = [
                normalize_participant(
                    ' '.join(part for part in (first, last) if part),
                    request.POST.get('email', ''),
                )
            ]

        elif method == 'csv':
            upload = request.FILES.get('file')

            if not upload:
                raise ValidationError(_('Choose a CSV file.'))

            if upload.size > 1024 * 1024:
                raise ValidationError(_('The file is too large.'))

            additions = participants_from_csv(upload.read())

        else:
            raise ValidationError(_('Choose how to add participants.'))

        selected = load_participant_selection(request, campaign)

        if method == 'existing':
            from accounts.models import Reviewee

            employee_emails = {
                email.lower()
                for email in Reviewee.objects.filter(
                    organization=org,
                    is_active=True,
                ).values_list('email', flat=True)
            }

            selected = [
                person for person in selected
                if person['email'].lower() not in employee_emails
            ]

        elif not additions:
            raise ValidationError(_('Select at least one participant.'))

        combined = merge_participant_selection(selected, additions)

        # Keep one selection per email.
        unique = {}
        for person in combined:
            unique[person['email'].lower()] = person

        save_participant_selection(
            request,
            campaign,
            list(unique.values()),
        )

        messages.success(
            request,
            _('Participants added to the selection.'),
        )

    except (ValidationError, UnicodeDecodeError, ValueError) as error:
        error_occurred = True
        if isinstance(error, ValidationError):
            message = '; '.join(error.messages)
        else:
            message = _('The CSV file could not be read.')

        messages.error(request, message)

    if request.session.get('campaign_participant_selection'):
        selected = load_participant_selection(request, campaign)
        if selected and not error_occurred:
            return redirect('campaign_review_participants', campaign_id=campaign.pk)

    return redirect('campaign_detail', campaign_id=campaign.pk)


@login_required
def campaign_review_participants(request, campaign_id):
    """Preview and atomically create campaign review cycles."""
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
        is_archived=False,
    )

    selected = load_participant_selection(request, campaign)

    if not selected:
        messages.error(request, _('Select participants first.'))
        return redirect('campaign_detail', campaign_id=campaign.pk)

    questionnaires = Questionnaire.objects.filter(
        organization=org,
        is_active=True,
    ).order_by('-is_default', 'name')

    questionnaire_id = (
        request.POST.get('questionnaire')
        if request.method == 'POST'
        else request.GET.get('questionnaire')
    )

    questionnaire = None

    if questionnaire_id:
        questionnaire = get_object_or_404(
            questionnaires,
            pk=questionnaire_id,
        )
    else:
        questionnaire = questionnaires.first()

    if questionnaire is None:
        messages.error(request, _('No active questionnaire available.'))
        return redirect('campaign_detail', campaign_id=campaign.pk)

    # Revalidate names, emails and current database state.
    participants = [
        normalize_participant(
            row.get('name'),
            row.get('email'),
            row.get('department', ''),
        )
        for row in selected
    ]

    preview = preview_participants(
        org,
        questionnaire,
        participants,
    )

    ready = [row for row in preview if row['status'] == 'ready']
    blocked = [row for row in preview if row['status'] != 'ready']

    credits = cycle_credits(org)
    headroom = employee_headroom(org)

    new_people = sum(row['is_new_employee'] for row in ready)

    enough_credits = credits is None or credits >= len(ready)
    enough_employees = headroom is None or headroom >= new_people

    can_confirm = bool(ready) and enough_credits and enough_employees

    if request.method == 'POST':
        if not can_confirm:
            messages.error(
                request,
                _('The selected participants cannot be created.'),
            )
        else:
            # Lock the organisation to serialize concurrent campaign
            # creation requests and recheck the participant state.
            from core.models import Organization

            with transaction.atomic():
                Organization.objects.select_for_update().get(pk=org.pk)

                locked_campaign = get_object_or_404(
                    Campaign.objects.select_for_update(),
                    pk=campaign.pk,
                    organization=org,
                    is_archived=False,
                )

                fresh = preview_participants(
                    org,
                    questionnaire,
                    participants,
                )

                fresh_ready = [
                    row for row in fresh if row['status'] == 'ready'
                ]

                if len(fresh_ready) != len(ready):
                    raise ValidationError(
                        _('Participant availability changed. Review again.')
                    )

                current_credits = cycle_credits(org)
                current_headroom = employee_headroom(org)

                needed_people = sum(
                    row['is_new_employee'] for row in fresh_ready
                )

                if (
                    current_credits is not None
                    and current_credits < len(fresh_ready)
                ):
                    raise ValidationError(_('Insufficient review credits.'))

                if (
                    current_headroom is not None
                    and current_headroom < needed_people
                ):
                    raise ValidationError(_('Employee limit exceeded.'))

                created = []

                for row in fresh_ready:
                    reviewee = Reviewee.objects.filter(
                        organization=org,
                        email__iexact=row['email'],
                    ).first()

                    if reviewee is None:
                        reviewee = Reviewee.objects.create(
                            organization=org,
                            name=row['name'],
                            email=row['email'],
                            department=row['department'],
                        )

                    cycle = ReviewCycle(
                        reviewee=reviewee,
                        questionnaire=questionnaire,
                        campaign=locked_campaign,
                        created_by=request.user,
                        status='active',
                        send_links_email=False,
                        send_report_email=False,
                    )

                    cycle.collect({})
                    cycle.save()
                    created.append(cycle)

            clear_participant_selection(request)

            messages.success(
                request,
                _('%(count)s review cycles created. No emails sent.')
                % {'count': len(created)},
            )

            return redirect(
                'campaign_detail',
                campaign_id=campaign.pk,
            )

    return render(
        request,
        'admin_dashboard/campaign_participants_review.html',
        {
            'campaign': campaign,
            'questionnaires': questionnaires,
            'questionnaire': questionnaire,
            'preview': preview,
            'ready_count': len(ready),
            'blocked_count': len(blocked),
            'credits': credits,
            'headroom': headroom,
            'enough_credits': enough_credits,
            'enough_employees': enough_employees,
            'can_confirm': can_confirm,
        },
    )


@login_required
def campaign_launch_view(request, campaign_id):
    """Preview and confirm campaign invitation queueing."""
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
        is_archived=False,
    )

    if request.method == 'POST':
        result = launch_campaign(campaign)

        messages.success(
            request,
            _(
                '%(reviewers)s reviewer invitations and '
                '%(self)s self-assessments queued across '
                '%(cycles)s review cycles.'
            ) % {
                'reviewers': result['reviewer_invitations'],
                'self': result['self_assessments'],
                'cycles': result['cycles'],
            },
        )

        return redirect(
            'campaign_detail',
            campaign_id=campaign.pk,
        )

    summaries = campaign_readiness(campaign)

    ready = [
        item for item in summaries
        if item['status'] == 'ready'
    ]

    incomplete = [
        item for item in summaries
        if item['status'] == 'incomplete'
    ]

    return render(
        request,
        'admin_dashboard/campaign_launch.html',
        {
            'campaign': campaign,
            'summaries': summaries,
            'ready_count': len(ready),
            'incomplete_count': len(incomplete),
            'pending_reviewers': sum(
                item['pending_reviewers']
                for item in ready
            ),
            'pending_self': sum(
                item['self_pending']
                for item in ready
            ),
            'can_launch': bool(ready),
        },
    )


@login_required
@require_POST
def campaign_remove_participant(request, campaign_id):
    """Edit the pending selection without changing review cycles."""
    org = campaign_admin(request)

    campaign = get_object_or_404(
        Campaign,
        pk=campaign_id,
        organization=org,
        is_archived=False,
    )

    selected = load_participant_selection(request, campaign)
    action = request.POST.get('action')

    if action == 'clear':
        remaining = []
    elif action == 'remove':
        try:
            index = int(request.POST.get('index', ''))
        except (TypeError, ValueError):
            raise Http404

        if not 0 <= index < len(selected):
            raise Http404

        remaining = [
            person for position, person in enumerate(selected)
            if position != index
        ]
    else:
        raise Http404

    save_participant_selection(request, campaign, remaining)

    if request.POST.get('return_to') == 'review' and remaining:
        from urllib.parse import urlencode

        url = reverse(
            'campaign_review_participants',
            kwargs={'campaign_id': campaign.pk},
        )

        questionnaire = request.POST.get('questionnaire', '')
        if questionnaire.isdecimal():
            url += '?' + urlencode({'questionnaire': questionnaire})

        return redirect(url)

    url = reverse(
        'campaign_detail',
        kwargs={'campaign_id': campaign.pk},
    )
    return redirect(url + '?participants=1')
