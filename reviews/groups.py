"""The reviewer groups: who gives feedback (self, peer, manager, direct report), their rules and their wordings.

Every place that needs a group reads it from here. This module imports no model: the models import it.
"""
from dataclasses import dataclass, field
from typing import Any, Mapping

from django.utils.translation import gettext_lazy, ngettext_lazy

# The kinds of group. The kind sets the rules; the code names the group.
SELF, MANAGER, PEER, DIRECT_REPORT, OTHER = 'self', 'manager', 'peer', 'direct_report', 'other'
# The kinds the org chart fills.
CHART_KINDS = (MANAGER, PEER, DIRECT_REPORT)

# Of several groups that fit one person, the kind that keeps them (first wins).
KEEPER_PRIORITY = (MANAGER, DIRECT_REPORT, PEER, OTHER)

SLOTS = (
    'review',             # the token category: 'Peer Review'
    'short',              # the report label: 'Peer'
    'plural',             # the email field label of the cycle form: 'Peers'
    'card',               # the row of the reviewers card: 'Peer review'
    'description',        # the help under the row of the reviewers card
    'placeholder',        # the placeholder of the reviewer picker
    'picker',             # the label of the reviewer picker of the cycle form
    'email_placeholder',  # the placeholder of the email field of the cycle form (not translated)
    'relation',           # what the reviewee is to the reviewer: 'your colleague'
    'links_title',        # the title of the link in the email with the links to the reviewee
    'links_help',         # the help under that link
    'column',             # the column of the page that sends the invitations of a bulk run: 'Peers'
    'picker_help',        # the help under the reviewer picker of the invitation page
)
TRANSLATED_SLOTS = tuple(slot for slot in SLOTS if slot != 'email_placeholder')


@dataclass(frozen=True)
class Group:
    code: str
    kind: str
    wordings: Mapping[str, Any] = field(default_factory=dict, compare=False, hash=False, repr=False)
    count: Any = field(default=None, compare=False, hash=False, repr=False)

    @property
    def is_self(self):
        return self.kind == SELF

    @property
    def exempt(self):
        """Never hidden by the anonymity threshold."""
        return self.kind in (SELF, MANAGER)

    @property
    def min_valid(self):
        """The answers needed for an average."""
        return 1 if self.exempt else 2

    @property
    def offers_chart_place(self):
        return self.kind in (MANAGER, DIRECT_REPORT)

    def text(self, slot):
        """The lazy translated wording of the slot; empty where the group has none. KeyError for an unknown slot."""
        if slot not in SLOTS:
            raise KeyError(slot)
        return self.wordings.get(slot, '')

    def count_text(self, n):
        """'3 peers'; for the self-assessment 'Self-assessment'."""
        if self.count is None:
            return f'{n} {self.code}'
        if self.is_self:
            return str(self.count)
        return self.count % {'count': n}


