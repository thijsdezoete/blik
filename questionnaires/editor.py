"""
The save logic of the questionnaire editor.

The editor page posts the fields of one question, or one weight, and shows the result. These functions check what was
posted and store it. Their EditorError texts are shown to the creator. report_preview computes the example report the
page shows next to the questions.
"""

import random
import re
from functools import partial
from math import isfinite

from django.db import transaction
from django.db.models import Count, Max
from django.utils import formats, translation
from django.utils.translation import gettext as _, gettext_lazy

from core.languages import is_language, language_name
from reports.dreyfus_service import (
    DEFAULT_ADVICE_THRESHOLD, DREYFUS_STAGES, _level_to_stage, advice_applies, advice_stages_of, advice_threshold_of,
    agency_profile_with_texts, skill_profile_with_texts,
)
from reports.scoring import rating_option_count, score_range
from reports.services import radar_axes
from reviews.models import Response
from reviews.groups import groups_for

from .action_items import add_action_item_keys
from .answer_options import DEFAULT_LIKERT_SCALE, DEFAULT_RATING_LABELS, OPTION_TYPES, save_options
from .models import AnswerOption, Question, QuestionSection, Questionnaire
from .presentation import question_scoring
from .translations import get_language_states, has_translation

WEIGHTS = (0, 0.5, 1, 1.5, 2)
WEIGHT_NAMES = {
    0: gettext_lazy('Does not count'),
    0.5: gettext_lazy('Counts half'),
    1: gettext_lazy('Counts once'),
    1.5: gettext_lazy('Counts 1.5 times'),
    2: gettext_lazy('Counts double'),
}
MODELS = ('skill', 'agency')
# The texts of each model in the card "The report" and in the report preview; a new model of MODELS needs its entry
MODEL_TEXTS = {
    'skill': {
        'choice': gettext_lazy('Skill level (Dreyfus model)'),
        'help': gettext_lazy('Shows which of five stages the person is at, from Novice to Expert.'),
        'name': gettext_lazy('Skill level'),
        'example': gettext_lazy('Example: "Alex solves hard problems without help" says something about skill.'),
    },
    'agency': {
        'choice': gettext_lazy('Initiative (agency model)'),
        'help': gettext_lazy('Shows how much the person acts without being asked, in five levels.'),
        'name': gettext_lazy('Initiative'),
        'example': gettext_lazy(
            'Example: "Alex starts improvements without being asked" says something about initiative.'
        ),
    },
}

# The example scores of the reviewer groups in the report preview, as shifts of a topic's example score
# (example numbers per built-in group; a group without one gets the topic's score)
EXAMPLE_GROUP_SHIFTS = {'self': -0.2, 'peer': 0, 'manager': 0.2, 'direct_report': 0.1}
EXAMPLE_CASES = {0: 'none', 1: 'bars', 2: 'overall'}
# Per model: the function that builds the report's profile, and the stage name and description in that profile
PROFILES = {
    'skill': (
        skill_profile_with_texts, lambda profile: (profile['skill_stage'], profile['stage_info']['description']),
    ),
    'agency': (agency_profile_with_texts, lambda profile: (profile['agency_stage'], profile['description'])),
}

# The names of the answer types on the editor page
ANSWER_TYPES = {
    'rating': gettext_lazy('Score'),
    'likert': gettext_lazy('Agree / disagree (Likert)'),
    'text': gettext_lazy('Written answer'),
    'single_choice': gettext_lazy('Pick one'),
    'multiple_choice': gettext_lazy('Pick several'),
    'scale': gettext_lazy('Slider'),
}

RATING_COUNTS = range(2, 8)
DID_NOT_OBSERVE_TYPES = ('rating', 'likert')


class EditorError(Exception):
    """A posted value the editor cannot store. Its text is shown to the creator."""


def get_default_labels(questionnaire):
    """The default likert scale and rating labels of a new question, in the questionnaire's source language."""

    with translation.override(questionnaire.source_language):
        likert_scale = [f'{label}' for label in DEFAULT_LIKERT_SCALE]
        rating_labels = {key: f'{label}' for key, label in DEFAULT_RATING_LABELS.items()}

    return likert_scale, rating_labels


def posted_scale_labels(post):
    """The labels of the two ends of a slider the question editor posted, without the empty ones."""

    labels = {key: post.get(f'scale_{key}_label', '').strip() for key in ('min', 'max')}

    return {key: label for key, label in labels.items() if label}


