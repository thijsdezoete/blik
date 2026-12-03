from django import template
from django.utils.safestring import mark_safe

from reviews.groups import by_code, group_names, groups_for, is_default, others
from reviews.palette import PALETTE

register = template.Library()
register.filter('default_groups', is_default)
register.filter('group_names', group_names)


@register.simple_tag
def groups_of(source):
    return groups_for(source)


@register.filter
def exempt_names(groups):
    return ', '.join(str(g.label) for g in others(groups) if g.exempt)


@register.filter
def group_class(code, groups):
    group = by_code(groups).get(code)
    return group.colour_class if group is not None else 'group-none'


@register.simple_tag
def group_palette_css():
    rules = []
    for key, colours in PALETTE.items():
        rules.extend([
            f':root {{ --group-{key}: {colours["light"]}; --group-{key}-ink: {colours["ink"]}; }}',
            f'[data-theme="dark"] {{ --group-{key}: {colours["dark"]}; --group-{key}-ink: {colours["dark"]}; }}',
            f'.group-{key} {{ --g: var(--group-{key}); --g-ink: var(--group-{key}-ink); }}',
        ])
    # Only the fixed palette supplies this CSS; group names never enter it.
    return mark_safe('<style>' + '\n'.join(rules) + '</style>')
