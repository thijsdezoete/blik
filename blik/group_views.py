import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from accounts.permissions import can_manage_organization_required
from reviews.group_settings import GroupError, add_group, change_group, delete_group, reorder_groups
from reviews.models import ReviewerGroup


def _posted_names(request):
    names = {code: request.POST[f'name_{code}'] for code, label in settings.LANGUAGES
             if f'name_{code}' in request.POST}
    return names or None


@login_required
@can_manage_organization_required
@require_POST
def reviewer_group_add(request):
    if not request.organization:
        raise Http404
    try:
        add_group(request.organization, request.POST.get('name', ''),
                  request.POST.get('kind', ''), request.POST.get('colour', ''), names=_posted_names(request))
    except GroupError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _('Group added.'))
    return redirect('settings')


@login_required
@can_manage_organization_required
@require_POST
def reviewer_group_change(request, code):
    if not request.organization:
        raise Http404
    fields = {key: request.POST[key] for key in ('name', 'kind', 'colour') if key in request.POST}
    if 'is_on' in request.POST:
        fields['is_on'] = request.POST['is_on'] == '1'
    try:
        change_group(request.organization, code, names=_posted_names(request), **fields)
    except ReviewerGroup.DoesNotExist as error:
        raise Http404 from error
    except GroupError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _('Group updated.'))
    return redirect('settings')


@login_required
@can_manage_organization_required
@require_POST
def reviewer_group_delete(request, code):
    if not request.organization:
        raise Http404
    try:
        delete_group(request.organization, code)
    except ReviewerGroup.DoesNotExist as error:
        raise Http404 from error
    except GroupError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _('Group deleted.'))
    return redirect('settings')


@login_required
@can_manage_organization_required
@require_POST
def reviewer_groups_reorder(request):
    if not request.organization:
        raise Http404
    try:
        codes = json.loads(request.POST.get('codes', ''))
        if not isinstance(codes, list) or not all(isinstance(code, str) for code in codes):
            raise ValueError
    except ValueError:
        return JsonResponse({'error': _('The order must contain each group once.')}, status=400)
    try:
        reorder_groups(request.organization, codes)
    except GroupError as error:
        return JsonResponse({'error': str(error)}, status=400)
    return JsonResponse({'ok': True})
