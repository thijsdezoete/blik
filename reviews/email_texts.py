"""
The texts of a review email that an organization can change.

An email has four passages: subject, heading, opening and closing. The layout, the links and
some fixed lines between opening and closing stay Blik's. A passage is Blik's text in the
reader's language unless the organization saved its own text for exactly that language
(reviews.models.EmailText). So no email can miss a text.

A text is plain text with placeholders such as {name}. They are filled by plain replacement:
a text of an organization never goes through the template engine or through % formatting.
"""
import re
from dataclasses import dataclass
from functools import partial
from typing import Callable

from django.utils import translation
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _, gettext_lazy

from .models import EmailText

PASSAGES = ('subject', 'heading', 'opening', 'closing')
LIMITS = {'subject': 150, 'heading': 120, 'opening': 1500, 'closing': 1500}

# One line each: a line break in a subject is a mail header that does not send.
ONE_LINE = ('subject', 'heading')
# The closing can be empty: the email then ends after its fixed part.
REQUIRED = ('subject', 'heading', 'opening')
# In the HTML email these values are bold, as the name was before the texts could change.
BOLD = ('name', 'full_name', 'group')

PLACEHOLDER = re.compile(r'\{(\w+)\}')
# What a text can have with braces: all of it must be a placeholder of the email, or the reader sees the braces.
BRACES = re.compile(r'\{[^{}]*\}|[{}]')
# A control character that is no line end and no tab has no place in an email.
CONTROL = re.compile(r'[\x00-\x08\x0e-\x1f\x7f]')

PLACEHOLDER_HELP = {
    'name': gettext_lazy('the first name of the reviewee'),
    'full_name': gettext_lazy('the full name of the reviewee'),
    'organization': gettext_lazy('the name of your organization'),
    'questionnaire': gettext_lazy('the name of the questionnaire'),
    'group': gettext_lazy('the name of the group of the reviewer, for example "Peer Review"'),
}


@dataclass(frozen=True)
class Email:
    key: str
    # The email template without its ending: Blik's layout and the fixed part of the email
    template: str
    label: str
    note: str
    fixed_note: str
    placeholders: tuple
    blik: Callable[[], dict]


def links_texts():
    """Blik's texts of the links email, from the sentences the catalogues have, in the active language."""
    return {
        'subject': _('Your links to share with reviewers: %(questionnaire)s') % {'questionnaire': '{questionnaire}'},
        'heading': _('Your links to share'),
        'opening': '\n\n'.join([
            _('Hi %(name)s,') % {'name': '{full_name}'},
            _('Your 360 feedback cycle has started. Share these links with the people you want feedback from.'),
            _('It helps to ask a few colleagues personally before you share the link.'),
        ]),
        'closing': _('You can share each link with more than one person. They can stop and continue later.'),
    }


def self_assessment_texts(reminder=False):
    if reminder:
        subject, heading = _('Your self-assessment is still open: %(questionnaire)s'), _('Your self-assessment is still open')
        start = _('Your self-assessment is still open.')
    else:
        subject, heading = _('Your self-assessment: %(questionnaire)s'), _('Your self-assessment')
        start = _('Your 360 feedback cycle has started.')

    return {
        'subject': subject % {'questionnaire': '{questionnaire}'},
        'heading': heading,
        'opening': '\n\n'.join([
            _('Hi %(name)s,') % {'name': '{full_name}'},
            start + ' ' + _('Write down how you see yourself before you see what others think.'),
        ]),
        'closing': _('Your report puts your view next to theirs. The differences are often the most useful part.'),
    }


def invitation_texts():
    title = _('Your feedback for %(name)s') % {'name': '{full_name}'}

    return {
        'subject': title,
        'heading': title,
        'opening': '\n\n'.join([
            _('Hello,'),
            _('%(organization_name)s asks for your honest feedback about %(reviewee_name)s. '
              'This is a %(category)s.') % {
                'organization_name': '{organization}', 'reviewee_name': '{full_name}', 'category': '{group}'},
        ]),
        'closing': _('Thank you.'),
    }


def reminder_texts():
    title = _('Your feedback for %(name)s is still open') % {'name': '{full_name}'}

    return {
        'subject': title,
        'heading': title,
        'opening': '\n\n'.join([
            _('Hello,'),
            _('Your %(category)s for %(reviewee_name)s is still open.') % {
                'category': '{group}', 'reviewee_name': '{full_name}'},
        ]),
        'closing': '',
    }