def posted_descriptions(post, question_type, count=len(DEFAULT_RATING_LABELS)):
    """The descriptions of the rating values 1 to count the question editor posted, without the empty ones."""

    if question_type != 'rating' or post.get('rating_descriptions') != 'on':
        return {}

    descriptions = {f'{value}': post.get(f'rating_description_{value}', '').strip() for value in range(1, count + 1)}

    return {key: text for key, text in descriptions.items() if text}


def posted_option_rows(post, prefix, with_weights=False):
    """The answer options the question editor posted, as [(id or None, label, weight), ...].

    Each row posts the id of its option (empty for a new one), its label and, for choice questions, its weight. Rows
    without a label are dropped. An empty weight is no weight: the creator may be between two scores. Raises ValueError
    for a weight that is not a finite number.
    """

    ids = post.getlist(f'{prefix}_option_id')
    labels = post.getlist(f'{prefix}_option_label')
    weights = post.getlist(f'{prefix}_option_weight') if with_weights else [''] * len(labels)
    rows = []

    for posted_id, label, weight in zip(ids, labels, weights):
        if label := label.strip():
            option_id = int(posted_id) if posted_id.isdigit() else None
            weight = float(weight) if weight.strip() else None

            if weight is not None and not isfinite(weight):
                raise ValueError(f'{weight} is not a finite number')

            rows.append((option_id, label, weight))

    return rows


def default_rating_labels(count, defaults):
    """The default labels of a score with count options: all five defaults, else only the two ends."""

    if count == len(defaults):
        return dict(defaults)

    return {'1': defaults['1'], f'{count}': defaults[f'{len(defaults)}']}


def rating_labels(stored, stored_count, posted, count, defaults):
    """The labels of a score after its number of options changed from stored_count to count.

    Labels the creator typed are kept for the values that remain. Default labels that nobody changed follow the new
    number, so a scale of 4 does not show "Agree" on its highest value. The form may post the fields of the old or of
    the new number of options, so the stored labels decide: they are the default, and no posted field (empty ones
    included) differs from them.
    """

    unchanged = all(label == stored.get(key, '') for key, label in posted.items())

    if count != stored_count and unchanged and stored == default_rating_labels(stored_count, defaults):
        return default_rating_labels(count, defaults)

    return {key: label for key, label in posted.items() if label and key.isdigit() and 1 <= int(key) <= count}


def _translation_languages(question, options=True):
    """The codes of the languages with a translated label or description of the question, or of one of its answers."""

    languages = {
        row.language for row in question.translations.all()
        if any(row.labels.values()) or any(row.descriptions.values())
    }

    if options:
        languages.update(
            row.language for option in question.options.all() for row in option.translations.all() if row.label
        )

    return languages


def translated_into(question):
    """The names of the languages that have a translation of the question's labels, descriptions or answers: the
    texts a change of the answer type removes. Uses the prefetched translations."""

    if question.pk is None:
        return []

    return sorted(language_name(language) for language in _translation_languages(question))


def _on_five(value, low, high):
    """value on the report's 1 to 5 scale, as reports.scoring.score_on_five() computes it."""

    return round(1 + (value - low) / (high - low) * 4, 1)


def question_form_values(questionnaire, question):
    """The values the open question shows that its stored fields do not hold as such.

    Each answer type has its fields in the form, also the types the question does not have, so a switch to another
    type and back keeps what was typed. A type the question does not have shows what a new question of that type
    starts with. Gives the rows of a score with what each counts as on the report's 1 to 5 scale, a description field
    for each possible value, the answers of a likert and of a pick question, the slider, the weight per model, the
    lowest and highest score of a slider or a pick several, and the languages of translated labels and descriptions.
    """

    default_likert_scale, default_labels = get_default_labels(questionnaire)
    question_type = question.question_type
    options = question.options_data if question.pk and question_type in OPTION_TYPES else []
    count = len(default_labels)
    labels = default_labels

    if question_type == 'rating':
        # As the reviewer form reads it
        count = rating_option_count(question.config)
        labels = question.labels

    choices = options if question_type in ('single_choice', 'multiple_choice') else []
    scored = bool(question.config.get('scoring_enabled'))
    scale = question.config if question_type == 'scale' else {}
    bounds = score_range({'question_type': question_type, 'question_config': question.config, 'options': options})

    return {
        'rating_rows': [
            {'value': value, 'label': labels.get(f'{value}', ''), 'counts_as': _on_five(value, 1, count)}
            for value in range(1, count + 1)
        ],
        'rating_count': count,
        'descriptions': [
            {'value': value, 'text': question.descriptions.get(f'{value}', '')}
            for value in range(1, RATING_COUNTS[-1] + 1)
        ],
        'likert_options': options if question_type == 'likert' else [
            {'id': '', 'label': f'{label}'} for label in default_likert_scale
        ],
        # A choice without scores shows the position as the score to start from; with scores an answer without one
        # stays empty, so the next save does not give it a score nobody typed
        'choice_options': [
            {**option, 'weight': option['weight'] if option['weight'] is not None or scored else position}
            for position, option in enumerate(choices, 1)
        ] or [{'id': '', 'label': '', 'weight': position} for position in range(1, 4)],
        'scale': {
            'min': scale.get('min', 1), 'max': scale.get('max', 10), 'step': scale.get('step', 1),
            'min_label': question.labels.get('min', '') if scale else '',
            'max_label': question.labels.get('max', '') if scale else '',
        },
        'rating_counts': RATING_COUNTS,
        'weights': [weight_choice(model, _mapping(question.config).get(model, 0)) for model in MODELS],
        'weight_names': WEIGHT_NAMES,
        'range': bounds,
        'label_languages': sorted(
            language_name(language) for language in _translation_languages(question, options=False)
        ) if question.pk else [],
    }