BUILT_IN = (
    Group(SELF, SELF, {
        'review': gettext_lazy('Self Assessment'),
        'short': gettext_lazy('Self'),
        'plural': gettext_lazy('Self'),
        'card': gettext_lazy('Self assessment'),
        'description': gettext_lazy('The reviewee rates themselves'),
        'placeholder': gettext_lazy('Usually the reviewee themselves'),
        'picker': gettext_lazy('Self Assessment'),
        'email_placeholder': 'reviewee@example.com',
        'column': gettext_lazy('Self'),
    }, gettext_lazy('Self-assessment')),
    Group(PEER, PEER, {
        'review': gettext_lazy('Peer Review'),
        'short': gettext_lazy('Peer'),
        'plural': gettext_lazy('Peers'),
        'card': gettext_lazy('Peer review'),
        'description': gettext_lazy('Colleagues at the same level'),
        'placeholder': gettext_lazy('Search for a peer…'),
        'picker': gettext_lazy('Peers'),
        'email_placeholder': 'peer1@example.com, peer2@example.com',
        'relation': gettext_lazy('your colleague'),
        'links_title': gettext_lazy('Peer Reviews'),
        'links_help': gettext_lazy('For your colleagues. Each person who opens it gets their own review.'),
        'column': gettext_lazy('Peers'),
        'picker_help': gettext_lazy('Colleagues at the same level'),
    }, ngettext_lazy('%(count)s peer', '%(count)s peers', 'count')),
    Group(MANAGER, MANAGER, {
        'review': gettext_lazy('Manager Review'),
        'short': gettext_lazy('Manager'),
        'plural': gettext_lazy('Manager'),
        'card': gettext_lazy('Manager review'),
        'description': gettext_lazy('Direct manager or supervisor'),
        'placeholder': gettext_lazy('Search for a manager…'),
        'picker': gettext_lazy('Manager/Supervisor'),
        'email_placeholder': 'manager@example.com',
        'relation': gettext_lazy('your direct report'),
        'links_title': gettext_lazy('Manager Review'),
        'links_help': gettext_lazy('For your manager.'),
        'column': gettext_lazy('Manager'),
    }, ngettext_lazy('%(count)s manager', '%(count)s managers', 'count')),
    Group(DIRECT_REPORT, DIRECT_REPORT, {
        'review': gettext_lazy('Direct Report Review'),
        'short': gettext_lazy('Direct Report'),
        'plural': gettext_lazy('Direct Reports'),
        'card': gettext_lazy('Direct report review'),
        'description': gettext_lazy('People who report to this reviewee'),
        'placeholder': gettext_lazy('Search for a direct report…'),
        'picker': gettext_lazy('Direct Reports'),
        'email_placeholder': 'report1@example.com',
        'relation': gettext_lazy('your manager'),
        'links_title': gettext_lazy('Direct Report Reviews'),
        'links_help': gettext_lazy(
            'For the people who report to you. Each person who opens it gets their own review.'),
        'column': gettext_lazy('Direct reports'),
        'picker_help': gettext_lazy('People who report to this reviewee'),
    }, ngettext_lazy('%(count)s direct report', '%(count)s direct reports', 'count')),
)
CATEGORY_ORDER = tuple(g.code for g in BUILT_IN)


def groups_for(source=None):
    """All groups, self first.

    Pass the cycle for a review that exists, the organization for a new review; None only where neither exists.
    In this stage every source has the built-in groups.
    """
    return BUILT_IN


def collected(cycle):
    """The groups this cycle collects, in order."""
    return tuple(g for g in groups_for(cycle) if getattr(cycle, f'include_{g.code}', False))


def others(groups):
    """The groups without the self-assessment."""
    return tuple(g for g in groups if not g.is_self)


def exempt_codes(groups):
    return [g.code for g in groups if g.exempt]


def by_code(groups):
    return {g.code: g for g in groups}


def chart_group(groups, kind):
    """The first group of this kind: the one the org chart fills."""
    return next((g for g in groups if g.kind == kind), None)


# Stage 3 removes this: then the forms follow the order of the organization.
def form_order(groups):
    """others() in the order of the forms of today: manager, peer, direct report, then the rest."""
    order = (MANAGER, PEER, DIRECT_REPORT)
    rest = others(groups)
    return tuple(sorted(rest, key=lambda g: order.index(g.kind) if g.kind in order else len(order)))


def keeper(groups, codes):
    """Of several codes that fit one person, the code that keeps them."""
    found = [g for g in groups if g.code in codes]
    if not found:
        return codes[0]

    def rank(g):
        return KEEPER_PRIORITY.index(g.kind) if g.kind in KEEPER_PRIORITY else len(KEEPER_PRIORITY)
    return min(found, key=rank).code


def label_of(groups, code, slot):
    """The wording of the group for the slot, or the code itself when the group is unknown."""
    group = by_code(groups).get(code)
    return group.text(slot) if group else code


def sorted_codes(groups, codes):
    """The codes in group order; unknown codes after them in the order given."""
    order = [g.code for g in groups]
    return [c for c in order if c in codes] + [c for c in codes if c not in order]


def min_valid_for(groups, code):
    """The answers needed for an average; 2 for an unknown code."""
    group = by_code(groups).get(code)
    return group.min_valid if group else 2
