def line_chart(points):
    """Lay out the reader's scores in an SVG with viewBox ``0 0 960 240``."""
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
    }
    for series in ('others', 'self'):
        dots = [
            {
                'x': column['x'],
                'y': round(200.0 - 45 * (min(5, max(1, point[series])) - 1), 10),
                'value': point[series],
                'date': point['date'],
            }
            for column, point in zip(columns, points)
            if point[series] is not None
        ]
        chart[series] = {
            'line': ' '.join(f"{dot['x']:g},{dot['y']}" for dot in dots) if len(dots) > 1 else '',
            'dots': dots,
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