def forms_texts(reminder=False):
    if reminder:
        subject, heading = _('Your feedback forms for %(organization)s are still open'), _('Your feedback forms are still open')
    else:
        subject, heading = _('Your feedback forms for %(organization)s'), _('Your feedback forms')

    return {
        'subject': subject % {'organization': '{organization}'},
        'heading': heading,
        'opening': '\n\n'.join([
            _('Hello,'),
            _('%(organization)s asks for your honest feedback.') % {'organization': '{organization}'},
        ]),
        'closing': _('Thank you.'),
    }


# The placeholders of an email about one reviewee
REVIEWEE = ('name', 'full_name', 'organization', 'questionnaire')

# In the order of the list on the Emails page
EMAILS = {
    'links': Email(
        key='links',
        template='emails/reviewee_invitation_links',
        label=gettext_lazy('Links to share'),
        note=gettext_lazy('Goes to the reviewee when a review starts.'),
        fixed_note=gettext_lazy(
            'Here the email shows the links of the review and the line "Reviewers stay anonymous." '
            'You cannot change this part.'),
        placeholders=REVIEWEE,
        blik=links_texts,
    ),
    'self_assessment': Email(
        key='self_assessment',
        template='emails/reviewee_self_assessment',
        label=gettext_lazy('Self-assessment'),
        note=gettext_lazy(
            'Goes to the reviewee when a review with a self-assessment starts. '
            'A reviewee who gets a form about a colleague at the same time gets the invitation with several forms.'),
        fixed_note=gettext_lazy(
            'Here the email shows the time that the form takes and the button to the form. '
            'You cannot change this part.'),
        placeholders=REVIEWEE,
        blik=self_assessment_texts,
    ),
    'self_assessment_reminder': Email(
        key='self_assessment_reminder',
        template='emails/reviewee_self_assessment',
        label=gettext_lazy('Self-assessment reminder'),
        note=gettext_lazy(
            'Goes to a reviewee whose self-assessment is still open. '
            'A reviewee who also has a form about a colleague open gets the reminder with several forms.'),
        fixed_note=gettext_lazy(
            'Here the email shows the time that the form takes and the button to the form. '
            'You cannot change this part.'),
        placeholders=REVIEWEE,
        blik=partial(self_assessment_texts, reminder=True),
    ),
    'invitation': Email(
        key='invitation',
        template='emails/reviewer_invitation',
        label=gettext_lazy('Reviewer invitation'),
        note=gettext_lazy('Goes to a reviewer who has one form to fill in.'),
        fixed_note=gettext_lazy(
            'Here the email shows the time that the form takes, the paragraph about anonymity and the '
            'button to the form. You cannot change this part.'),
        placeholders=REVIEWEE + ('group',),
        blik=invitation_texts,
    ),
    'reminder': Email(
        key='reminder',
        template='emails/reviewer_reminder',
        label=gettext_lazy('Reviewer reminder'),
        note=gettext_lazy('Goes to a reviewer whose form is still open.'),
        fixed_note=gettext_lazy(
            'Here the email shows how many colleagues responded, the time that the form takes, the line '
            '"Your answers are anonymous." and the button to the form. You cannot change this part.'),
        placeholders=REVIEWEE + ('group',),
        blik=reminder_texts,
    ),
    # One email for a reviewer with forms in several reviews: it has no single reviewee.
    'forms': Email(
        key='forms',
        template='emails/reviewer_invitation_bundle',
        label=gettext_lazy('Invitation with several forms'),
        note=gettext_lazy(
            'Goes to a person who has more than one form to fill in. '
            'A self-assessment is one of these forms.'),
        fixed_note=gettext_lazy(
            'Here the email shows the number of forms, the paragraph about anonymity, the list of the forms '
            'with their buttons and the link to the overview. You cannot change this part.'),
        placeholders=('organization',),
        blik=forms_texts,
    ),
    'forms_reminder': Email(
        key='forms_reminder',
        template='emails/reviewer_invitation_bundle',
        label=gettext_lazy('Reminder with several forms'),
        note=gettext_lazy(
            'Goes to a person who has more than one form still open. '
            'A self-assessment is one of these forms.'),
        fixed_note=gettext_lazy(
            'Here the email shows the number of forms, the paragraph about anonymity, the list of the forms '
            'with their buttons and the link to the overview. You cannot change this part.'),
        placeholders=('organization',),
        blik=partial(forms_texts, reminder=True),
    ),
}


