"""The Emails page: an organization changes the texts of its review emails (reviews/email_texts.py)."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.http import require_POST

from accounts.permissions import can_manage_organization_required
from core.languages import default_language, is_language, language_name
from reviews.email_texts import (
    EMAILS, LIMITS, PASSAGES, PLACEHOLDER_HELP, clean, custom_emails, custom_languages, email_texts, problems,
    reset_texts, save_texts,
)
from reviews.services import email_example

LABELS = {
    'subject': gettext_lazy('Subject'),
    'heading': gettext_lazy('Heading'),
    'opening': gettext_lazy('Opening'),
    'closing': gettext_lazy('Closing'),
}
# The passages of more than one line, with the height of their field
ROWS = {'opening': 8, 'closing': 4}


def posted_email(request):
    """The email and the language that a form of the page names, or a 404."""
    email, language = request.POST.get('email'), request.POST.get('language')

    if email not in EMAILS or not is_language(language):
        raise Http404

    return email, language


@login_required
@can_manage_organization_required
def email_texts_page(request):
    """
    The texts of one email in one language, next to the email as it goes out. Nothing is
    saved until the user saves: these texts go to people.
    """
    organization = request.organization
    email, language = request.GET.get('email'), request.GET.get('lang')

    if email not in EMAILS:
        email = next(iter(EMAILS))
    if not is_language(language):
        language = default_language(organization)

    typed, errors = None, {}

    if request.method == 'POST':
        email, language = posted_email(request)
        page = f"{reverse('email_texts')}?email={email}&lang={language}"

        if request.POST.get('action') == 'reset':
            reset_texts(organization, email, language)
            messages.success(request, _("The email uses Blik's text again."))
            return redirect(page)

        typed = clean(request.POST)
        errors = problems(email, typed)

        if not errors:
            save_texts(organization, email, language, typed)
            messages.success(request, _('The email text is saved.'))
            return redirect(page)

    texts = typed or email_texts(organization, email, language)
    custom = custom_languages(organization, email)
    own = custom_emails(organization, language)
    first = default_language(organization)

    return render(request, 'admin_dashboard/email_texts.html', {
        'email': EMAILS[email],
        'emails': [{'key': key, 'label': item.label, 'custom': key in own} for key, item in EMAILS.items()],
        'language': language,
        'language_name': language_name(language),
        # The organization's own language first, the others in Blik's order
        'tabs': [
            {'code': code, 'name': name, 'custom': code in custom}
            for code, name in sorted(settings.LANGUAGES, key=lambda item: item[0] != first)
        ],
        'fields': [
            {'passage': passage, 'label': LABELS[passage], 'value': texts[passage], 'limit': LIMITS[passage],
             'rows': ROWS.get(passage), 'error': errors.get(passage)}
            for passage in PASSAGES
        ],
        'placeholders': [('{%s}' % name, PLACEHOLDER_HELP[name]) for name in EMAILS[email].placeholders],
        'has_group': 'group' in EMAILS[email].placeholders,
        'has_custom': language in custom,
        'unsaved': bool(errors),
        'draft_key': f'blik-email-draft:{organization.pk}:{email}:{language}',
    })


@login_required
@can_manage_organization_required
@require_POST
def email_text_preview(request):
    """
    The email as it goes out, with the texts of the fields and example values. The texts need
    not be saved and need not be valid: the preview shows what the user types.
    """
    email, language = posted_email(request)
    texts = {passage: text[:LIMITS[passage]] for passage, text in clean(request.POST).items()}

    with translation.override(language):
        subject, text, html = email_example(
            email, request.organization, language, texts, group_code=request.POST.get('preview_group'))

    return JsonResponse({'subject': subject, 'text': text, 'html': html})
