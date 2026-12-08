from django import template

from reviews.groups import groups_for

register = template.Library()


@register.simple_tag
def start_groups(organization):
    """The checkboxes of the start dialog in organization order, self first."""
    return [{'code': g.code, 'card': g.text('card'), 'is_self': g.is_self} for g in groups_for(organization)]
