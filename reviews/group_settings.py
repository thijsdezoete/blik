"""The rules for an organization's reviewer group settings."""

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from accounts.models import ReviewSetup, SetupReviewer
from core.models import Organization
from reviews.groups import (
    BUILT_IN, DIRECT_REPORT, MANAGER, OTHER, PEER, Group, built_in_rows, by_code, forget_groups, group_from_row,
    groups_for, new_code,
)
from reviews.models import CycleGroup, ReviewerGroup
from reviews.palette import PALETTE

MAX_GROUPS_ON, MAX_NAME = 8, 40


class GroupError(ValueError):
    """A translated message that the settings page can show as it is."""


def _clean_names(names):
    cleaned = {}
    for language, name in names.items():
        if language not in dict(settings.LANGUAGES):
            raise GroupError(gettext_lazy('Choose a valid language.'))
        name = name.strip()
        if len(name) > MAX_NAME:
            raise GroupError(_('A group name must have 1 to 40 characters.'))
        if name:
            cleaned[language] = name
    return cleaned


def _lock_and_ensure_groups(organization):
    locked = Organization.objects.select_for_update().get(pk=organization.pk)
    if not ReviewerGroup.objects.filter(organization=organization).exists():
        ReviewerGroup.objects.bulk_create([
            ReviewerGroup(organization=organization, **row) for row in built_in_rows()
        ])
    return locked


@transaction.atomic
def add_group(organization, name, kind, colour, names=None) -> ReviewerGroup:
    locked = _lock_and_ensure_groups(organization)
    groups = [group for group in groups_for(locked) if not group.is_self]
    name = name.strip()
    names = _clean_names(names) if names is not None else {}
    if not name or len(name) > MAX_NAME:
        raise GroupError(_('A group name must have 1 to 40 characters.'))
    candidate = Group('', kind, name=name, names=names)
    for language in dict(settings.LANGUAGES):
        with translation.override(language):
            label = str(candidate.label).casefold()
            labels = [group.label for group in groups]
            labels.extend((BUILT_IN[0].label, BUILT_IN[0].text('short'), BUILT_IN[0].text('review')))
            name_taken = any(str(other_label).casefold() == label for other_label in labels)
        if name_taken:
            raise GroupError(_('A group with this name exists already.'))
    if kind not in (MANAGER, PEER, DIRECT_REPORT, OTHER):
        raise GroupError(_('Choose a valid group kind.'))
    if len(groups) >= MAX_GROUPS_ON:
        raise GroupError(_('At most 8 groups can be on.'))
    if colour not in PALETTE:
        raise GroupError(_('Choose a valid colour.'))
    if any(group.colour == colour for group in groups):
        raise GroupError(_('A group with this colour is on already.'))

    rows = ReviewerGroup.objects.filter(organization=organization)
    taken = set(rows.values_list('code', flat=True))
    taken.update(CycleGroup.objects.filter(cycle__reviewee__organization=organization).values_list('code', flat=True))
    for left_out in ReviewSetup.objects.filter(reviewee__organization=organization).values_list('left_out', flat=True):
        taken.update(left_out)
    position = (rows.aggregate(last=Max('position'))['last'] or 0) + 1
    row = ReviewerGroup.objects.create(
        organization=organization, code=new_code(taken), name=name, names=names, kind=kind,
        colour=colour, position=position, is_on=True,
    )
    forget_groups(organization)
    return row


@transaction.atomic
def change_group(organization, code, *, name=None, kind=None, colour=None, is_on=None, names=None) -> ReviewerGroup:
    locked = _lock_and_ensure_groups(organization)
    row = ReviewerGroup.objects.get(organization=organization, code=code)
    built_in = code in by_code(BUILT_IN)
    groups = [group for group in groups_for(locked) if not group.is_self and group.code != code]
    enabling = not row.is_on and is_on is True

    if names is not None:
        row.names = _clean_names(names)
    if name is not None:
        row.name = name.strip()
        if (not row.name and not built_in) or len(row.name) > MAX_NAME:
            raise GroupError(_('A group name must have 1 to 40 characters.'))
    if kind is not None:
        if built_in:
            raise GroupError(_('The kind of a built-in group cannot change.'))
        if kind not in (MANAGER, PEER, DIRECT_REPORT, OTHER):
            raise GroupError(_('Choose a valid group kind.'))
        row.kind = kind
    if colour is not None:
        if colour not in PALETTE:
            raise GroupError(_('Choose a valid colour.'))
        row.colour = colour
    if is_on is not None:
        if row.is_on and not is_on and not groups:
            raise GroupError(_('At least one group must stay on.'))
        row.is_on = is_on

    if row.is_on:
        if len(groups) >= MAX_GROUPS_ON:
            raise GroupError(_('At most 8 groups can be on.'))
        for language in dict(settings.LANGUAGES):
            with translation.override(language):
                label = str(group_from_row(row).label).casefold()
                labels = [group.label for group in groups]
                labels.extend((BUILT_IN[0].label, BUILT_IN[0].text('short'), BUILT_IN[0].text('review')))
                name_taken = any(str(other_label).casefold() == label for other_label in labels)
            if name_taken:
                raise GroupError(_('A group with this name exists already.'))
    available = [key for key in PALETTE if key not in {group.colour for group in groups}]
    if enabling and row.colour not in available:
        row.colour = available[0]
    elif colour is not None and row.colour not in available:
        raise GroupError(_('A group with this colour is on already.'))

    row.save()
    forget_groups(organization)
    return row


@transaction.atomic
def delete_group(organization, code) -> None:
    _lock_and_ensure_groups(organization)
    row = ReviewerGroup.objects.get(organization=organization, code=code)
    if code in by_code(BUILT_IN):
        raise GroupError(_('A built-in group cannot be deleted.'))
    if row.is_on and not ReviewerGroup.objects.filter(organization=organization, is_on=True).exclude(pk=row.pk).exists():
        raise GroupError(_('At least one group must stay on.'))
    SetupReviewer.objects.filter(setup__reviewee__organization=organization, category=code).delete()
    row.delete()
    forget_groups(organization)


@transaction.atomic
def reorder_groups(organization, codes) -> None:
    _lock_and_ensure_groups(organization)
    rows = {row.code: row for row in ReviewerGroup.objects.filter(organization=organization)}
    codes = list(codes)
    if len(codes) != len(rows) or set(codes) != set(rows):
        raise GroupError(_('The order must contain each group once.'))
    for position, code in enumerate(codes, start=1):
        rows[code].position = position
    ReviewerGroup.objects.bulk_update(rows.values(), ['position'])
    forget_groups(organization)


def free_colours(organization, but=None) -> list[str]:
    rows = list(ReviewerGroup.objects.filter(organization=organization))
    if not rows:
        rows = [ReviewerGroup(**row) for row in built_in_rows()]
    used = {row.colour for row in rows if row.is_on and row.code != but}
    return [key for key in PALETTE if key not in used]
