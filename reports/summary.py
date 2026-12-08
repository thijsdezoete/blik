from datetime import date

from django.db.models import Count, Q

from .context import build_report_context, reader_numbers
from .models import Report
from .over_time import MAX_REVIEWS
from .services import self_vs_others_gap
from reviews.groups import groups_for


def reviewee_summary(reviewee, reader):
    """
    The reviews of a reviewee, newest first, and the numbers of the latest report.

    reader is 'all', 'manager' or 'own'. Each gets the display data of the report page they
    can open: view_report gives an admin and a manager the admin view, the reviewee's link
    gives the reviewee's view. A number that view leaves out is None here.
    """
    threshold = reviewee.organization.min_responses_for_anonymity
    cycles = reviewee.review_cycles.select_related('questionnaire', 'reviewee__organization').annotate(
        invited=Count('tokens'),
        answered=Count('tokens', filter=Q(tokens__completed_at__isnull=False)),
    ).prefetch_related('groups').order_by('-created_at', '-pk')
    # The rule of the reviewee list: a report shows once its cycle is completed
    reports = {
        report.cycle_id: report
        for report in Report.objects.filter(cycle__reviewee=reviewee, cycle__status='completed', available=True)
    }

    reviews = []
    latest = None
    for cycle in cycles:
        report = reports.get(cycle.pk)
        display_data = None
        if report:
            report.cycle = cycle
            display_data = build_report_context(report, is_admin_view=reader != 'own')['display_data']
            if latest is None:
                latest = (report, display_data)
        reviews.append({
            'cycle': cycle,
            'report': report,
            'display_data': display_data,
            'answered': cycle.answered,
            'invited': cycle.invited,
            'score': _score(display_data),
        })

    summary = {'reviews': reviews, 'latest_score': None, 'change': None, 'change_since': None, 'gap': None}
    if latest:
        report, display_data = latest
        comparison = display_data.get('comparison') or {}
        change = (comparison.get('overall_trend') or {}).get('change')
        summary.update({
            'latest_score': _score(display_data),
            'change': change,
            # The date of the review the change compares with, as the report generation stored it
            'change_since': date.fromisoformat(comparison['previous_cycle_date']) if change is not None else None,
            'gap': self_vs_others_gap(report.report_data, threshold, groups_for(report.cycle)),
        })
    return summary


def list_scores(reports, *, is_admin_view):
    """
    The numbers of a row of the people list.

    reports: the available reports of the completed cycles of one person, newest first.
    """
    if not reports:
        return None

    latest = reports[0]
    data = reader_numbers(latest, is_admin_view=is_admin_view)
    score = _score(data)
    comparison = data.get('comparison') or {}
    selected = [
        report for report in reports if report.cycle.questionnaire_id == latest.cycle.questionnaire_id
    ][:MAX_REVIEWS]
    points = []
    for report in reversed(selected):
        point = score if report is latest else _score(reader_numbers(report, is_admin_view=is_admin_view, trends=False))
        if point is not None:
            points.append(point)
    return {
        'score': score,
        'change': (comparison.get('overall_trend') or {}).get('change'),
        'points': points,
    }


def _score(display_data):
    sentiment = ((display_data or {}).get('insights') or {}).get('overall_sentiment') or {}
    return sentiment.get('score')
