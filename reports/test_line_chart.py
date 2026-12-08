from datetime import datetime, timezone

from django.test import SimpleTestCase

from .line_chart import line_chart, sparkline


class LineChartTests(SimpleTestCase):
    def points(self, others, self_values=None):
        if self_values is None:
            self_values = [None] * len(others)
        return [
            {
                'date': datetime(2026, index + 1, 1, tzinfo=timezone.utc),
                'others': other,
                'self': self_value,
            }
            for index, (other, self_value) in enumerate(zip(others, self_values))
        ]

    def test_the_scale_runs_from_one_to_five(self):
        chart = line_chart(self.points([1.0, 5.0, 3.0]))

        self.assertEqual([dot['y'] for dot in chart['others']['dots']], [200.0, 20.0, 110.0])
        self.assertEqual(chart['grid'], [
            {'y': 200.0, 'label': '1'},
            {'y': 155.0, 'label': '2'},
            {'y': 110.0, 'label': '3'},
            {'y': 65.0, 'label': '4'},
            {'y': 20.0, 'label': '5'},
        ])

    def test_out_of_scale_scores_keep_their_values_and_put_dots_on_the_scale(self):
        chart = line_chart(self.points([7.9, 0.4], [0.4, 7.9]))

        self.assertEqual([dot['y'] for dot in chart['others']['dots']], [20.0, 200.0])
        self.assertEqual([dot['value'] for dot in chart['others']['dots']], [7.9, 0.4])
        self.assertEqual([dot['y'] for dot in chart['self']['dots']], [200.0, 20.0])
        self.assertEqual([dot['value'] for dot in chart['self']['dots']], [0.4, 7.9])

    def test_four_points_are_spread_evenly(self):
        points = self.points([3.4, 3.6, 3.5, 3.9])
        chart = line_chart(points)

        self.assertEqual([column['x'] for column in chart['columns']], [100.0, 360.0, 620.0, 880.0])
        self.assertEqual([column['date'] for column in chart['columns']], [point['date'] for point in points])
        self.assertEqual(chart['others']['line'], '100,92.0 360,83.0 620,87.5 880,69.5')
        self.assertEqual(chart['others']['dots'][-1], {
            'x': 880.0, 'y': 69.5, 'value': 3.9, 'date': points[-1]['date'],
        })

    def test_one_point_is_in_the_middle_without_a_line(self):
        chart = line_chart(self.points([4.0]))

        self.assertEqual(chart['columns'][0]['x'], 490.0)
        self.assertEqual(chart['others']['dots'][0]['x'], 490.0)
        self.assertEqual(chart['others']['line'], '')
        self.assertEqual(chart['others']['label'], {'x': 504.0, 'y': 69.0, 'value': 4.0})

    def test_a_missing_self_value_has_no_dot(self):
        points = self.points([3.0, 3.2, 3.4], [4.0, None, 4.2])
        chart = line_chart(points)

        self.assertEqual(chart['self']['dots'], [
            {'x': 100.0, 'y': 65.0, 'value': 4.0, 'date': points[0]['date']},
            {'x': 880.0, 'y': 56.0, 'value': 4.2, 'date': points[2]['date']},
        ])
        self.assertEqual(chart['self']['line'], '100,65.0 880,56.0')

    def test_no_self_values_at_all(self):
        chart = line_chart(self.points([3.0, 4.0]))

        self.assertEqual(chart['self'], {'dots': [], 'line': '', 'label': None})

    def test_two_close_labels_move_apart(self):
        for others, self_value in [(4.0, 3.9), (3.9, 4.0)]:
            with self.subTest(others=others, self_value=self_value):
                chart = line_chart(self.points([others], [self_value]))
                labels = sorted(
                    [chart['others']['label'], chart['self']['label']],
                    key=lambda label: label['value'], reverse=True,
                )

                self.assertEqual(labels[0]['y'], 64.25)
                self.assertEqual(labels[1]['y'], 78.25)
                self.assertEqual(labels[1]['y'] - labels[0]['y'], 14.0)
                self.assertEqual(chart['others']['dots'][0]['value'], others)

    def test_missing_others_values_use_the_last_existing_dot_for_the_label(self):
        chart = line_chart(self.points([3.0, None, 4.0, None]))

        self.assertEqual([dot['x'] for dot in chart['others']['dots']], [100.0, 620.0])
        self.assertEqual(chart['others']['line'], '100,110.0 620,65.0')
        self.assertEqual(chart['others']['label'], {'x': 634.0, 'y': 69.0, 'value': 4.0})

    def test_separated_labels_stay_next_to_their_dots(self):
        chart = line_chart(self.points([5.0], [1.0]))

        self.assertEqual(chart['others']['label'], {'x': 504.0, 'y': 24.0, 'value': 5.0})
        self.assertEqual(chart['self']['label'], {'x': 504.0, 'y': 204.0, 'value': 1.0})

    def test_equal_labels_move_apart_equally(self):
        chart = line_chart(self.points([4.0], [4.0]))

        self.assertEqual(sorted([chart['others']['label']['y'], chart['self']['label']['y']]), [62.0, 76.0])
        self.assertEqual(chart['others']['dots'][0]['y'], 65.0)
        self.assertEqual(chart['self']['dots'][0]['y'], 65.0)

    def test_a_group_line_has_dots_only_where_the_group_has_a_value(self):
        groups = [{'label': 'Peers', 'colour': 'green', 'on': False, 'values': [4.0, None, 5.0]},
                  {'label': 'Manager', 'colour': 'amber', 'on': True, 'values': [None, None, 3.0]}]

        chart = line_chart(self.points([3.0, 3.0, 3.0]), groups)

        peers, manager = chart['groups']
        self.assertEqual((peers['label'], peers['colour'], peers['on'], manager['on']), ('Peers', 'green', False, True))
        self.assertEqual(peers['line'], '100,65.0 880,20.0')
        self.assertEqual([dot['value'] for dot in peers['dots']], [4.0, 5.0])
        self.assertEqual(manager['line'], '')
        self.assertEqual([(dot['x'], dot['y']) for dot in manager['dots']], [(880.0, 110.0)])
        self.assertEqual(line_chart(self.points([3.0]))['groups'], [])

    def test_empty_points_have_no_columns_or_series(self):
        chart = line_chart([])

        self.assertEqual(chart['columns'], [])
        self.assertEqual(chart['others'], {'dots': [], 'line': '', 'label': None})
        self.assertEqual(chart['self'], {'dots': [], 'line': '', 'label': None})