def languages_with_translation(question):
    """The names of the languages that have any translation of the question: its text, labels, descriptions, advice
    or answers. Uses the prefetched translations."""

    if question.pk is None:
        return []

    languages = _translation_languages(question)
    languages.update(
        row.language for row in question.translations.all()
        if row.question_text or any(row.action_items.values())
    )

    return sorted(language_name(language) for language in languages)


def answer_counts(questionnaire):
    """The number of answers per question id, for the questions that have answers."""

    rows = (
        Response.objects.filter(question__section__questionnaire=questionnaire)
        .values('question')
        .annotate(count=Count('id'))
    )

    return {row['question']: row['count'] for row in rows}


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def number_text(value):
    """A weight or a sum of weights as the page writes it: in the active language, with only the decimals it has, so
    an older weight of 0.75 stays 0.75 and 2.0 is 2."""

    value = round(value, 2)
    decimals = next(places for places in (0, 1, 2) if round(value, places) == value)

    return formats.number_format(value, decimal_pos=decimals)


def weight_choice(model, weight):
    """One model's weight of a question for its select: the name of the five weights, or for an older weight outside
    the five a name with its number, which the select shows as one more option."""

    return {
        'model': model,
        **MODEL_TEXTS[model],
        'weight': weight,
        'other': None if weight in WEIGHT_NAMES else _('Counts %(weight)s times') % {'weight': number_text(weight)},
    }


def _mapping(config):
    """The question's weights in the current format, {'skill': 1.5}, without the weights of 0.

    The older format names one model, {'dimension': 'skill', 'weight': 1.5}; a weight of the current format wins.
    """

    stored = config.get('dreyfus_mapping')
    if not isinstance(stored, dict):
        return {}

    mapping = {model: stored[model] for model in MODELS if model in stored}
    if stored.get('dimension') in MODELS and stored['dimension'] not in mapping:
        mapping[stored['dimension']] = stored.get('weight', 1)

    return {model: weight for model, weight in mapping.items() if _is_number(weight) and weight != 0}


def _apply_weight(config, model, weight):
    """Write the weight of the model into the config; a weight of 0 leaves no trace."""

    if model not in MODELS:
        raise EditorError(_('This model does not exist.'))

    if weight not in WEIGHTS:
        raise EditorError(_('This weight is not possible.'))

    mapping = _mapping(config)
    mapping.pop(model, None)

    if weight:
        mapping[model] = weight

    config.pop('dreyfus_mapping', None)

    if mapping:
        config['dreyfus_mapping'] = {model: mapping[model] for model in MODELS if model in mapping}


def _locked(question):
    """The question's row as it is stored now, locked until the end of the transaction. Every write of a config
    changes the stored config, so two requests for one question (a save and a weight) never undo each other."""

    try:
        return Question.objects.select_for_update().get(pk=question.pk)
    except Question.DoesNotExist:
        raise EditorError(_('This question does not exist any more. Reload the page.'))


def set_weight(question, model, weight):
    """Store how much the question counts for the skill or initiative level, on the stored config."""

    with transaction.atomic():
        stored = _locked(question)
        _apply_weight(stored.config, model, weight)
        stored.save(update_fields=['config', 'updated_at'])

    question.config = stored.config


def _questions(questionnaire):
    return Question.objects.filter(section__questionnaire=questionnaire)