def blik_texts(email, language):
    with translation.override(language):
        return EMAILS[email].blik()


def email_texts(organization, email, language):
    """The four passages of the email for a reader of language, not filled yet."""
    rows = EmailText.objects.filter(organization=organization, email=email, language=language)
    return {**blik_texts(email, language), **dict(rows.values_list('passage', 'text'))}


def custom_emails(organization, language):
    """The emails for which the organization has a text of its own in this language."""
    rows = EmailText.objects.filter(organization=organization, language=language)
    return set(rows.values_list('email', flat=True))


def custom_languages(organization, email):
    """The languages in which the organization has a text of its own for this email."""
    rows = EmailText.objects.filter(organization=organization, email=email)
    return set(rows.values_list('language', flat=True))


def clean(texts):
    """The four passages as they are stored: no spaces at the ends, one kind of line end."""
    # splitlines knows each line end that a mail header breaks on, also the soft line break of Word (a vertical tab).
    return {passage: CONTROL.sub('', '\n'.join((texts.get(passage) or '').splitlines())).strip()
            for passage in PASSAGES}


def problems(email, texts):
    """Why cleaned texts cannot be saved: passage to message. Empty when all is well."""
    allowed = EMAILS[email].placeholders
    found = {}
    for passage in PASSAGES:
        text = texts[passage]
        unknown = [found for found in BRACES.findall(text) if found[1:-1] not in allowed]
        if not text and passage in REQUIRED:
            found[passage] = _('This text cannot be empty.')
        elif len(text) > LIMITS[passage]:
            found[passage] = _('This text can have %(limit)s characters at most.') % {'limit': LIMITS[passage]}
        elif '\n' in text and passage in ONE_LINE:
            found[passage] = _('This text must be on one line.')
        elif unknown:
            found[passage] = _('%(name)s is not a placeholder of this email. Use %(allowed)s.') % {
                'name': unknown[0],
                'allowed': ', '.join('{%s}' % name for name in allowed),
            }
    return found


def save_texts(organization, email, language, texts):
    """
    Store cleaned, valid texts. A passage equal to Blik's text gets no row, so a later
    improvement of Blik's text reaches the organization.
    """
    blik = blik_texts(email, language)
    rows = EmailText.objects.filter(organization=organization, email=email, language=language)
    for passage in PASSAGES:
        if texts[passage] == blik[passage]:
            rows.filter(passage=passage).delete()
        else:
            EmailText.objects.update_or_create(
                organization=organization, email=email, language=language, passage=passage,
                defaults={'text': texts[passage]})


def reset_texts(organization, email, language):
    EmailText.objects.filter(organization=organization, email=email, language=language).delete()


def fill(text, values):
    """text with each {placeholder} that has a value replaced, in one pass: a value is never read again."""
    return PLACEHOLDER.sub(lambda match: values.get(match[1], match[0]), text)


def fill_html(text, values):
    """text as the paragraphs of an HTML email: escaped, an empty line starts a paragraph, names are bold."""
    def value(match):
        if match[1] not in values:
            return escape(match[0])
        filled = escape(values[match[1]])
        return f'<strong>{filled}</strong>' if match[1] in BOLD else filled

    def paragraph(part):
        # The pieces between placeholders are escaped one by one, so the tags above stay.
        pieces, end = [], 0
        for match in PLACEHOLDER.finditer(part):
            pieces += [escape(part[end:match.start()]), value(match)]
            end = match.end()
        pieces.append(escape(part[end:]))
        return '<p>' + ''.join(pieces).replace('\n', '<br>') + '</p>'

    return mark_safe(''.join(paragraph(part.strip()) for part in re.split(r'\n\s*\n', text) if part.strip()))


def filled(email, language, texts, values):
    """
    The four passages of an email for a reader of language, filled with values: what the
    template of the email needs. The opening and the closing come as plain text and as HTML.
    """
    return {
        # A name can have a line break (an import, the API): a mail header cannot.
        'subject': ' '.join(fill(texts['subject'], values).split()),
        'heading': fill(texts['heading'], values),
        'opening': fill(texts['opening'], values),
        'opening_html': fill_html(texts['opening'], values),
        'closing': fill(texts['closing'], values),
        'closing_html': fill_html(texts['closing'], values),
        # The line for the inbox list repeats Blik's opening, so it goes when the opening is the organization's.
        'blik_opening': texts['opening'] == blik_texts(email, language)['opening'],
    }
