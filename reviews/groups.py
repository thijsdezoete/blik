"""The reviewer groups: who gives feedback (self, peer, manager, direct report), their rules and their wordings.

Every place that needs a group reads it from here. Models are imported inside functions: the models import it.
"""
from dataclasses import dataclass, field, replace
import secrets
from typing import Any, Mapping

from django.utils.functional import lazy
from django.utils.translation import get_language, gettext_lazy, ngettext_lazy

from core.languages import translation_languages
from reviews.palette import PALETTE

RESERVED_CODES = frozenset({'self', 'others', 'others_avg', 'emails', 'source', 'flags', 'questionnaire', 'groups'})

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
    name: str = ''
    colour: str = ''
    names: Mapping[str, str] = field(default_factory=dict, compare=False, hash=False, repr=False)

    def _name(self):
        for language in translation_languages(get_language() or ''):
            if name := self.names.get(language):
                return name
        return self.name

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

    @property
    def label(self):
        return self.text('plural')

    @property
    def colour_class(self):
        if self.is_self:
            return 'group-self'
        return f'group-{self.colour}' if self.colour in PALETTE else 'group-none'

    def text(self, slot):
        """The slot's wording, empty where absent, with KeyError for an unknown slot.

        Names and translations are resolved in the language active when the text is shown.
        """
        if slot not in SLOTS:
            raise KeyError(slot)
        if self.name:
            if slot == 'description':
                # A built-in group with another name is still that group; a new group says how its kind behaves
                built_in = by_code(BUILT_IN)
                if self.code in built_in or self.kind in (PEER, DIRECT_REPORT):
                    return built_in.get(self.code, built_in.get(self.kind)).text(slot)
                return NAMED_DESCRIPTIONS.get(self.kind, '')
            if slot == 'picker_help':
                return ''
            if slot == 'placeholder':
                return gettext_lazy('Search for a person…')
            if slot == 'email_placeholder':
                return 'name@example.com'
            if slot == 'relation':
                return lazy(lambda: gettext_lazy('group: %(name)s') % {'name': self._name()}, str)()
            if slot == 'links_help':
                return gettext_lazy('For the people of this group. Each person who opens it gets their own review.')
            return lazy(self._name, str)()
        return self.wordings.get(slot, '')

    @property
    def review_phrase(self):
        """The review of this group as a part of a sentence: 'Peer Review', 'Customers review'."""
        if self.name:
            return lazy(lambda: gettext_lazy('%(name)s review') % {'name': self._name()}, str)()
        return self.text('review')

    def count_text(self, n):
        """'3 peers'; for the self-assessment 'Self-assessment'."""
        if self.name:
            return lazy(lambda: f'{self._name()}: {n}', str)()
        if self.count is None:
            return f'{n} {self.code}'
        if self.is_self:
            return str(self.count)
        return self.count % {'count': n}


# What the forms say under a new group, by the kind it behaves as
NAMED_DESCRIPTIONS = {
    MANAGER: gettext_lazy('Answers are shown also when one person answers'),
    OTHER: gettext_lazy('You add the reviewers by hand'),
}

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
BUILT_IN_COLOURS = {PEER: 'green', MANAGER: 'amber', DIRECT_REPORT: 'blue'}


def built_in_rows() -> list[dict]:
    return [
        {'code': group.code, 'kind': group.kind, 'colour': BUILT_IN_COLOURS[group.code], 'position': position}
        for position, group in enumerate(others(BUILT_IN), start=1)
    ]


def group_from_row(row) -> Group:
    built_in = by_code(BUILT_IN).get(row.code)
    if built_in is not None and not row.name:
        return replace(built_in, kind=row.kind, colour=row.colour, names=row.names)
    return Group(row.code, row.kind, name=row.name, colour=row.colour, names=row.names)


def organization_group_rows(organization):
    if not hasattr(organization, '_reviewer_group_rows'):
        organization._reviewer_group_rows = list(organization.reviewer_groups.all())
    return organization._reviewer_group_rows


def groups_for(source=None):
    """All groups, self first.

    Pass the cycle for a review that exists, the organization for a new review; None only where neither exists.
    """
    from accounts.models import ReviewSetup
    from core.models import Organization
    from reviews.models import ReviewCycle

    if source is None:
        return BUILT_IN
    if isinstance(source, Organization):
        if not hasattr(source, '_reviewer_groups'):
            rows = organization_group_rows(source)
            # No rows means built-ins; rows that are all off mean only self.
            source._reviewer_groups = (
                (BUILT_IN[0],) + tuple(group_from_row(row) for row in rows if row.is_on)
                if rows else BUILT_IN
            )
        return source._reviewer_groups
    if isinstance(source, ReviewCycle):
        if source._state.adding:
            return BUILT_IN
        # A saved cycle without rows shows the built-in groups but collects nothing.
        return tuple(group_from_row(row) for row in source._group_rows) or BUILT_IN
    if isinstance(source, ReviewSetup):
        return groups_for(source.reviewee.organization)
    raise TypeError(f'Unsupported reviewer group source: {type(source).__name__}')


def forget_groups(source) -> None:
    for name in ('_reviewer_groups', '_reviewer_group_rows', '_cycle_group_rows'):
        source.__dict__.pop(name, None)
    prefetched = getattr(source, '_prefetched_objects_cache', {})
    prefetched.pop('reviewer_groups', None)
    prefetched.pop('groups', None)


def collected(source):
    """The groups this source collects, in order."""
    return tuple(g for g in groups_for(source) if source.collects(g.code))


def collected_codes(groups, flags) -> list[str]:
    return [g.code for g in groups if flags.get(f'include_{g.code}', True)]


def others(groups):
    """The groups without the self-assessment."""
    return tuple(g for g in groups if not g.is_self)


def is_default(groups) -> bool:
    rest = others(groups)
    return (len(rest) == 3 and {g.code for g in rest} == {PEER, MANAGER, DIRECT_REPORT}
            and not any(g.name for g in rest))


def group_names(groups) -> str:
    return ', '.join(str(g.label) for g in others(groups))


def new_code(taken) -> str:
    while True:
        code = 'g' + secrets.token_hex(3)
        if code not in taken and code not in RESERVED_CODES:
            return code


def exempt_codes(groups):
    return [g.code for g in groups if g.exempt]


def by_code(groups):
    return {g.code: g for g in groups}


def chart_group(groups, kind):
    """The first group of this kind: the one the org chart fills."""
    return next((g for g in groups if g.kind == kind), None)


def chart_places(groups) -> tuple:
    return tuple(g for g in (chart_group(groups, MANAGER), chart_group(groups, DIRECT_REPORT)) if g is not None)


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