def _locked_questions(questionnaire):
    """The questions of the questionnaire, locked until the end of the transaction. Only the question rows: the query
    joins the sections, and a lock on those too (PostgreSQL) could deadlock with a reorder."""

    return _questions(questionnaire).select_for_update(of=('self',))


def clear_model(questionnaire, model):
    """Remove the weights of one model from every question of the questionnaire; the other model stays."""

    # Also refused when no question has a weight, which _apply_weight alone would not notice
    if model not in MODELS:
        raise EditorError(_('This model does not exist.'))

    with transaction.atomic():
        for question in _locked_questions(questionnaire):
            if 'dreyfus_mapping' in question.config:
                _apply_weight(question.config, model, 0)
                question.save(update_fields=['config', 'updated_at'])


def set_did_not_observe(questionnaire, on):
    """Offer "Did not observe" on every score and likert of the questionnaire, or on none."""

    with transaction.atomic():
        for question in _locked_questions(questionnaire).filter(question_type__in=DID_NOT_OBSERVE_TYPES):
            question.config['did_not_observe'] = on
            question.save(update_fields=['config', 'updated_at'])


def did_not_observe_state(questionnaire):
    """'on' or 'off' when all scores and likerts agree, else 'mixed'. Without them 'on', the default of a score."""

    states = {
        question.offers_did_not_observe
        for question in _questions(questionnaire).filter(question_type__in=DID_NOT_OBSERVE_TYPES)
    }

    if len(states) > 1:
        return 'mixed'

    return 'off' if states == {False} else 'on'


def _rating_count(post):
    try:
        count = int(post.get('rating_count', ''))
    except ValueError:
        count = None

    if count not in RATING_COUNTS:
        raise EditorError(_('A score has 2 to 7 options.'))

    return count


def _scale_config(post):
    """The lowest and highest value of a slider (whole numbers) and its step, which can be below 1 (0.5, 0.1)."""

    try:
        config = {key: int(post.get(f'scale_{key}', default)) for key, default in (('min', 1), ('max', 100))}
    except ValueError:
        raise EditorError(_('The lowest and the highest value of a slider must be whole numbers.'))

    if config['min'] >= config['max']:
        raise EditorError(_('The highest value of a slider must be more than its lowest value.'))

    try:
        step = float(post.get('scale_step', 1))
    except ValueError:
        step = 0

    if not isfinite(step) or step <= 0:
        raise EditorError(_('The step of a slider must be a number above 0, such as 1 or 0.5.'))

    if step > config['max'] - config['min']:
        raise EditorError(_('The step of a slider must fit between its lowest and its highest value.'))

    # A whole step stays a whole number, as it was always stored
    config['step'] = int(step) if step == int(step) else round(step, 4)

    return config


def _drop_translations_above(question, count):
    """Remove the translated labels and descriptions of the values above count, and their checksums."""

    def kept(key):
        return not (key.isdigit() and int(key) > count)

    for row in question.translations.all():
        labels = {key: text for key, text in row.labels.items() if kept(key)}
        descriptions = {key: text for key, text in row.descriptions.items() if kept(key)}
        checksums = {
            key: checksum for key, checksum in row.source_checksums.items()
            if not key.startswith(('labels.', 'descriptions.')) or kept(key.split('.', 1)[1])
        }

        if (labels, descriptions, checksums) != (row.labels, row.descriptions, row.source_checksums):
            row.labels, row.descriptions, row.source_checksums = labels, descriptions, checksums
            row.save(update_fields=['labels', 'descriptions', 'source_checksums', 'updated_at'])


