"""Campaign invitation readiness and launch services."""

from django.db import transaction
from django.utils import timezone

from reviews.models import Campaign, ReviewerToken
from reviews.groups import collected
from reviews.outbox import queue_invitations
from reviews.services import self_assessment_token


def campaign_readiness(campaign):
    """Return a read-only preview of invitation readiness."""

    summaries = []

    cycles = (
        campaign.review_cycles
        .select_related('reviewee', 'questionnaire')
        .prefetch_related('tokens', 'groups')
        .order_by('reviewee__name', 'pk')
    )

    for cycle in cycles:
        groups = collected(cycle)
        self_codes = {g.code for g in groups if g.is_self}
        other_codes = {g.code for g in groups if not g.is_self}

        tokens = list(cycle.tokens.all())

        pending = [
            token for token in tokens
            if token.category in other_codes
            and token.reviewer_email
            and not token.invitation_sent_at
            and not token.completed_at
            and not token.invitation_queued_at
        ]

        queued = [
            token for token in tokens
            if token.reviewer_email
            and token.invitation_queued_at
            and not token.invitation_sent_at
        ]

        sent = [
            token for token in tokens
            if token.invitation_sent_at
        ]

        unaddressed = [
            token for token in tokens
            if token.category in other_codes
            and not token.reviewer_email
        ]

        self_tokens = [
            token for token in tokens
            if token.category in self_codes
        ]

        needs_self = bool(self_codes) and not any(
            token.invitation_sent_at
            or token.completed_at
            or token.invitation_queued_at
            for token in self_tokens
        )

        self_pending = (
            needs_self
            and bool(cycle.reviewee.email)
        )

        has_assigned_reviewers = any(
            token.category in other_codes
            and bool(token.reviewer_email)
            for token in tokens
        )

        missing_required_reviewers = (
            bool(other_codes) and not has_assigned_reviewers
        )

        if cycle.status != 'active':
            status = 'completed'
        elif missing_required_reviewers:
            status = 'incomplete'
        elif pending or self_pending:
            status = 'ready'
        elif queued:
            status = 'queued'
        elif sent:
            status = 'already_invited'
        else:
            status = 'incomplete'

        summaries.append({
            'cycle': cycle,
            'status': status,
            'pending_reviewers': len(pending),
            'queued': len(queued),
            'sent': len(sent),
            'unaddressed': len(unaddressed),
            'self_pending': bool(self_pending),
            'has_other_groups': bool(other_codes),
            'missing_required_reviewers': missing_required_reviewers,
        })

    return summaries


def launch_campaign(campaign):
    """Queue eligible invitations without resending existing ones.

    Rechecks eligibility under database locks before queueing.
    Does not send email directly or change cycle status.
    """

    with transaction.atomic():
        locked_campaign = Campaign.objects.select_for_update().get(
            pk=campaign.pk,
            organization_id=campaign.organization_id,
            is_archived=False,
        )

        cycles = list(
            locked_campaign.review_cycles
            .select_for_update()
            .select_related('reviewee')
            .filter(status='active')
            .order_by('pk')
        )

        reviewer_queued = 0
        self_queued = 0
        affected_cycles = 0

        for cycle in cycles:
            groups = collected(cycle)

            self_codes = {g.code for g in groups if g.is_self}
            other_codes = {g.code for g in groups if not g.is_self}

            # Do not launch self-assessment alone when the cycle
            # also requires external reviewers but none are assigned.
            if other_codes:
                has_assigned_reviewers = ReviewerToken.objects.filter(
                    cycle=cycle,
                    category__in=other_codes,
                    reviewer_email__isnull=False,
                ).exclude(reviewer_email='').exists()

                if not has_assigned_reviewers:
                    continue

            pending = ReviewerToken.objects.filter(
                cycle=cycle,
                category__in=other_codes,
                reviewer_email__isnull=False,
                invitation_sent_at__isnull=True,
                invitation_queued_at__isnull=True,
                completed_at__isnull=True,
            ).exclude(reviewer_email='')

            count = queue_invitations(pending)
            reviewer_queued += count

            self_count = 0

            if self_codes and cycle.reviewee.email:
                existing_self = ReviewerToken.objects.filter(
                    cycle=cycle,
                    category__in=self_codes,
                ).first()

                if (
                    existing_self is None
                    or (
                        not existing_self.invitation_sent_at
                        and not existing_self.completed_at
                        and not existing_self.invitation_queued_at
                    )
                ):
                    token = self_assessment_token(cycle)

                    self_count = queue_invitations(
                        ReviewerToken.objects.filter(
                            pk=token.pk,
                            invitation_queued_at__isnull=True,
                        )
                    )

            self_queued += self_count

            if count or self_count:
                affected_cycles += 1

        return {
            'cycles': affected_cycles,
            'reviewer_invitations': reviewer_queued,
            'self_assessments': self_queued,
            'total': reviewer_queued + self_queued,
        }
