from django.template import Context, Template
from django.test import SimpleTestCase

from reviews.palette import NEUTRAL_INK, PALETTE, SELF_INK, ink, light
from reviews.templatetags.group_texts import group_palette_css


class PaletteTests(SimpleTestCase):
    def test_the_palette_values_and_order(self):
        self.assertEqual(list(PALETTE.items()), [
            ('green', {'light': '#10b981', 'dark': '#10b981', 'ink': '#059669'}),
            ('amber', {'light': '#f59e0b', 'dark': '#fbbf24', 'ink': '#d97706'}),
            ('blue', {'light': '#3b82f6', 'dark': '#60a5fa', 'ink': '#2563eb'}),
            ('berry', {'light': '#892357', 'dark': '#a75a73', 'ink': '#892357'}),
            ('olive', {'light': '#938632', 'dark': '#75751f', 'ink': '#81762c'}),
            ('purple', {'light': '#9c20b5', 'dark': '#d5b5fd', 'ink': '#9c20b5'}),
            ('brown', {'light': '#834e02', 'dark': '#cd7e3f', 'ink': '#834e02'}),
            ('sky', {'light': '#5cb5df', 'dark': '#137aa2', 'ink': '#3f7b98'}),
        ])
        for colours in PALETTE.values():
            for value in colours.values():
                self.assertRegex(value, r'^#[0-9a-f]{6}$')
        self.assertEqual(SELF_INK, '#111827')
        self.assertEqual(NEUTRAL_INK, '#6b7280')

    def test_pdf_colours_and_unknown_keys(self):
        self.assertEqual(ink('green'), '#059669')
        self.assertEqual(light('green'), '#10b981')
        self.assertEqual(ink('nope'), NEUTRAL_INK)
        self.assertEqual(light('nope'), NEUTRAL_INK)

    def test_css_defines_each_palette_colour_in_both_themes_and_a_class(self):
        css = str(group_palette_css())
        self.assertTrue(css.startswith('<style>'))
        self.assertTrue(css.endswith('</style>'))
        self.assertEqual(css.count('<style>'), 1)
        for key, colours in PALETTE.items():
            self.assertIn(f':root {{ --group-{key}: {colours["light"]}; '
                          f'--group-{key}-ink: {colours["ink"]}; }}', css)
            self.assertIn(f'[data-theme="dark"] {{ --group-{key}: {colours["dark"]}; '
                          f'--group-{key}-ink: {colours["dark"]}; }}', css)
            self.assertIn(f'.group-{key} {{ --g: var(--group-{key}); '
                          f'--g-ink: var(--group-{key}-ink); }}', css)
        self.assertEqual(Template('{% load group_texts %}{% group_palette_css %}').render(Context()), css)
