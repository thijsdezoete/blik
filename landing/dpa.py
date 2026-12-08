"""
The Data Processing Agreement (DPA) of the hosted service: who the processor
is and which sub-processors it uses. One list feeds the public sub-processor
page and Annex IV of the DPA, so the two cannot drift apart.
"""
from datetime import date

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
