from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.forms import ProfileEditForm
from accounts.models import PasswordResetToken, Reviewee, UserProfile
from accounts.services import create_user_with_email_as_username
from core.factories import OrganizationFactory


def member(organization, email):
    user = User.objects.create_user(username=email, email=email, password='pw')
    UserProfile.objects.create(user=user, organization=organization)
    return user


class ChangeEmailTests(TestCase):
    def setUp(self):
        self.organization = OrganizationFactory()
        self.user = member(self.organization, 'sam@acme.example')

    def form(self, email):
        return ProfileEditForm({'first_name': 'Sam', 'last_name': '', 'email': email, 'language': ''},
                               instance=self.user)

    def test_the_address_of_another_user_is_refused_in_any_case(self):
        member(OrganizationFactory(), 'dana@acme.example')

        for email in ('dana@acme.example', 'DANA@acme.example'):
            with self.subTest(email=email):
                self.assertIn('email', self.form(email).errors)

    def test_the_address_of_a_colleague_without_an_account_is_refused_in_any_case(self):
        Reviewee.objects.create(organization=self.organization, name='Dana', email='dana@acme.example')

        for email in ('dana@acme.example', 'DANA@acme.example'):
            with self.subTest(email=email):
                self.assertIn('email', self.form(email).errors)

    def test_a_member_keeps_their_own_address_in_any_case(self):
        self.assertTrue(Reviewee.objects.filter(email='sam@acme.example').exists())

        for email in ('sam@acme.example', 'Sam@acme.example'):
            with self.subTest(email=email):
                self.assertEqual(self.form(email).errors, {})

    def test_a_new_address_is_accepted(self):
        self.assertEqual(self.form('sam.new@acme.example').errors, {})

    def test_a_person_of_another_organization_does_not_block_the_address(self):
        Reviewee.objects.create(organization=OrganizationFactory(), name='Sam', email='sam.new@acme.example')

        self.assertEqual(self.form('sam.new@acme.example').errors, {})


class OneAccountPerAddressTests(TestCase):
    def test_a_second_account_in_another_case_is_refused(self):
        User.objects.create_user(username='Sam@Acme.example', email='Sam@Acme.example')

        with self.assertRaises(ValueError):
            create_user_with_email_as_username('sam@acme.example')

    def test_a_new_account_gets_the_address_in_lower_case(self):
        user, _password = create_user_with_email_as_username(' Sam@Acme.example ')

        self.assertEqual((user.username, user.email), ('sam@acme.example', 'sam@acme.example'))


@override_settings(RATELIMIT_ENABLE=False)
class PasswordResetTests(TestCase):
    def test_the_reset_reaches_an_account_stored_in_mixed_case(self):
        user = member(OrganizationFactory(), 'Sam@Acme.example')

        self.client.post(reverse('forgot_password'), {'email': 'sam@acme.example'})

        self.assertEqual(PasswordResetToken.objects.get().user, user)
        self.assertEqual([m.to for m in mail.outbox], [[user.email]])
