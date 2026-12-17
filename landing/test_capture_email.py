from unittest import mock

from django.test import TestCase, override_settings

from landing.views import api_client


@override_settings(RATELIMIT_ENABLE=False)
class CaptureEmailTests(TestCase):
    def capture(self, email):
        session = self.client.session
        session['assessment_cycle_uuid'] = 'cycle'
        session['assessment_reviewee_uuid'] = 'reviewee'
        session.save()
        with (mock.patch.object(api_client, 'update_reviewee') as update,
              mock.patch.object(api_client, 'complete_cycle', return_value={'report_url': '/r/'})):
            self.client.post('/landing/dreyfus-assessment/capture-email/', {'email': email})
        return update.called

    def test_only_a_real_address_gets_the_report(self):
        for email, accepted in (('', False), ('@', False), ('a@b', False), ('x@localhost', False),
                                ('sam@acme.example', True)):
            with self.subTest(email=email):
                self.assertEqual(self.capture(email), accepted)
