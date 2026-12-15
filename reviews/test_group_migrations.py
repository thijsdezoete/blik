import uuid

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from reviews.models import CycleGroup


class CycleGroupMigrationTests(TransactionTestCase):
    # Every TransactionTestCase needs this: without it the flush after the test fills the content types
    # again, and the next class that restores the saved rows finds them taken.
    serialized_rollback = True

    def setUp(self):
        self.latest_targets = MigrationExecutor(connection).loader.graph.leaf_nodes()

    def tearDown(self):
        # Other transaction tests need every app restored, including migration dependants.
        MigrationExecutor(connection).migrate(self.latest_targets)
        super().tearDown()

    def migrate(self, targets):
        MigrationExecutor(connection).migrate(targets)
        executor = MigrationExecutor(connection)
        return executor.loader.project_state(list(executor.loader.applied_migrations)).apps

    def test_existing_groups_and_links_survive_the_copy_and_its_reverse(self):
        before = [('reviews', '0012_reviewcycle_send_links_email')]
        apps = self.migrate(before)
        Organization = apps.get_model('core', 'Organization')
        Reviewee = apps.get_model('accounts', 'Reviewee')
        Questionnaire = apps.get_model('questionnaires', 'Questionnaire')
        ReviewCycle = apps.get_model('reviews', 'ReviewCycle')
        org = Organization.objects.create(name='Acme', email='admin@acme.example')
        reviewee = Reviewee.objects.create(organization=org, name='Acme reviewee', email='reviewee@acme.example')
        questionnaire = Questionnaire.objects.create(organization=org, name='Acme feedback')
        codes = ('self', 'peer', 'manager', 'direct_report')
        links = [{code: uuid.uuid4() for code in codes} for _ in range(3)]
        cycles = [
            ReviewCycle.objects.create(
                reviewee=reviewee, questionnaire=questionnaire,
                include_self=i != 1, include_peer=i != 1,
                **{f'invitation_token_{code}': link for code, link in tokens.items()},
            )
            for i, tokens in enumerate(links)
        ]
        ReviewCycle.objects.filter(pk=cycles[2].pk).update(invitation_token_manager=None)

        apps = self.migrate([target for target in self.latest_targets if target[0] == 'reviews'])
        ReviewerGroup = apps.get_model('reviews', 'ReviewerGroup')
        self.assertEqual(list(ReviewerGroup.objects.filter(organization_id=org.pk).values_list(
            'code', 'kind', 'colour', 'position', 'is_on', 'name')),
            [('peer', 'peer', 'green', 1, True, ''), ('manager', 'manager', 'amber', 2, True, ''),
             ('direct_report', 'direct_report', 'blue', 3, True, '')])
        for i, cycle in enumerate(cycles):
            rows = list(CycleGroup.objects.filter(cycle_id=cycle.pk))
            self.assertEqual([(row.code, row.kind, row.colour, row.position, row.name) for row in rows],
                             [('self', 'self', '', 0, ''), ('peer', 'peer', 'green', 1, ''),
                              ('manager', 'manager', 'amber', 2, ''), ('direct_report', 'direct_report', 'blue', 3, '')])
            self.assertEqual([row.collected for row in rows],
                             [False, False, True, True] if i == 1 else [True, True, True, True])
            if i < 2:
                self.assertEqual({row.code: row.invitation_token for row in rows}, links[i])
        manager = CycleGroup.objects.get(cycle_id=cycles[2].pk, code='manager')
        self.assertIsInstance(manager.invitation_token, uuid.UUID)
        self.assertFalse(CycleGroup.objects.exclude(pk=manager.pk).filter(
            invitation_token=manager.invitation_token).exists())

        CycleGroup.objects.filter(cycle_id=cycles[0].pk, code='peer').delete()
        apps = self.migrate(before)
        restored_a = apps.get_model('reviews', 'ReviewCycle').objects.get(pk=cycles[0].pk)
        self.assertFalse(restored_a.include_peer)
        self.assertIsNone(restored_a.invitation_token_peer)
        restored = apps.get_model('reviews', 'ReviewCycle').objects.get(pk=cycles[1].pk)
        self.assertEqual(restored.invitation_token_peer, links[1]['peer'])
        self.assertFalse(restored.include_peer)

    def test_saved_list_switches_survive_the_copy_and_its_reverse(self):
        before = [('accounts', '0014_review_setup')]
        apps = self.migrate(before)
        Organization = apps.get_model('core', 'Organization')
        Reviewee = apps.get_model('accounts', 'Reviewee')
        ReviewSetup = apps.get_model('accounts', 'ReviewSetup')
        org = Organization.objects.create(name='Acme', email='admin@acme.example')
        reviewee = Reviewee.objects.create(organization=org, name='Acme reviewee', email='reviewee@acme.example')
        saved = ReviewSetup.objects.create(reviewee=reviewee, include_peer=False, include_direct_report=False)

        apps = self.migrate([target for target in self.latest_targets if target[0] == 'accounts'])
        copied = apps.get_model('accounts', 'ReviewSetup').objects.get(pk=saved.pk)
        self.assertEqual(copied.left_out, ['peer', 'direct_report'])

        apps = self.migrate(before)
        restored = apps.get_model('accounts', 'ReviewSetup').objects.get(pk=saved.pk)
        self.assertEqual((restored.include_peer, restored.include_direct_report), (False, False))
        self.assertEqual((restored.include_self, restored.include_manager), (True, True))
