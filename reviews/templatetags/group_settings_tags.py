from django import template
from django.utils.translation import gettext_lazy as _

from reviews.group_settings import free_colours
from reviews.groups import (
    BUILT_IN, CHART_KINDS, DIRECT_REPORT, MANAGER, OTHER, PEER, by_code, chart_group,
    group_from_row, groups_for, organization_group_rows,
)
from reviews.palette import PALETTE

register = template.Library()

KINDS = (
    (MANAGER, _('Manager'), _('The answers of this group are shown also when one person answers. '
                             'The org chart fills it with the managers.')),
    (PEER, _('Peers'), _('Hidden below the anonymity threshold. The org chart fills it with the peers.')),
    (DIRECT_REPORT, _('Direct reports'), _('Hidden below the anonymity threshold. '
                                          'The org chart fills it with the direct reports.')),
    (OTHER, _('Other'), _('Hidden below the anonymity threshold. You add the reviewers by hand.')),
)
COLOUR_LABELS = {
    'green': _('Green'), 'amber': _('Amber'), 'blue': _('Blue'), 'berry': _('Berry'),
    'olive': _('Olive'), 'purple': _('Purple'), 'brown': _('Brown'), 'sky': _('Sky'),
}


@register.inclusion_tag('admin_dashboard/partials/_reviewer_groups.html', takes_context=True)
def reviewer_groups_section(context, organization):
    available_colours = free_colours(organization)
    groups = groups_for(organization)
    chart_codes = {group.code for kind in CHART_KINDS if (group := chart_group(groups, kind))}
    kind_labels = {kind: label for kind, label, description in KINDS}
    rows = [
        {
            'row': row,
            'group': group_from_row(row),
            'built_in': row.code in by_code(BUILT_IN),
            'kind_label': kind_labels[row.kind],
            'fills_chart': row.code in chart_codes,
            'free_colours': [key for key in PALETTE
                             if key in available_colours or (row.is_on and key == row.colour)],
        }
        for row in organization_group_rows(organization)
    ]
    return {
        'organization': organization, 'groups': groups, 'rows': rows,
        'free_colours': available_colours, 'palette': PALETTE,
        'colours': [(key, COLOUR_LABELS[key]) for key in PALETTE], 'kinds': KINDS,
        'perms': context.get('perms'), 'csrf_token': context.get('csrf_token'),
    }
