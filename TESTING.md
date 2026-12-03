# Testing Quick Reference

## Run Tests

```bash
./test.sh              # All tests
./test.sh accounts     # Specific app
./test.sh --keepdb     # Faster (keep DB)
./test.sh -v           # Verbose
```

## Test the Image

```bash
scripts/test_image.sh  # After a change to Dockerfile or docker-entrypoint.sh
```

Builds the image, starts it, and checks that cron runs the scheduled commands and that a PDF renders.
Not part of `./test.sh`. It waits for the next 5-minute mark of the clock: up to 6 minutes.

## Utilities

```bash
./test.sh shell        # Interactive shell
./test.sh mailpit      # Open email UI (http://localhost:8125)
./test.sh clean        # Clean up
```

## Write Tests

```python
from django.test import TestCase
from core.factories import OrganizationFactory, UserFactory
from accounts.factories import RevieweeFactory

class MyTest(TestCase):
    def setUp(self):
        self.org = OrganizationFactory(name='Acme')
        self.user = UserFactory(username='john')

    def test_something(self):
        self.assertEqual(self.org.name, 'Acme')
```

## Available Factories

- `OrganizationFactory` - Organizations
- `UserFactory`, `AdminUserFactory` - Users
- `RevieweeFactory` - Reviewees
- `QuestionnaireFactory` - Questionnaires
- `QuestionFactory` - Questions
- `ReviewCycleFactory` - Review cycles
- `ReviewerTokenFactory` - Reviewer tokens

See `README.testing.md` for full documentation.
