"""The rules for an organization's reviewer group settings."""

from django.db import transaction
from django.db.models import Max
from django.utils.translation import gettext as _

from accounts.models import SetupReviewer
from core.models import Organization
from reviews.groups import (
    BUILT_IN, DIRECT_REPORT, MANAGER, OTHER, PEER, by_code, forget_groups, group_from_row, groups_for, new_code,
)
from reviews.models import CycleGroup, ReviewerGroup
from reviews.palette import PALETTE

MAX_GROUPS_ON, MAX_NAME = 8, 40


class GroupError(ValueError):
    """A translated message that the settings page can show as it is."""


@transaction.atomic
def add_group(organization, name, kind, colour) -> ReviewerGroup:
    locked = Organization.objects.select_for_update().get(pk=organization.pk)
    groups = [group for group in groups_for(locked) if not group.is_self]
    name = name.strip()
    if not name or len(name) > MAX_NAME:
        raise GroupError(_('A group name must have 1 to 40 characters.'))
    if any(str(group.label).casefold() == name.casefold() for group in groups):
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
    position = (rows.aggregate(last=Max('position'))['last'] or 0) + 1
    row = ReviewerGroup.objects.create(
        organization=organization, code=new_code(taken), name=name, kind=kind,
        colour=colour, position=position, is_on=True,
    )
    forget_groups(organization)
    return row


@transaction.atomic
def change_group(organization, code, *, name=None, kind=None, colour=None, is_on=None) -> ReviewerGroup:
    locked = Organization.objects.select_for_update().get(pk=organization.pk)
    row = ReviewerGroup.objects.get(organization=organization, code=code)
    built_in = code in by_code(BUILT_IN)
    groups = [group for group in groups_for(locked) if not group.is_self and group.code != code]
    enabling = not row.is_on and is_on is True

    if name is not None:
        row.name = name.strip()
        if not row.name and not built_in:
            raise GroupError(_('A group name must have 1 to 40 characters.'))
        if len(row.name) > MAX_NAME:
            raise GroupError(_('A group name can have at most 40 characters.'))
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
        label = str(group_from_row(row).label).casefold()
        if any(str(group.label).casefold() == label for group in groups):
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
    Organization.objects.select_for_update().get(pk=organization.pk)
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
    Organization.objects.select_for_update().get(pk=organization.pk)
    rows = {row.code: row for row in ReviewerGroup.objects.filter(organization=organization)}
    codes = list(codes)
    if len(codes) != len(rows) or set(codes) != set(rows):
        raise GroupError(_('The order must contain each group once.'))
    for position, code in enumerate(codes, start=1):
        rows[code].position = position
    ReviewerGroup.objects.bulk_update(rows.values(), ['position'])
    forget_groups(organization)


@transaction.atomic
def free_colours(organization, but=None) -> list[str]:
    Organization.objects.select_for_update().get(pk=organization.pk)
    used = set(ReviewerGroup.objects.filter(organization=organization, is_on=True).exclude(code=but)
               .values_list('colour', flat=True))
    colours = [key for key in PALETTE if key not in used]
    forget_groups(organization)
    return colours
