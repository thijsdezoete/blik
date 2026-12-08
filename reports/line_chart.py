def line_chart(points, groups=()):
    """
    Lay out the reader's scores in an SVG with viewBox ``0 0 960 240``.
    groups: groups_over_time(...), one line per reviewer group with a value per point.
    """
    columns = [
        {
            'x': 490.0 if len(points) == 1 else 100.0 + index * 780.0 / (len(points) - 1),
            'date': point['date'],
        }
        for index, point in enumerate(points)
    ]
    chart = {
        'grid': [{'y': 200.0 - 45 * (score - 1), 'label': str(score)} for score in range(1, 6)],
        'columns': columns,
        'groups': [
            {'label': group['label'], 'colour': group['colour'], 'on': group['on'], **_line(columns, group['values'])}
            for group in groups
        ],
    }
    for series in ('others', 'self'):
        line = _line(columns, [point[series] for point in points])
        dots = line['dots']
        chart[series] = {
            **line,
            'label': {
                'x': dots[-1]['x'] + 14,
                'y': dots[-1]['y'] + 4,
                'value': dots[-1]['value'],
            } if dots else None,
        }

    labels = [chart[series]['label'] for series in ('others', 'self')]
    if all(label is not None for label in labels):
        upper, lower = sorted(labels, key=lambda label: label['y'])
        gap = lower['y'] - upper['y']
        if gap < 14:
            offset = (14 - gap) / 2
            upper['y'] -= offset
            lower['y'] += offset

    return chart


def _line(columns, values):
    """The dots of the values that exist, and the polyline through them."""
    dots = [
        {
            'x': column['x'],
            'y': round(200.0 - 45 * (min(5, max(1, value)) - 1), 10),
            'value': value,
            'date': column['date'],
        }
        for column, value in zip(columns, values)
        if value is not None
    ]
    return {
        'line': ' '.join(f"{dot['x']:g},{dot['y']}" for dot in dots) if len(dots) > 1 else '',
        'dots': dots,
    }


def sparkline(values):
    """Lay out the scores of a row, oldest first, in an SVG with viewBox ``0 0 96 28``."""
    if not values:
        return None

    low, high = min(values), max(values)
    middle = (low + high) / 2
    step = 20 / (high - low) if (high - low) * 16 > 20 else 16
    dots = [
        {
            'x': round(90.0 if len(values) == 1 else 6 + index * 84 / (len(values) - 1), 1),
            'y': round(14 - (value - middle) * step, 1),
        }
        for index, value in enumerate(values)
    ]
    return {
        'line': ' '.join(f"{dot['x']:g},{dot['y']:g}" for dot in dots) if len(dots) > 1 else '',
        'dot': dots[-1],
    }