class SparklineTests(SimpleTestCase):
    def test_sparkline_is_none_without_values(self):
        self.assertIsNone(sparkline([]))

    def test_sparkline_of_one_value_is_a_dot_without_a_line(self):
        self.assertEqual(sparkline([3.6]), {'line': '', 'dot': {'x': 90, 'y': 14}})

    def test_sparkline_matches_the_sketch(self):
        chart = sparkline([3.4, 3.6, 3.5, 3.9])

        self.assertEqual(
            [tuple(map(float, point.split(','))) for point in chart['line'].split()],
            [(6, 18), (34, 14.8), (62, 16.4), (90, 10)],
        )
        self.assertEqual(chart['dot'], {'x': 90, 'y': 10})

    def test_the_same_change_is_the_same_rise_in_two_rows(self):
        rises = []
        for values in ([3.4, 3.9], [2.0, 2.5]):
            chart = sparkline(values)
            first, last = [float(point.split(',')[1]) for point in chart['line'].split()]
            rises.append(first - last)

        self.assertEqual(rises, [8.0, 8.0])

    def test_points_far_apart_stay_inside_the_cell(self):
        chart = sparkline([1.0, 5.0, 3.0])
        heights = [float(point.split(',')[1]) for point in chart['line'].split()]

        self.assertTrue(all(4 <= height <= 24 for height in heights))
        self.assertEqual(heights, [24, 4, 14])
        self.assertEqual(chart['dot'], {'x': 90, 'y': 14})

    def test_equal_values_make_a_flat_line_in_the_middle(self):
        chart = sparkline([3.6, 3.6, 3.6])

        self.assertEqual(
            [tuple(map(float, point.split(','))) for point in chart['line'].split()],
            [(6, 14), (48, 14), (90, 14)],
        )
        self.assertEqual(chart['dot'], {'x': 90, 'y': 14})

    def test_coordinates_are_rounded_to_one_decimal(self):
        chart = sparkline([3.333, 3.5, 3.5, 3.5, 3.5, 3.666])

        self.assertEqual(
            [tuple(map(float, point.split(','))) for point in chart['line'].split()],
            [(6, 16.7), (22.8, 14), (39.6, 14), (56.4, 14), (73.2, 14), (90, 11.3)],
        )
        self.assertEqual(chart['dot'], {'x': 90, 'y': 11.3})
