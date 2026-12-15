from django.db import migrations
from django.db.models import F
from django.db.models.functions import Lower, Trim


KEEPER_PRIORITY = ('manager', 'direct_report', 'peer', 'other')


def merge_people(apps, schema_editor):
    Reviewee = apps.get_model('accounts', 'Reviewee')
    kept = {}
    for person in Reviewee.objects.order_by('created_at', 'pk').only('pk', 'organization_id', 'email').iterator():
        key = (person.organization_id, person.email.strip().lower())
        if key in kept:
            _merge(apps, kept[key], person.pk)
        else:
            kept[key] = person.pk
    Reviewee.objects.exclude(email=Lower(Trim(F('email')))).update(email=Lower(Trim(F('email'))))


def _merge(apps, kept_pk, other_pk):
    Reviewee = apps.get_model('accounts', 'Reviewee')
    Membership = apps.get_model('accounts', 'OrgUnitMembership')
    ReviewSetup = apps.get_model('accounts', 'ReviewSetup')
    SetupReviewer = apps.get_model('accounts', 'SetupReviewer')
    kept, other = Reviewee.objects.get(pk=kept_pk), Reviewee.objects.get(pk=other_pk)

    apps.get_model('reviews', 'ReviewCycle').objects.filter(reviewee=other).update(reviewee=kept)

    for place in Membership.objects.filter(reviewee=other):
        same_unit = Membership.objects.filter(unit=place.unit_id, reviewee=kept).first()
        if same_unit and same_unit.row <= place.row:
            place.delete()
            continue
        if same_unit:
            same_unit.delete()
        Membership.objects.filter(pk=place.pk).update(reviewee=kept)

    lists = set(SetupReviewer.objects.filter(person=other).values_list('setup', flat=True))

    other_list = ReviewSetup.objects.filter(reviewee=other).first()
    if other_list:
        kept_list = ReviewSetup.objects.filter(reviewee=kept).first()
        if kept_list is None:
            ReviewSetup.objects.filter(pk=other_list.pk).update(reviewee=kept)
        else:
            for row in SetupReviewer.objects.filter(setup=other_list):
                same = SetupReviewer.objects.filter(
                    setup=kept_list, category=row.category, person=row.person_id, email=row.email)
                if not same.exists():
                    SetupReviewer.objects.filter(pk=row.pk).update(setup=kept_list)
            if kept_list.questionnaire_id is None and other_list.questionnaire_id:
                ReviewSetup.objects.filter(pk=kept_list.pk).update(questionnaire=other_list.questionnaire_id)
            lists.add(kept_list.pk)
            other_list.delete()

    for row in SetupReviewer.objects.filter(person=other):
        if SetupReviewer.objects.filter(setup=row.setup_id, category=row.category, person=kept).exists():
            row.delete()
        else:
            SetupReviewer.objects.filter(pk=row.pk).update(person=kept)
    SetupReviewer.objects.filter(setup__reviewee=kept, person=kept).delete()
    for pk in lists:
        _one_group_per_person(apps, pk, kept.organization_id)

    Reviewee.objects.filter(pk=kept.pk).update(
        department=kept.department or other.department,
        language=kept.language or other.language,
        is_active=kept.is_active or other.is_active,
    )
    other.delete()


def _one_group_per_person(apps, setup_pk, organization_pk):
    groups = {
        group.code: (KEEPER_PRIORITY.index(group.kind) if group.kind in KEEPER_PRIORITY else 9, group.position)
        for group in apps.get_model('reviews', 'ReviewerGroup').objects.filter(organization=organization_pk)
    }
    for position, kind in enumerate(KEEPER_PRIORITY):
        groups.setdefault(kind, (position, 0))
    rows = apps.get_model('accounts', 'SetupReviewer').objects.filter(setup=setup_pk).select_related('person')
    seen = set()
    for row in sorted(rows, key=lambda row: (groups.get(row.category, (9, 0)), row.pk)):
        email = (row.person.email if row.person else row.email).strip().lower()
        if email in seen:
            row.delete()
        seen.add(email)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0019_reviewee_is_reviewee'),
        ('reviews', '0021_reviewcycle_send_report_email'),
    ]

    operations = [
        migrations.RunPython(merge_people, migrations.RunPython.noop),
    ]
