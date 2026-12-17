from django.db.models import Count, Max, Q

from notifications.models import SentEmail

from .groups import groups_for, label_of, sorted_codes
from .outbox import addressed


def _tokens_with_a_full_record(cycle):
    if cycle.status == 'completed':
        return cycle.tokens.none()
    return addressed(cycle.tokens)


def emails_sent(cycle, report=None):
    by_code = {
        row['category']: row
        for row in _tokens_with_a_full_record(cycle).values('category').annotate(
            total=Count('id'),
            invited=Count('invitation_sent_at'),
            invited_at=Max('invitation_sent_at'),
            reminded=Count('last_reminder_sent_at'),
            reminded_at=Max('last_reminder_sent_at'),
        )
    }
    groups = groups_for(cycle)
    rows = [(label_of(groups, code, 'review'), by_code[code]) for code in sorted_codes(groups, list(by_code))]

    about = Q(kind=SentEmail.CYCLE_SUMMARY, object_id=cycle.pk)
    if report is not None:
        about |= Q(kind=SentEmail.REPORT_READY, object_id=report.pk)
    sent_at = dict(SentEmail.objects.filter(about).values_list('kind', 'sent_at'))

    return {
        'invitations': [
            {'group': label, 'sent': row['invited'], 'total': row['total'], 'at': row['invited_at']}
            for label, row in rows
        ],
        'reminders': [
            {'group': label, 'sent': row['reminded'], 'at': row['reminded_at']}
            for label, row in rows if row['reminded']
        ],
        'summary_at': sent_at.get(SentEmail.CYCLE_SUMMARY),
        'report_at': sent_at.get(SentEmail.REPORT_READY),
    }

