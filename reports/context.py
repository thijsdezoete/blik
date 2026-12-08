from .report_texts import with_texts
from .services import (
    _get_previous_cycle_report,
    _hidden_groups,
    apply_display_anonymization,
    get_report_summary,
    radar_axes,
)
from reviews.groups import collected, exempt_codes, groups_for, others
from reviews.models import ReviewCycle
from reviews.palette import PALETTE


def report_group_data(groups):
    return [
        {'code': group.code, 'label': str(group.label),
         'colour': 'self' if group.is_self else group.colour if group.colour in PALETTE else 'none'}
        for group in groups
    ]


def reader_numbers(report, *, is_admin_view, trends=True):
    """
    The data of the report version this reader may see, without the texts.

    trends=False leaves out comparison and skips the check of the previous report.
    """
    cycle = report.cycle
    if is_admin_view and not cycle.organization.hide_below_threshold_from_managers:
        data = report.report_data
    else:
        threshold = cycle.organization.min_responses_for_anonymity
        groups = groups_for(cycle)
        data = apply_display_anonymization(
            report.report_data, min_threshold=threshold, exempt_categories=exempt_codes(groups), groups=groups)
        if trends:
            _leave_out_trends_from_hidden_previous(data, cycle, threshold)
    return data if trends else {key: value for key, value in data.items() if key != 'comparison'}


def display_report_data(report):
    """The reviewee's report data, with groups below the anonymity threshold hidden and texts added."""
    cycle = report.cycle
    return with_texts(reader_numbers(report, is_admin_view=False), cycle.questionnaire, cycle.reviewee.name)


def build_report_context(report, *, is_admin_view):
    """
    Template context for the report, shared by the web views and the PDF.

    Anonymize the stored data first: with_texts() adds the texts to insights that
    were calculated without the hidden groups.
    """
    cycle = report.cycle
    display_data = with_texts(
        reader_numbers(report, is_admin_view=is_admin_view), cycle.questionnaire, cycle.reviewee.name,
    )

    # From the data the reader may see, so the axis added for two sections holds no hidden group
    section_scores = (display_data.get('charts') or {}).get('section_scores') or {}
    groups = groups_for(cycle)
    axes = radar_axes(section_scores, groups)
    summary = get_report_summary(report)
    report_groups = report_group_data(groups)
    known = {group.code for group in groups}
    report_groups.extend(
        {'code': code, 'label': code, 'colour': 'none'}
        for code in summary['by_category'] if code not in known
    )

    return {
        'radar_axes': axes,
        'radar_has_overall': bool(axes) and len(axes) > len(section_scores),
        'cycle': cycle,
        'report': report,
        'report_data': display_data,
        'display_data': display_data,
        'summary': summary,
        'questionnaire': cycle.questionnaire.translated(),
        'is_admin_view': is_admin_view,
        'report_groups_list': groups,
        'report_groups': report_groups,
        'report_others': others(collected(cycle)),
    }


def _leave_out_trends_from_hidden_previous(display_data, cycle, threshold):
    """
    The trends compare with the previous report's stored combined values. When that report
    hides a group, its values include the group's answers, and the change gives them away.
    """
    comparison = display_data.get('comparison') or {}
    if 'overall_trend' not in comparison and 'section_trends' not in comparison:
        return
    if 'previous_cycle_date' in comparison:
        # A later completion can change which report is previous. The stored date is
        # the only reference we have; every cycle on that date must be safe to compare.
        previous_cycles = ReviewCycle.objects.filter(
            reviewee_id=cycle.reviewee_id,
            questionnaire_id=cycle.questionnaire_id,
            status='completed',
            created_at__lt=cycle.created_at,
        ).select_related('report').prefetch_related('groups')
        previous_reports = [
            getattr(previous, 'report', None)
            for previous in previous_cycles
            if previous.created_at.strftime('%Y-%m-%d') == comparison['previous_cycle_date']
        ]
    else:
        previous = _get_previous_cycle_report(cycle)
        if previous is None:
            return
        previous_reports = [previous]

    if not previous_reports or any(
        previous is None or not previous.available
        or _hidden_groups(previous.report_data, threshold, exempt_codes(groups_for(previous.cycle)))
        for previous in previous_reports
    ):
        comparison.pop('overall_trend', None)
        comparison.pop('section_trends', None)
