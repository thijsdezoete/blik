from dataclasses import replace

from django import template

from reports.context import report_group_data
from reviews.groups import BUILT_IN_COLOURS, groups_for

register = template.Library()
register.filter('report_group_data', report_group_data)


@register.simple_tag
def built_in_report_groups():
    return tuple(replace(group, colour=BUILT_IN_COLOURS.get(group.code, '')) for group in groups_for())
