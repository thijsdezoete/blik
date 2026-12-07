"""The two score cards, using only the report version the reader may see."""
from datetime import date
from statistics import mean

from reviews.groups import groups_for

from .context import report_group_data
from .services import SELF

MAX_REVIEWS = 6


def results_over_time(reviews, questionnaire_id=None):
    """Select a questionnaire and its last six reports from reviews ordered newest first."""
    reported = [review for review in reviews if review['report'] is not None]
    if not reported:
        return None

    questionnaires = {}
    for review in reported:
        questionnaire = review['cycle'].questionnaire
        questionnaires.setdefault(questionnaire.pk, questionnaire)
    questionnaire = next(
        (item for item in questionnaires.values() if str(item.pk) == questionnaire_id),
        reported[0]['cycle'].questionnaire,
    )
    selected = [review for review in reported if review['cycle'].questionnaire.pk == questionnaire.pk]
    selected = list(reversed(selected[:MAX_REVIEWS]))

    points = []
    for review in selected:
        insights = (review['display_data'] or {}).get('insights') or {}
        sentiment = insights.get('overall_sentiment') or {}
        points.append({
            'date': review['cycle'].created_at,
            'others': review['score'],
            'self': sentiment.get('self_avg'),
        })

    titles = dict.fromkeys(title for review in reversed(selected) for title in _section_summary(review))
    comparison = (selected[-1]['display_data'] or {}).get('comparison') or {}
    trends = comparison.get('section_trends') or {}
    sections = [
        {
            'title': title,
            'scores': [_section_score(_section_summary(review).get(title, {})) for review in selected],
            'change': (trends.get(title) or {}).get('change'),
        }
        for title in titles
    ]
    for section in sections:
        if section['change'] is not None:
            section['change'] = round(section['change'], 1)
    changes = [
        {'title': section['title'], 'change': section['change']}
        for section in sections if section['change'] is not None
    ]
    went_up = sorted(
        (item for item in changes if item['change'] > 0),
        key=lambda item: item['change'], reverse=True,
    )[:3]
    went_down = sorted(
        (item for item in changes if item['change'] < 0),
        key=lambda item: item['change'],
    )
    return {
        'questionnaire': questionnaire,
        'questionnaires': list(questionnaires.values()),
        'reviews': selected,
        'points': points,
        'sections': sections,
        'went_up': went_up,
        'went_down': went_down,
        'since': date.fromisoformat(comparison['previous_cycle_date']) if trends else None,
    }


def scores_per_group(review):
    """The newest selected review's section scores, in the cycle's group order."""
    cycle = review['cycle']
    summary = _section_summary(review)
    if not summary:
        return None
    groups = report_group_data(groups_for(cycle))
    known = {group['code'] for group in groups}
    codes = dict.fromkeys(code for scores in summary.values() for code in scores)
    groups.extend(
        {'code': code, 'label': code, 'colour': 'none'}
        for code in codes if code not in known
    )
    rows = []
    for group in groups:
        code = group['code']
        if not any(code in scores for scores in summary.values()):
            continue
        hidden = next(
            (scores[code] for scores in summary.values()
             if isinstance(scores.get(code), dict) and scores[code].get('insufficient')),
            None,
        )
        rows.append({
            'label': group['label'],
            'colour': group['colour'],
            'hidden': hidden['message'] if hidden is not None else None,
            'cells': [] if hidden is not None else [_cell(scores.get(code)) for scores in summary.values()],
        })
    return {
        'cycle': cycle,
        'sections': list(summary),
        'rows': rows,
        'all_others': [_cell(_section_score(scores)) for scores in summary.values()],
    }


def _section_summary(review):
    return (review['display_data'] or {}).get('section_summary') or {}


def _section_score(scores):
    values = [value for code, value in scores.items()
              if code != SELF and isinstance(value, (int, float)) and not isinstance(value, bool)]
    return round(mean(values), 2) if values else None


def _cell(score):
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        score = None
    return {'score': score, 'heat': min(100, max(0, round(24 * score - 55))) if score is not None else 0}
