"""Level cards and questionnaire advice from the reader's version of a report."""

from .dreyfus_service import AGENCY_STAGES, DREYFUS_STAGES


def _card(profile, dimension, stages):
    if not profile:
        return None

    stage = profile.get('stage')
    level = profile.get(f'{dimension}_level')
    if (not isinstance(stage, (int, float)) or isinstance(stage, bool) or stage not in stages
            or not isinstance(level, (int, float)) or isinstance(level, bool)):
        return None

    if dimension == 'skill':
        texts = profile.get('stage_info') or {}
        focus = texts.get('development_focus') or []
    else:
        texts = profile
        focus = (texts.get('next_steps') or {}).get('requirements') or []

    next_stage = texts.get('next_stage')
    return {
        'steps': [
            {'name': str(info['name']), 'reached': number < stage, 'now': number == stage}
            for number, info in stages.items()
        ],
        'name': profile.get(f'{dimension}_stage', ''),
        'level': float(level),
        'description': texts.get('description', ''),
        'next': next_stage,
        'focus': list(focus) if next_stage is not None else [],
    }


def level_cards(display_data):
    """
    The level cards and the Advice of the person's page, from the reader's version of a report.
    None when that version has no skill card and no agency card.
    """

    insights = display_data.get('insights') or {}
    skill = _card(insights.get('skill_profile'), 'skill', DREYFUS_STAGES)
    agency = _card(insights.get('agency_profile'), 'agency', AGENCY_STAGES)
    if skill is None and agency is None:
        return None

    quadrant = insights.get('dreyfus_quadrant') or {}
    plan = insights.get('development_plan') or {}
    return {
        'skill': skill,
        'agency': agency,
        'matrix': {'name': quadrant['name'], 'description': quadrant.get('description', '')}
                  if quadrant.get('name') else None,
        'advice': [item['text'] for item in plan.get('action_items') or []],
        'strength_advice': [
            item['text'] for item in plan.get('strength_items') or []
        ],
    }