@transaction.atomic
def save_question(questionnaire, post, question=None, section=None):
    """Store the posted question: a new one in section when question is None, else the changes to question.

    The config is built anew for the posted type, so the answers and settings of another type are dropped. The weights
    and chart settings stay unless weights are posted. The advice (action items) is never written here: the advice
    dialog stores it with save_advice, and a new question has none.

    A stored question is read again from its locked row: the rules for answered questions, the labels a new number of
    options starts from and the weights all use what is stored now, not the object loaded before. Its topic and place
    are never written, so a save after a drag does not move it back.
    """

    question_text = post.get('question_text', '').strip()
    question_type = post.get('question_type', '')

    if not question_text:
        raise EditorError(_('Write the question.'))

    if question_type not in dict(Question.QUESTION_TYPES):
        raise EditorError(_('Choose an answer type.'))

    stored = _locked(question) if question else None
    # Old answers of another type would be read as numbers, such as the id of an answer option as a score
    answered = stored is not None and stored.responses.exists()

    if answered and question_type in ('rating', 'scale') and question_type != stored.question_type:
        raise EditorError(
            _('Reviewers already answered this question as another type. Add a new question for a score or a slider.')
        )

    default_likert_scale, defaults = get_default_labels(questionnaire)
    stored_config = stored.config if stored else {}
    config = {}
    labels = {}
    descriptions = {}
    option_rows = []

    if question_type == 'rating':
        count = _rating_count(post)
        stored_count = len(defaults)
        stored_labels = defaults

        if stored and stored.question_type == 'rating':
            # As the reviewer form reads it, so a broken max is the five options reviewers see
            stored_count = rating_option_count(stored_config)
            stored_labels = stored.labels

            if count != stored_count and answered:
                raise EditorError(_('Reviewers already answered this question, so its number of options stays.'))

        # Every posted field counts, also an empty one, up to the higher of the two numbers
        fields = {f'{value}': f'rating_label_{value}' for value in range(1, max(count, stored_count) + 1)}
        posted = {key: post[field].strip() for key, field in fields.items() if field in post}

        if question is None and not any(name.startswith('rating_label_') for name in post):
            labels = default_rating_labels(count, defaults)
        else:
            labels = rating_labels(stored_labels, stored_count, posted, count, defaults)

        descriptions = posted_descriptions(post, 'rating', count)
        config = {'min': 1, 'max': count}
    elif question_type == 'likert':
        option_rows = posted_option_rows(post, 'likert')

        # A stored likert would lose its answers and their translations; a new one starts with the default scale
        if not option_rows and question is not None:
            raise EditorError(_('A question of this type needs answers. Add at least two.'))

        option_rows = option_rows or [(None, label, None) for label in default_likert_scale]

        if post.get('reverse_scored') == 'on':
            config['reverse_scored'] = True
    elif question_type in ('single_choice', 'multiple_choice'):
        # Weights only count with scoring enabled
        enable_scoring = post.get('enable_scoring') == 'on'

        try:
            option_rows = posted_option_rows(post, 'choice', with_weights=enable_scoring)
        except ValueError:
            raise EditorError(_('A score must be a number.'))

        if enable_scoring:
            config['scoring_enabled'] = True

        if question_type == 'single_choice' and post.get('display_list') != 'on':
            config['display'] = 'dropdown'
    elif question_type == 'scale':
        config = _scale_config(post)
        labels = posted_scale_labels(post)

    if question_type in DID_NOT_OBSERVE_TYPES:
        config['did_not_observe'] = post.get('did_not_observe') == 'on'

    posted_weights = {}

    for model in MODELS:
        if f'{model}_weight' in post:
            try:
                weight = float(post[f'{model}_weight'])
            except ValueError:
                raise EditorError(_('This weight is not possible.'))

            # Checked now, written on the stored config below
            _apply_weight({}, model, weight)
            posted_weights[model] = weight

    label_length = AnswerOption._meta.get_field('label').max_length

    if any(len(label) > label_length for option_id, label, weight in option_rows):
        raise EditorError(_('This text is too long. Use at most %(count)s characters.') % {'count': label_length})

    if question is None:
        question = Question(section=section)
        order = section.questions.aggregate(Max('order'))['order__max']
        question.order = 0 if order is None else order + 1
    else:
        # Where the question is now, also after a drag since it was loaded
        question.section_id, question.order = stored.section_id, stored.order

    # The weights and chart settings of the stored row: a weight set by itself (set_weight) after this question was
    # loaded is kept
    for key in ('dreyfus_mapping', 'chart_weight', 'exclude_from_charts'):
        if key in stored_config:
            config[key] = stored_config[key]

    for model, weight in posted_weights.items():
        _apply_weight(config, model, weight)

    question.question_text = question_text
    question.question_type = question_type
    question.required = post.get('required') == 'on'
    question.config = config
    question.labels = labels
    question.descriptions = descriptions

    if stored:
        question.save(update_fields=[
            'question_text', 'question_type', 'required', 'config', 'labels', 'descriptions', 'updated_at',
        ])
    else:
        question.save()

    save_options(question, option_rows)

    if question_type == 'rating':
        _drop_translations_above(question, config['max'])

    return question


ADVICE_LENGTH = 500
def _stored_items(question):
    """The stored advice items of the question that are dicts; older or imported data may hold anything."""

    items = question.action_items if isinstance(question.action_items, list) else []

    return [item for item in items if isinstance(item, dict)]


def _advice_items(question):
    """The stored advice items of the question that have a text."""

    return [item for item in _stored_items(question) if isinstance(item.get('text'), str) and item['text']]


