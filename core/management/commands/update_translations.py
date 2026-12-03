"""
Update the translation catalogues.

Usage:
    python manage.py update_translations

Updates the django, djangojs and questionnaires domains unless --domain
selects one. All configured languages except the source language are updated.

Project translation policy:
- no source-code locations
- no line wrapping
- no obsolete entries
- msgmerge fuzzy matching is disabled

Disabling fuzzy matching is intentional. When an English source string changes,
gettext must not guess that an unrelated existing translation is equivalent.
A genuinely new or changed source string is therefore left untranslated until
it is reviewed, rather than being populated with an unsafe fuzzy guess.

The questionnaires domain contains texts from shipped questionnaire fixtures
rather than source-code gettext calls.
"""

import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError
from django.core.management.commands.makemessages import (
    Command as MakeMessagesCommand,
)
from django.utils.translation import to_locale

from questionnaires.shipped import (
    DOMAIN as QUESTIONNAIRE_DOMAIN,
    TEMPLATE_NAMES,
    get_template_texts,
)


IGNORE_PATTERNS = [
    'landing/*',
    'templates/landing/*',
    'staticfiles/*',
    'node_modules/*',
]

FORMAT_OPTIONS = ['--no-wrap', '--no-location']

# This option belongs to msgmerge only. It must never be passed to xgettext.
MSGMERGE_OPTIONS = [
    *MakeMessagesCommand.msgmerge_options,
    '--no-fuzzy-matching',
]


def run(*args, source=None):
    """Run a gettext tool, returning stdout or raising its stderr."""

    result = subprocess.run(
        args,
        input=source,
        capture_output=True,
        text=True,
    )

    if result.returncode:
        raise CommandError(result.stderr)

    return result.stdout


def get_template_catalogue():
    """Build the PO template for the shipped-questionnaires domain."""

    source = '\n'.join(
        f'pgettext({key!r}, {text!r})'
        for key in TEMPLATE_NAMES
        for text in get_template_texts(key)
    )

    catalogue = run(
        'xgettext',
        '--language=Python',
        '--keyword=pgettext:1c,2',
        '--from-code=UTF-8',
        *FORMAT_OPTIONS,
        '--output=-',
        '-',
        source=source,
    )

    return catalogue.replace('charset=CHARSET', 'charset=UTF-8')


class Command(MakeMessagesCommand):
    help = (
        'Update translation catalogues deterministically without '
        'locations, wrapping, obsolete messages or fuzzy matching'
    )

    # Django's normal django/djangojs makemessages path uses this attribute.
    # This therefore applies our no-fuzzy policy to those domains.
    msgmerge_options = MSGMERGE_OPTIONS

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.set_defaults(domain=None)

    def handle(
        self,
        *args,
        domain,
        locale,
        ignore_patterns,
        **options,
    ):
        options['locale'] = self.get_locale(locale)
        options['ignore_patterns'] = [
            *ignore_patterns,
            *IGNORE_PATTERNS,
        ]
        options['no_location'] = True
        options['no_obsolete'] = True
        options['no_wrap'] = True

        domains = (
            [domain]
            if domain
            else ['django', 'djangojs', QUESTIONNAIRE_DOMAIN]
        )

        for current_domain in domains:
            if current_domain == QUESTIONNAIRE_DOMAIN:
                self.update_questionnaire_catalogues(options['locale'])
            else:
                super().handle(
                    *args,
                    domain=current_domain,
                    **options,
                )

    @staticmethod
    def get_locale(locale):
        """Return requested locales, or all non-source locales."""

        if locale:
            return locale

        source_language = settings.LANGUAGE_CODE

        return [
            to_locale(code)
            for code, _name in settings.LANGUAGES
            if code != source_language
        ]

    @staticmethod
    def update_questionnaire_catalogues(locales):
        """Update shipped-questionnaire translations."""

        locale_dir = Path(settings.LOCALE_PATHS[0])

        with tempfile.TemporaryDirectory() as directory:
            template = (
                Path(directory)
                / f'{QUESTIONNAIRE_DOMAIN}.pot'
            )
            template.write_text(
                get_template_catalogue(),
                encoding='utf-8',
            )

            for locale in locales:
                catalogue = (
                    locale_dir
                    / locale
                    / 'LC_MESSAGES'
                    / f'{QUESTIONNAIRE_DOMAIN}.po'
                )

                if catalogue.exists():
                    run(
                        'msgmerge',
                        *MSGMERGE_OPTIONS,
                        *FORMAT_OPTIONS,
                        catalogue,
                        template,
                    )
                else:
                    catalogue.parent.mkdir(
                        parents=True,
                        exist_ok=True,
                    )
                    run(
                        'msginit',
                        '--no-translator',
                        '--no-wrap',
                        '--locale',
                        locale,
                        '-i',
                        template,
                        '-o',
                        catalogue,
                    )

                run(
                    'msgattrib',
                    *MakeMessagesCommand.msgattrib_options,
                    *FORMAT_OPTIONS,
                    '-o',
                    catalogue,
                    catalogue,
                )
