from django import template

from reviews.groups import form_order, groups_for

register = template.Library()


@register.simple_tag
def start_groups(organization):
    """The checkboxes of the start dialog, in the order of the forms: self first, then form_order."""
    groups = groups_for(organization)
    ordered = [g for g in groups if g.is_self] + list(form_order(groups))
    return [{'code': g.code, 'card': g.text('card')} for g in ordered]