def _item_stages(item):
    """The stages 1 to 5 an advice item is for; empty for every stage."""

    stages = advice_stages_of(item)

    return [stage for stage in DREYFUS_STAGES if stage in stages]


def advice_threshold(question, advice_type='development'):
    """The one number of the advice dialog: the highest threshold of the stored advice, so no advice that showed
    before stops showing; 3 without advice. A threshold that is not a number counts as 3."""

    return max(
        (
            advice_threshold_of(item)
            for item in _advice_items(question)
            if item.get('type', 'development') == advice_type
        ),
        default=(
            4.0 if advice_type == 'strength'
            else DEFAULT_ADVICE_THRESHOLD
        ),
    )


def advice_rows(question, advice_type='development'):
    """The six rows of the advice dialog: "Every stage", then the five skill stages, each with its lines.

    An older item for several stages shows in the row of each of them, with its key; the next save stores one line
    per row. An item that names only stages outside 1 to 5 never applied, so it shows nowhere.
    """

    rows = [{'stage': None, 'name': _('Every stage'), 'description': '', 'lines': []}]
    rows += [
        {'stage': stage, 'name': info['name'], 'description': info['short_description'], 'lines': []}
        for stage, info in DREYFUS_STAGES.items()
    ]

    for item in _advice_items(question):
        if item.get('type', 'development') != advice_type:
            continue

        stages = _item_stages(item)

        if advice_stages_of(item) and not stages:
            continue

        for stage in stages or [None]:
            rows[stage or 0]['lines'].append({'key': item.get('key', ''), 'text': item['text']})

    return rows


def _posted_advice(post, known_keys):
    """The advice lines the dialog posted as advice[<i>][text|key|stage], in the order of the rows and, inside a row,
    of i. Lines without a text are dropped. A key is kept only when the question has it and no earlier line took it.
    """

    # Only ASCII digits, and few: isdigit() also takes "²", which int() refuses, as it refuses a very long number
    indices = {match[1] for name in post if (match := re.fullmatch(r'advice\[([0-9]{1,4})\]\[text\]', name))}
    stages = {f'{stage}' for stage in DREYFUS_STAGES}
    lines = []

    for index in sorted(indices, key=int):
        # One line in the report: a line break typed in the two-row field counts as a space
        text = ' '.join(post.get(f'advice[{index}][text]', '').split())
        stage = post.get(f'advice[{index}][stage]', '').strip()

        if stage and stage not in stages:
            raise EditorError(_('This skill stage does not exist. Reload the page.'))

        if len(text) > ADVICE_LENGTH:
            raise EditorError(_('This text is too long. Use at most %(count)s characters.') % {'count': ADVICE_LENGTH})

        if text:
            lines.append((int(stage) if stage else 0, text, post.get(f'advice[{index}][key]', '').strip()))

    # sorted() keeps the order of the page inside a row
    lines.sort(key=lambda line: line[0])
    items = []
    used = set()

    for stage, text, key in lines:
        item = {'text': text}

        if key in known_keys and key not in used:
            item['key'] = key
            used.add(key)

        if stage:
            item['stages'] = [stage]

        items.append(item)

    return items


def _posted_threshold(post):
    try:
        threshold = float(post.get('threshold', ''))
    except ValueError:
        threshold = None

    if threshold is None or not isfinite(threshold) or not 1 <= threshold <= 5:
        raise EditorError(_('Write a number from 1 to 5.'))

    return threshold


def save_advice(question, post):
    """Save one advice type without deleting the other type."""
    advice_type = post.get('advice_type', 'development')

    if advice_type not in ('development', 'strength'):
        raise EditorError(_('Choose a valid advice type.'))

    threshold = _posted_threshold(post)

    with transaction.atomic():
        stored = _locked(question)

        if not question_scoring(stored).has_score:
            raise EditorError(
                _('Only a question with a score can have advice.')
            )

        if (
            advice_type == 'strength'
            and stored.section.questionnaire.advice_mode != 'balanced'
        ):
            raise EditorError(
                _('Strength-based advice requires Balanced mode.')
            )

        existing = _stored_items(stored)

        def item_type(item):
            return item.get('type', 'development')

        preserved = [
            item for item in existing
            if item_type(item) != advice_type
        ]

        current = [
            item for item in existing
            if item_type(item) == advice_type
        ]

        known_keys = {
            item['key']
            for item in current
            if isinstance(item.get('key'), str) and item['key']
        }

        items = _posted_advice(post, known_keys)

        for item in items:
            item['threshold'] = threshold

            if advice_type == 'strength':
                item['type'] = 'strength'

        items = add_action_item_keys(items)

        stored.action_items = preserved + items
        stored.save(
            update_fields=['action_items', 'updated_at']
        )

        question.action_items = stored.action_items

        return stored


