from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from accounts.permissions import login_required, is_organization_admin
from django.db import transaction
from reviews.models import Campaign, ReviewCycle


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

    return render(
        request,
        'admin_dashboard/campaign_detail.html',
        {
            'campaign': campaign,
            'cycles': cycles,
            'available_cycles': available_cycles,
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
