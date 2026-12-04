"""
Management command to generate optimized demo data specifically for screenshots.
Creates a single organization with carefully crafted data for visual appeal.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone
from accounts.models import OrgUnit, OrgUnitMembership, Reviewee, UserProfile
from accounts.permissions import assign_organization_admin, assign_organization_member
from accounts.services import create_user_with_email_as_username
from questionnaires.models import Questionnaire, Question
from reviews.models import ReviewCycle, ReviewerToken, Response
from reviews.services import feedback_overview_url
from reports.services import generate_report
from reports.models import Report
from core.models import Organization
import uuid
import json
from datetime import timedelta
from urllib.parse import urlparse

User = get_user_model()


class Command(BaseCommand):
    help = 'Generate optimized demo data for screenshots'

    def add_arguments(self, parser):
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Clear existing demo data before generating new data'
        )

    def handle(self, *args, **options):
        clear_existing = options['clear']

        if clear_existing:
            self.stdout.write('Clearing existing screenshot demo data...')
            Response.objects.all().delete()
            ReviewerToken.objects.all().delete()
            ReviewCycle.objects.all().delete()
            OrgUnit.objects.all().delete()
            Reviewee.objects.all().delete()

            # Delete Acme Corporation organization and its users
            acme_org = Organization.objects.filter(name='Acme Corporation').first()
            if acme_org:
                # Delete user profiles and users for this org
                user_profiles = UserProfile.objects.filter(organization=acme_org)
                user_ids = list(user_profiles.values_list('user_id', flat=True))
                user_profiles.delete()
                User.objects.filter(id__in=user_ids).delete()
                acme_org.delete()

            self.stdout.write(self.style.SUCCESS('Cleared existing data'))

        # Create organization
        org = Organization.objects.create(
            name='Acme Corporation',
            email='admin@acme.example.com',
            min_responses_for_anonymity=3,
            default_users_can_create_cycles=False
        )
        self.stdout.write(self.style.SUCCESS(f'Created organization: {org.name}'))

        # Create admin user with proper org admin permissions
        admin, _ = create_user_with_email_as_username(
            email='admin@acme.example.com',
            password='demo123',
            first_name='Admin',
            last_name='User'
        )
        UserProfile.objects.create(
            user=admin,
            organization=org,
            can_create_cycles_for_others=True,
            # The dashboard screenshot shows the state of the cycles, with "How Blik works" folded.
            has_seen_welcome=True,
        )
        # Assign organization admin permissions
        assign_organization_admin(admin)
        self.stdout.write(self.style.SUCCESS(f'Created admin user: {admin.email} (password: demo123)'))

        # Create additional team members for team page
        team_members = [
            ('Sarah', 'Johnson', 'sarah.johnson@acme.example.com', True),  # Org Admin
            ('Michael', 'Chen', 'michael.chen@acme.example.com', False),  # Member
            ('Emily', 'Rodriguez', 'emily.rodriguez@acme.example.com', False),
            ('David', 'Kim', 'david.kim@acme.example.com', False),
            ('Lisa', 'Anderson', 'lisa.anderson@acme.example.com', False),
            ('James', 'Wilson', 'james.wilson@acme.example.com', False),
            ('Jessica', 'Martinez', 'jessica.martinez@acme.example.com', False),
            ('Daniel', 'Taylor', 'daniel.taylor@acme.example.com', True),  # Org Admin
        ]

        for first, last, email, is_admin in team_members:
            user, _ = create_user_with_email_as_username(
                email=email,
                password='demo123',
                first_name=first,
                last_name=last
            )
            UserProfile.objects.create(
                user=user,
                organization=org,
                can_create_cycles_for_others=is_admin,
                has_seen_welcome=True,
            )
            # Assign proper permissions
            if is_admin:
                assign_organization_admin(user)
            else:
                assign_organization_member(user, can_create_cycles_for_others=False)

        self.stdout.write(self.style.SUCCESS(f'Created {len(team_members)} team members'))

        # Get all questionnaires for the organization
        questionnaires_to_use = [
            "Professional Skills 360 Review",
            "Software Engineering 360 Review",
            "Manager 360 Review",
            "360 Degree Feedback"
        ]

        questionnaires = {}
        for q_name in questionnaires_to_use:
            q = Questionnaire.objects.filter(
                organization=org,
                name=q_name,
                is_active=True
            ).first()
            if q:
                questionnaires[q_name] = q
            else:
                self.stdout.write(self.style.WARNING(f'Questionnaire "{q_name}" not found'))

        if not questionnaires:
            self.stdout.write(self.style.ERROR(
                'No questionnaires found for organization.\n'
                'Make sure questionnaire fixtures are loaded and migrations have run.'
            ))
            return

        # Create completed reviewees with different questionnaires. The last value
        # is how each person rates themselves, so the self-vs-others gap on the
        # reviewees page shows a real spread (see SELF_RATING).
        reviewees_data = [
            ('Alex Rivera', 'alex.rivera@acme.example.com', 'Engineering', 'Professional Skills 360 Review', 'low'),
            ('Jordan Chen', 'jordan.chen@acme.example.com', 'Engineering', 'Software Engineering 360 Review', 'high'),
            ('Morgan Taylor', 'morgan.taylor@acme.example.com', 'Engineering', 'Manager 360 Review', 'aligned'),
            ('Casey Johnson', 'casey.johnson@acme.example.com', 'Product', '360 Degree Feedback', 'slightly_low'),
        ]

        # Create partial cycles for dashboard/invitation screenshots
        partial_reviewees_data = [
            ('Emma Davis', 'emma.davis@acme.example.com', 'Product', 'partial_60'),
            ('Robert Brown', 'robert.brown@acme.example.com', 'Design', 'partial_20'),
            ('Sophia Garcia', 'sophia.garcia@acme.example.com', 'Engineering', 'new_90'),
        ]

        cycles_output = []
        questionnaire_cycles = {}
        feedback_token_for_screenshots = None
        partial_cycles = {}  # reviewee name -> active cycle, for the overview reviewer below

        # Create completed cycles with different questionnaires
        for name, email, dept, questionnaire_name, self_rating in reviewees_data:
            if questionnaire_name not in questionnaires:
                self.stdout.write(self.style.WARNING(f'Skipping {name} - questionnaire not found'))
                continue

            reviewee = Reviewee.objects.create(
                name=name,
                email=email,
                department=dept,
                organization=org
            )

            questionnaire = questionnaires[questionnaire_name]
            cycle = self._create_completed_cycle(reviewee, questionnaire, admin, self_rating)

            cycle_data = {
                'reviewee': name,
                'questionnaire': questionnaire_name,
                'status': 'completed',
                'cycle_id': cycle.id,
                'cycle_uuid': str(cycle.uuid),
                'has_report': True
            }
            cycles_output.append(cycle_data)

            # Store by questionnaire type for easy reference
            q_key = questionnaire_name.lower().replace(' ', '_').replace('360', '').replace('review', '').strip('_')
            questionnaire_cycles[q_key] = cycle_data

        # Create partial cycles using first available questionnaire
        default_questionnaire = questionnaires.get("Software Engineering 360 Review") or list(questionnaires.values())[0]

        for name, email, dept, cycle_type in partial_reviewees_data:
            reviewee = Reviewee.objects.create(
                name=name,
                email=email,
                department=dept,
                organization=org
            )

            if cycle_type.startswith('partial_'):
                completion_pct = int(cycle_type.split('_')[1])
                cycle = self._create_partial_cycle(reviewee, default_questionnaire, admin, completion_pct)
                partial_cycles[name] = cycle
                cycles_output.append({
                    'reviewee': name,
                    'questionnaire': default_questionnaire.name,
                    'status': 'active',
                    'cycle_id': cycle.id,
                    'cycle_uuid': str(cycle.uuid),
                    'completion': f'{completion_pct}%'
                })

                # Get an uncompleted token for feedback form screenshots
                if not feedback_token_for_screenshots:
                    uncompleted_token = ReviewerToken.objects.filter(
                        cycle=cycle,
                        completed_at__isnull=True
                    ).first()
                    if uncompleted_token:
                        feedback_token_for_screenshots = str(uncompleted_token.token)

            elif cycle_type.startswith('new_'):
                claim_pct = int(cycle_type.split('_')[1])
                cycle = self._create_new_cycle(reviewee, default_questionnaire, admin, claim_pct)
                partial_cycles[name] = cycle
                cycles_output.append({
                    'reviewee': name,
                    'questionnaire': default_questionnaire.name,
                    'status': 'active',
                    'cycle_id': cycle.id,
                    'cycle_uuid': str(cycle.uuid),
                    'claimed': f'{claim_pct}%'
                })

        self.stdout.write(self.style.SUCCESS(f'Created {len(cycles_output)} review cycles'))

        org_units = self._create_org_chart(org)
        overview_email, overview_path = self._create_overview_reviewer(
            org, default_questionnaire, admin, partial_cycles)

        # Get report access tokens for all completed cycles
        report_tokens = {}
        for q_key, cycle_data in questionnaire_cycles.items():
            report = Report.objects.filter(cycle_id=cycle_data['cycle_id']).first()
            if report and report.access_token:
                report_tokens[q_key] = str(report.access_token)

        # Find partial cycle for screenshots
        partial_cycle = next((c for c in cycles_output if c.get('completion')), None)

        # Tokens for the reviewee's self-assessment and the reviewer thank-you page
        self_token = ReviewerToken.objects.filter(
            category='self', completed_at__isnull=True, cycle__status='active'
        ).first()
        completed_token = ReviewerToken.objects.filter(
            category='peer', completed_at__isnull=False, cycle__status='active'
        ).first()
        # A fresh link for the form in the reviewer's own language: a token keeps
        # the language of its first visit, so it cannot share one with the others.
        translated_token = ReviewerToken.objects.filter(
            category='peer', completed_at__isnull=True, cycle__status='active', language='',
        ).exclude(token=feedback_token_for_screenshots).first()

        # Output JSON for screenshot script
        output_data = {
            'organization_id': org.id,
            'organization_name': org.name,
            'admin_username': admin.email,
            'admin_password': 'demo123',
            'cycles': cycles_output,
            'questionnaire_cycles': questionnaire_cycles,
            'report_tokens': report_tokens,
            'partial_cycle_id': partial_cycle['cycle_id'] if partial_cycle else None,
            'partial_cycle_uuid': partial_cycle['cycle_uuid'] if partial_cycle else None,
            'partial_reviewee_uuid': (
                str(partial_cycles[partial_cycle['reviewee']].reviewee.uuid) if partial_cycle else None),
            'feedback_token': feedback_token_for_screenshots,
            'self_feedback_token': str(self_token.token) if self_token else None,
            'completed_feedback_token': str(completed_token.token) if completed_token else None,
            'translated_feedback_token': str(translated_token.token) if translated_token else None,
            'questionnaire_id': default_questionnaire.id,
            'questionnaire_uuid': str(default_questionnaire.uuid),
            'org_units': org_units,
            # The reviewer overview is a signed link; the path goes on the capture's base URL
            'overview_email': overview_email,
            'overview_path': overview_path,
            'team_count': len(team_members) + 1,
            'base_url': 'http://localhost:8000'
        }

        print('\n' + '='*80)
        print('SCREENSHOT DATA CONFIGURATION')
        print('='*80)
        print(json.dumps(output_data, indent=2))
        print('='*80)

        # Save to file for screenshot script
        with open('/tmp/blik_screenshot_config.json', 'w') as f:
            json.dump(output_data, f, indent=2)

        self.stdout.write(self.style.SUCCESS('\nConfiguration saved to: /tmp/blik_screenshot_config.json'))

    # Org chart: (unit, manager, members) by reviewee email. The heads of the two
    # departments are members of Leadership, so the units stack under the CEO.
    ORG_CHART = [
        ('Leadership', 'rachel.whitfield@acme.example.com',
         ['morgan.taylor@acme.example.com', 'casey.johnson@acme.example.com']),
        ('Engineering', 'morgan.taylor@acme.example.com',
         ['alex.rivera@acme.example.com', 'jordan.chen@acme.example.com',
          'sophia.garcia@acme.example.com', 'priya.natarajan@acme.example.com']),
        ('Product & Design', 'casey.johnson@acme.example.com',
         ['emma.davis@acme.example.com', 'robert.brown@acme.example.com',
          'nathan.hughes@acme.example.com']),
    ]
    # People who are only in the chart (no cycle of their own yet)
    CHART_ONLY_PEOPLE = [
        ('Rachel Whitfield', 'rachel.whitfield@acme.example.com', 'Leadership'),
        ('Priya Natarajan', 'priya.natarajan@acme.example.com', 'Engineering'),
        ('Nathan Hughes', 'nathan.hughes@acme.example.com', 'Design'),
    ]

    def _create_org_chart(self, org):
        """Three stacked units for the org chart page; returns the unit names."""
        for name, email, dept in self.CHART_ONLY_PEOPLE:
            Reviewee.objects.get_or_create(
                organization=org, email=email, defaults={'name': name, 'department': dept})
        people = {r.email: r for r in Reviewee.objects.filter(organization=org)}

        for order, (unit_name, manager, members) in enumerate(self.ORG_CHART):
            unit = OrgUnit.objects.create(organization=org, name=unit_name, display_order=order)
            OrgUnitMembership.objects.create(unit=unit, reviewee=people[manager], row=0, col=0)
            for col, member in enumerate(members):
                OrgUnitMembership.objects.create(unit=unit, reviewee=people[member], row=1, col=col)

        self.stdout.write(self.style.SUCCESS(f'Created {len(self.ORG_CHART)} org chart units'))
        return [unit_name for unit_name, _, _ in self.ORG_CHART]

    def _create_overview_reviewer(self, org, questionnaire, admin, partial_cycles):
        """
        One reviewer with four forms for the overview page: her own self-assessment
        (started), a colleague she has finished, one she has started and one she has
        not opened. Returns (email, path of the signed overview link).
        """
        email = 'priya.natarajan@acme.example.com'
        priya = Reviewee.objects.get(organization=org, email=email)
        own_cycle = self._create_new_cycle(priya, questionnaire, admin, 30)
        own_cycle.tokens.filter(category='self').update(reviewer_email=email)

        # (cycle, token filter): done, continue, start
        picks = [
            ('Emma Davis', {'category': 'peer', 'completed_at__isnull': False}),
            ('Sophia Garcia', {'category': 'peer', 'claimed_at__isnull': False, 'completed_at__isnull': True}),
            ('Robert Brown', {'category': 'peer', 'claimed_at__isnull': True}),
        ]
        for reviewee_name, token_filter in picks:
            cycle = partial_cycles.get(reviewee_name)
            if cycle is None:
                continue
            token = cycle.tokens.filter(reviewer_email__isnull=True, **token_filter).last()
            if token:
                token.reviewer_email = email
                token.save(update_fields=['reviewer_email'])

        self.stdout.write(self.style.SUCCESS(f'Reviewer overview for {email}'))
        return email, urlparse(feedback_overview_url(email, org)).path

    # Self rating per pattern: (1-5 rating from the question seed, share of a scale range).
    # Others average about 4.2, so these give gaps of about -1.5, -0.5, 0 and +0.8.
    SELF_RATING = {
        'low': (lambda seed: 2 if seed < 4 else 3, 0.4),  # imposter syndrome
        'slightly_low': (lambda seed: 3 if seed < 3 else 4, 0.6),
        'aligned': (lambda seed: 4 if seed < 8 else 5, 0.72),
        'high': (lambda seed: 5, 0.92),  # overconfident
    }

    def _create_completed_cycle(self, reviewee, questionnaire, admin_user, self_rating='low'):
        """Create a completed cycle with visually interesting data"""
        cycle = ReviewCycle.objects.create(
            reviewee=reviewee,
            questionnaire=questionnaire,
            created_by=admin_user,
            status='completed',
            report_finalized_at=timezone.now(),  # demo data: the finalize_reports cron must not email it
        )

        # Create tokens: 1 self, 3 managers, 4 peers, 2 direct reports = 10 total
        token_configs = [
            ('self', 1),
            ('manager', 3),
            ('peer', 4),
            ('direct_report', 2),
        ]

        tokens = []
        for category, count in token_configs:
            for _ in range(count):
                completed_time = timezone.now() - timedelta(days=7)
                token = ReviewerToken.objects.create(
                    cycle=cycle,
                    category=category,
                    token=uuid.uuid4(),
                    claimed_at=completed_time - timedelta(hours=24),
                    completed_at=completed_time
                )
                tokens.append(token)

        # Get questions
        questions = list(Question.objects.filter(
            section__questionnaire=questionnaire
        ).order_by('section__order', 'order'))

        # Create responses with differentiated patterns by category
        for token in tokens:
            for question in questions:
                question_seed = hash(question.id) % 10

                if question.question_type in ['rating', 'likert']:
                    # Create realistic differentiation between categories
                    if token.category == 'self':
                        rating = self.SELF_RATING[self_rating][0](question_seed)
                    elif token.category == 'manager':
                        # Managers rate slightly lower but fair (3-4, occasional 5)
                        if question_seed < 2:
                            rating = 3
                        elif question_seed < 8:
                            rating = 4
                        else:
                            rating = 5
                    elif token.category == 'peer':
                        # Peers rate high (4-5, mostly 4s)
                        rating = 4 if question_seed < 7 else 5
                    elif token.category == 'direct_report':
                        # Direct reports rate highest (4-5, mostly 5s)
                        rating = 5 if question_seed < 7 else 4
                    else:
                        rating = 4

                    answer_data = {'value': rating}
                    if question.question_type == 'likert':
                        # Likert answers store the id of the option at that scale position
                        options = list(question.options.all())
                        answer_data = {'value': options[min(rating, len(options)) - 1].id if options else ''}

                elif question.question_type == 'scale':
                    # Scale questions (e.g., 1-100)
                    config = question.config or {}
                    min_val = config.get('min', 1)
                    max_val = config.get('max', 100)
                    scale_range = max_val - min_val

                    if token.category == 'self':
                        share = self.SELF_RATING[self_rating][1]
                        scale_value = min_val + int(scale_range * min(share + question_seed / 50, 1))
                    elif token.category == 'manager':
                        # Managers rate 60-80% of range
                        scale_value = min_val + int(scale_range * (0.6 + (question_seed / 50)))
                    elif token.category == 'peer':
                        # Peers rate 70-90% of range
                        scale_value = min_val + int(scale_range * (0.7 + (question_seed / 50)))
                    elif token.category == 'direct_report':
                        # Direct reports rate highest (75-95% of range)
                        scale_value = min_val + int(scale_range * (0.75 + (question_seed / 50)))
                    else:
                        scale_value = min_val + int(scale_range * 0.7)

                    answer_data = {'value': scale_value}

                elif question.question_type == 'single_choice':
                    # Single choice questions - select based on weights if available
                    config = question.config or {}
                    options = list(question.options.all())
                    choices = [option.id for option in options]
                    weights = [option.weight for option in options if option.weight is not None]

                    if choices:
                        if weights and config.get('scoring_enabled'):
                            # Select higher weighted options based on category
                            if token.category == 'self':
                                # Self selects lower weighted options
                                idx = min(len(choices) - 1, max(0, question_seed % max(1, len(choices) // 2)))
                            elif token.category in ['peer', 'direct_report']:
                                # Peers/reports select higher weighted options
                                idx = max(0, len(choices) - 1 - (question_seed % max(1, len(choices) // 2)))
                            else:
                                # Managers select middle to high
                                idx = max(0, len(choices) // 2 + (question_seed % max(1, len(choices) // 2)))
                        else:
                            # Random selection
                            idx = question_seed % len(choices)
                        answer_data = {'value': choices[idx]}
                    else:
                        answer_data = {'value': ''}

                elif question.question_type == 'multiple_choice':
                    # Multiple choice questions - select multiple options
                    choices = [option.id for option in question.options.all()]

                    if choices:
                        # Select 1-3 options based on category
                        num_selections = 1 + (question_seed % 3)
                        if token.category == 'self':
                            # Self selects fewer options
                            num_selections = max(1, num_selections - 1)
                        elif token.category in ['peer', 'direct_report']:
                            # Peers/reports select more options
                            num_selections = min(len(choices), num_selections + 1)

                        # Select distinct options
                        selected = []
                        for i in range(min(num_selections, len(choices))):
                            idx = (question_seed + i * 7) % len(choices)
                            if choices[idx] not in selected:
                                selected.append(choices[idx])
                        answer_data = {'value': selected}
                    else:
                        answer_data = {'value': []}

                elif question.question_type == 'text':
                    # Add some text comments
                    if token.category != 'self' and hash(question.id) % 3 == 0:
                        comments = [
                            'Consistently delivers high-quality work and exceeds expectations.',
                            'Excellent communication skills and great team collaboration.',
                            'Shows strong technical expertise and helps others grow.',
                            'Could be more confident in presenting ideas to leadership.',
                        ]
                        answer_data = {'value': comments[hash(str(token.id) + str(question.id)) % len(comments)]}
                    else:
                        answer_data = {'value': ''}
                else:
                    answer_data = {'value': ''}

                Response.objects.create(
                    cycle=cycle,
                    question=question,
                    token=token,
                    category=token.category,
                    answer_data=answer_data
                )

        # Generate report
        try:
            generate_report(cycle)
            self.stdout.write(self.style.SUCCESS(f'Generated report for {reviewee.name}'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Could not generate report: {e}'))

        return cycle

    def _create_partial_cycle(self, reviewee, questionnaire, admin_user, completion_pct):
        """Create a partially completed cycle"""
        cycle = ReviewCycle.objects.create(
            reviewee=reviewee,
            questionnaire=questionnaire,
            created_by=admin_user,
            status='active'
        )

        total_tokens = 10
        completed_tokens = int(total_tokens * completion_pct / 100)

        # Create tokens
        categories = ['self'] + ['manager'] * 3 + ['peer'] * 4 + ['direct_report'] * 2

        for i, category in enumerate(categories):
            if i < completed_tokens:
                # Completed
                token = ReviewerToken.objects.create(
                    cycle=cycle,
                    category=category,
                    token=uuid.uuid4(),
                    claimed_at=timezone.now() - timedelta(days=10),
                    completed_at=timezone.now() - timedelta(days=5)
                )
                # Add responses
                questions = list(Question.objects.filter(
                    section__questionnaire=questionnaire
                ).order_by('section__order', 'order'))

                for question in questions:
                    if question.question_type == 'rating':
                        answer_data = {'value': 4}
                    elif question.question_type == 'likert':
                        options = list(question.options.all())
                        answer_data = {'value': options[min(4, len(options)) - 1].id if options else ''}
                    elif question.question_type == 'scale':
                        config = question.config or {}
                        min_val = config.get('min', 1)
                        max_val = config.get('max', 100)
                        scale_range = max_val - min_val
                        answer_data = {'value': min_val + int(scale_range * 0.7)}
                    elif question.question_type == 'single_choice':
                        choices = [option.id for option in question.options.all()]
                        if choices:
                            answer_data = {'value': choices[len(choices) // 2]}
                        else:
                            answer_data = {'value': ''}
                    elif question.question_type == 'multiple_choice':
                        choices = [option.id for option in question.options.all()]
                        if choices:
                            # Select 2 options from middle
                            selected = [choices[i] for i in range(min(2, len(choices)))]
                            answer_data = {'value': selected}
                        else:
                            answer_data = {'value': []}
                    else:
                        answer_data = {'value': ''}

                    Response.objects.create(
                        cycle=cycle,
                        question=question,
                        token=token,
                        category=category,
                        answer_data=answer_data
                    )
            elif i < completed_tokens + 2:
                # Claimed but not completed
                ReviewerToken.objects.create(
                    cycle=cycle,
                    category=category,
                    token=uuid.uuid4(),
                    claimed_at=timezone.now() - timedelta(days=3)
                )
            else:
                # Not claimed
                ReviewerToken.objects.create(
                    cycle=cycle,
                    category=category,
                    token=uuid.uuid4()
                )

        return cycle

    def _create_new_cycle(self, reviewee, questionnaire, admin_user, claim_pct):
        """Create a newly created cycle with high claim rate but low completion"""
        cycle = ReviewCycle.objects.create(
            reviewee=reviewee,
            questionnaire=questionnaire,
            created_by=admin_user,
            status='active'
        )

        total_tokens = 10
        claimed_tokens = int(total_tokens * claim_pct / 100)

        categories = ['self'] + ['manager'] * 3 + ['peer'] * 4 + ['direct_report'] * 2

        for i, category in enumerate(categories):
            if i < claimed_tokens:
                ReviewerToken.objects.create(
                    cycle=cycle,
                    category=category,
                    token=uuid.uuid4(),
                    claimed_at=timezone.now() - timedelta(days=1)
                )
            else:
                ReviewerToken.objects.create(
                    cycle=cycle,
                    category=category,
                    token=uuid.uuid4()
                )

        return cycle