def advice_for(question, stage, score):
    """The advice texts a person at this stage with this score on the 1 to 5 scale gets for the question, in the
    stored order, by the rule of the report."""

    return [
        item['text']
        for item in _advice_items(question)
        if item.get('type', 'development') == 'development'
        and advice_applies(item, score, stage)
    ]


def example_score(question):
    """The example score of a question in the editor's report preview.

    It depends on the question id alone, so the numbers do not change while the creator types.
    """

    return round(random.Random(question.id).uniform(3.0, 4.6), 1)


def _example_level(model, rows):
    """The level of one model made from rows of {'question', 'score', 'weight', 'weight_text', 'weight_name'}, as the
    report shows it."""

    weight_sum = sum(row['weight'] for row in rows)
    level = stage = low = high = profile = stage_name = description = None

    if rows:
        level = round(sum(row['score'] * row['weight'] for row in rows) / weight_sum, 2)
        stage = _level_to_stage(level)
        low, high = max(1, stage - 0.5), min(5, stage + 0.5)
        # The same profile the sample report builds
        build, texts = PROFILES[model]
        profile = build({f'{model}_level': level, 'stage': stage, 'confidence': 0.85})
        stage_name, description = texts(profile)

    return {
        'model': model,
        'rows': rows,
        'weight_sum': weight_sum,
        'weight_sum_text': number_text(weight_sum),
        'level': level,
        'stage': stage,
        'low': low,
        'high': high,
        'stage_name': stage_name,
        'description': description,
        # For the diagram, which each model draws from its own profile
        'profile': profile,
    }


def report_preview(questionnaire, shown):
    """The example report the editor shows next to the questions: the topics that are a point on the radar, the
    example scores of the chart, and how each level that is on is made from the questions that count.

    A model is on when it is in shown (ticked in this visit) or a question has a weight for it, in either format. Uses the prefetched
    sections, questions and options.
    """

    on = set(shown)
    rows = {model: [] for model in MODELS}
    topics = []
    section_scores = {}

    for section in questionnaire.sections.all():
        questions = list(section.questions.all())
        radar_scores = []

        for question in questions:
            scoring = question_scoring(question)

            if scoring.in_radar:
                radar_scores.append(example_score(question))

            # A weight turns its model on, in both formats, also on a question that cannot count
            mapping = _mapping(question.config) if isinstance(question.config, dict) else {}
            on.update(mapping)

            if scoring.nonzero:
                for model, weight in mapping.items():
                    rows[model].append({
                        'question': question, 'score': example_score(question), 'weight': weight,
                        'weight_text': number_text(weight),
                        # An older weight outside the five gets a name with its number
                        'weight_name': WEIGHT_NAMES.get(weight) or weight_choice(model, weight)['other'],
                    })

        topics.append({
            'id': section.id,
            'title': section.title,
            'questions': len(questions),
            'counting': len(radar_scores),
            'point': bool(radar_scores),
        })

        if radar_scores:
            mean = sum(radar_scores) / len(radar_scores)
            section_scores[section.title] = {
                group.code: round(min(5, max(1, mean + EXAMPLE_GROUP_SHIFTS.get(group.code, 0))), 2)
                for group in groups_for()
            }

    axes = radar_axes(section_scores)
    case = EXAMPLE_CASES.get(len(section_scores), 'radar')

    # Two points without a radar: a topic is titled like the added point, so the report draws bars
    if axes is None and section_scores:
        case = 'bars'

    # Like the report, the chart is keyed by title, so two topics with one title are one point
    return {
        'topics': topics,
        'case': case,
        'chart': {'section_scores': section_scores},
        'radar_axes': axes,
        'levels': [_example_level(model, rows[model]) for model in MODELS if model in on],
    }


def _text(value, field, required_message):
    """The posted text for a model field, stripped; refused when it is required and empty, or too long."""

    text = (value or '').strip()

    if required_message and not text:
        raise EditorError(required_message)

    if field.max_length and len(text) > field.max_length:
        raise EditorError(_('This text is too long. Use at most %(count)s characters.') % {'count': field.max_length})

    return text


