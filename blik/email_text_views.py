"""The Emails page: an organization changes the texts of its review emails (reviews/email_texts.py)."""
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.utils import translation
from django.views.decorators.http import require_POST

from accounts.permissions import can_manage_organization_required
from core.languages import is_language
from reviews.email_texts import EMAILS, LIMITS, clean
from reviews.services import links_email_example


def posted_email(request):
    """The email and the language that a form of the page names, or a 404."""
    email, language = request.POST.get('email'), request.POST.get('language')

    if email not in EMAILS or not is_language(language):
        raise Http404

    return email, language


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
        # ponytail: one email so far. A second one needs a choice by `email` here.
        subject, text, html = links_email_example(request.organization, language, texts)

    return JsonResponse({'subject': subject, 'text': text, 'html': html})
