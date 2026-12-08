"""
The Data Processing Agreement (DPA) of the hosted service: who the processor
is and which sub-processors it uses. One list feeds the public sub-processor
page and Annex IV of the DPA, so the two cannot drift apart.
"""
from datetime import date

from django import forms
from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.text import slugify

# Printed on every page. Change it when the text of the agreement or the list
# of sub-processors changes.
DPA_VERSION = '2026-12'

PROCESSOR = {
    'name': 'Thijs de Zoete Holding BV, trading as Blik360',
    'address': 'Hoogravenseweg 135, 3523 TK Utrecht, the Netherlands',
    'registration': 'KvK 62769634',
    'contact': 'privacy@blik360.com',
    'signatory_name': 'Thijs de Zoete',
    'signatory_title': 'Founder, Blik360',
}

# Change this date with every change to SUBPROCESSORS.
SUBPROCESSORS_UPDATED = date(2026, 12, 8)

# annex: the provider processes the data in a customer's Blik account, and so
# goes into Annex IV of the DPA. The others hold Blik's own billing and mail.
# Entities and safeguards come from each provider's own legal pages.
SUBPROCESSORS = [
    {
        'name': 'Hetzner',
        'entity': 'Hetzner Online GmbH',
        'entity_country': 'Germany',
        'purpose': 'Hosting of the application, the database and the backups',
        'data': 'All data in a Blik account',
        'location': 'Helsinki, Finland (application and database); Nuremberg, Germany (backups)',
        'safeguard': 'No transfer outside the EU',
        'annex': True,
    },
    {
        'name': 'Cloudflare',
        'entity': 'Cloudflare, Inc.',
        'entity_country': 'United States',
        'purpose': 'Proxy, protection against attacks and DNS; routing of mail sent to blik360.com addresses',
        'data': 'All traffic between a browser and Blik; mail sent to Blik',
        'location': 'Global network',
        'safeguard': 'Standard Contractual Clauses and the EU-US Data Privacy Framework',
        'annex': True,
    },
    {
        'name': 'Mailgun',
        'entity': 'Mailgun Technologies, Inc. (Sinch Email)',
        'entity_country': 'United States',
        'purpose': 'Sending email: invitations, reminders and reports',
        'data': 'Names, email addresses and the content of the emails; '
                'report PDF files when an organization attaches them',
        'location': 'EU region',
        'safeguard': 'Standard Contractual Clauses and the EU-US Data Privacy Framework',
        'annex': True,
    },
    {
        'name': 'Stripe',
        'entity': 'Stripe Payments Europe, Limited',
        'entity_country': 'Ireland',
        'purpose': 'Payments',
        'data': 'Billing contact and payment data of an account',
        'location': 'EU and United States',
        'safeguard': 'EU-US Data Privacy Framework and Standard Contractual Clauses',
        'annex': False,
    },
    {
        'name': 'Google (Gmail)',
        'entity': 'Google Ireland Limited',
        'entity_country': 'Ireland',
        'purpose': 'Mailbox for mail that customers send to Blik',
        'data': 'Mail that customers send to Blik',
        'location': 'EU and United States',
        'safeguard': 'EU-US Data Privacy Framework and Standard Contractual Clauses',
        'annex': False,
    },
]


def annex_subprocessors():
    """The sub-processors of Annex IV: those that process customer data."""
    return [entry for entry in SUBPROCESSORS if entry['annex']]


def colour_scheme_css():
    """
    The colour variables of the application, for the PDF: the :root block of
    main.css, which is the light theme. The document does not load main.css
    itself, because the rest of that stylesheet is for screens.
    """
    css = (settings.BASE_DIR / 'static' / 'css' / 'main.css').read_text()
    # ponytail: the block has no braces inside it; a nested rule there needs a real parser
    start = css.index(':root {')
    return css[start:css.index('}', start) + 1]


def render_dpa_html(details, today):
    """The agreement for one controller. details: the cleaned data of the request form."""
    return render_to_string('landing/dpa/document.html', {
        'scheme_css': colour_scheme_css(),
        'details': details,
        'processor': PROCESSOR,
        'subprocessors': annex_subprocessors(),
        'version': DPA_VERSION,
        'today': today,
        'font_dir': (settings.BASE_DIR / 'static' / 'fonts' / 'roboto').as_uri(),
    })


def render_dpa_pdf(details, today):
    # Imported here: a landing container that cannot load WeasyPrint still serves its pages.
    import weasyprint
    from weasyprint.urls import URLFetcher

    # Fonts come from local files: a render never touches the network.
    fetcher = URLFetcher(allowed_protocols={'file', 'data'})
    html = render_dpa_html(details, today)
    return weasyprint.HTML(string=html, base_url=str(settings.BASE_DIR), url_fetcher=fetcher).write_pdf()


def dpa_filename(legal_name, today):
    # A name without Latin letters gives an empty slug: the date alone names the file then.
    return '-'.join(filter(None, ['blik-dpa', slugify(legal_name), f'{today:%Y-%m-%d}'])) + '.pdf'


class DpaRequestForm(forms.Form):
    """What the agreement needs to know about the controller."""
    legal_name = forms.CharField(label='Legal name of your company', max_length=200)
    address = forms.CharField(label='Address', max_length=500, widget=forms.Textarea(attrs={'rows': 3}))
    registration_number = forms.CharField(
        label='Registration number (optional)', max_length=100, required=False)
    signatory_name = forms.CharField(label='Name of the person who signs', max_length=200)
    signatory_title = forms.CharField(label='Title of that person (optional)', max_length=200, required=False)
    email = forms.EmailField(label='Work email')
    # Honeypot: the page hides this field from people. A filled one is a bot.
    website = forms.CharField(required=False)


def send_dpa_request(details):
    """
    Mail the filled-in agreement to the owner, who signs it and replies to the
    requester. Nothing goes to the address that was typed in: the form cannot
    be used to send mail to other people.
    """
    today = timezone.localdate()
    signs = ', '.join(filter(None, [details['signatory_name'], details['signatory_title']]))
    message = EmailMessage(
        # One line: a line break in the name must not reach the mail headers
        subject='DPA request: ' + ' '.join(details['legal_name'].split()),
        body=(
            'A request for a signed Data Processing Agreement.\n\n'
            f"Company: {details['legal_name']}\n"
            f"Address: {details['address']}\n"
            f"Registration number: {details['registration_number'] or '-'}\n"
            f"Signs: {signs}\n"
            f"Email: {details['email']}\n\n"
            'Sign the attached PDF and reply to this email to send it to the requester.\n'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[settings.DPA_REQUEST_EMAIL],
        reply_to=[details['email']],
    )
    message.attach(dpa_filename(details['legal_name'], today), render_dpa_pdf(details, today), 'application/pdf')
    message.send()