def save_info(questionnaire, post):
    """Store the name, description, original language and default flag the settings of the editor posted."""

    source_language = post.get('source_language', '')

    if not is_language(source_language):
        raise EditorError(_('Choose a language.'))

    # The original language cannot also have a translation
    if source_language != questionnaire.source_language and has_translation(questionnaire, source_language):
        raise EditorError(
            _('This questionnaire is already translated into %(language)s. Empty that translation first to make '
              '%(language)s its original language.') % {'language': language_name(source_language)}
        )

    questionnaire.name = _text(post.get('name'), Questionnaire._meta.get_field('name'), _('Write a name.'))
    questionnaire.description = post.get('description', '').strip()
    questionnaire.source_language = source_language
    questionnaire.is_default = bool(post.get('is_default'))

    advice_mode = post.get('advice_mode', questionnaire.advice_mode)

    if advice_mode not in ('standard', 'balanced'):
        raise EditorError(_('Choose a valid advice mode.'))

    questionnaire.advice_mode = advice_mode
    questionnaire.save()


def add_section(questionnaire):
    """Add a topic at the end of the questionnaire, titled "New topic" in the questionnaire's original language."""

    order = questionnaire.sections.aggregate(Max('order'))['order__max']

    with translation.override(questionnaire.source_language):
        title = _('New topic')

    return QuestionSection.objects.create(
        questionnaire=questionnaire, title=title, order=0 if order is None else order + 1,
    )


def save_section(section, title, description):
    """Store the title and description of a topic; a topic needs a title."""

    section.title = _text(title, QuestionSection._meta.get_field('title'), _('A topic needs a title.'))
    section.description = (description or '').strip()
    section.save(update_fields=['title', 'description', 'updated_at'])


def load_for_editor(questionnaire):
    """The questionnaire loaded anew, with its sections, questions, options and their translations prefetched."""

    return Questionnaire.objects.prefetch_related(*Questionnaire.translation_lookups()).get(pk=questionnaire.pk)


def editor_context(questionnaire, shown, topic=None):
    """The context of the editor page and of each of its slots.

    questionnaire comes from load_for_editor(). shown holds the report models ticked in this visit. topic is the id of
    the section the reviewer tab shows, by default the first. Each section gets its entry of the report preview's
    topics and the number of answers to its questions, each question its Scoring and its number of answers. The card
    "The report" gets each model of MODELS and the table of the questions with a score. The language states and the
    state of "Did not observe" are computed only when a slot shows them.
    """

    preview = report_preview(questionnaire, shown)
    topics = {entry['id']: entry for entry in preview['topics']}
    answers = answer_counts(questionnaire)
    sections = list(questionnaire.sections.all())
    levels = {level['model']: level for level in preview['levels']}
    weighted = dict.fromkeys(MODELS, 0)
    # The models with a weight on any question, also on one without a score (older data)
    mapped = set()
    weight_table = []

    for section in sections:
        section.editor_topic = topics[section.id]
        section.answer_count = 0
        scored = []

        for question in section.questions.all():
            question.scoring = question_scoring(question)
            question.answer_count = answers.get(question.id, 0)
            section.answer_count += question.answer_count
            mapping = _mapping(question.config) if isinstance(question.config, dict) else {}
            mapped.update(mapping)

            if question.scoring.has_score:
                # The questions the table shows as counting; unticking asks about these
                for model in mapping:
                    weighted[model] += 1

                scored.append({
                    'question': question,
                    'weights': [weight_choice(model, mapping.get(model, 0)) for model in levels],
                })

        if scored:
            weight_table.append({'title': section.title, 'questions': scored})

    reviewer_section = next((section for section in sections if f'{section.id}' == f'{topic}'), None)

    return {
        'questionnaire': questionnaire,
        'sections': sections,
        'preview': preview,
        'models_on': list(levels),
        # Per model: its texts, whether it is on, how many questions have a weight for it, its example level, and what
        # unticking it does: ask, then remove its weights (a question with a score counts); remove them without asking
        # (only questions without a score have one, which never counted); or only take it off the card (no weight)
        'report_models': [
            {
                'model': model, **MODEL_TEXTS[model], 'weighted': weighted[model], 'level': levels.get(model),
                'untick': 'ask' if weighted[model] else 'clear' if model in mapped else 'refresh',
            }
            for model in MODELS
        ],
        # The questions with a score, per topic, with their weight for each model that is on
        'weight_table': weight_table,
        'weight_names': WEIGHT_NAMES,
        'answer_types': ANSWER_TYPES,
        'reviewer_section': reviewer_section or (sections[0] if sections else None),
        'source_language_name': language_name(questionnaire.source_language),
        'language_states': partial(get_language_states, questionnaire),
        'did_not_observe': partial(did_not_observe_state, questionnaire),
        'chart': {'data': preview['chart'], 'axes': preview['radar_axes']},
    }
