from django.db.models.signals import post_save
from django.dispatch import receiver

from core.models import Organization
from reviews.groups import built_in_rows, forget_groups
from reviews.models import ReviewerGroup


@receiver(post_save, sender=Organization)
def create_default_reviewer_groups_for_organization(sender, instance, created, **kwargs):
    if not created or kwargs.get('raw', False):
        return

    instance.reviewer_groups.bulk_create([
        ReviewerGroup(organization=instance, **row) for row in built_in_rows()
    ])
    forget_groups(instance)
