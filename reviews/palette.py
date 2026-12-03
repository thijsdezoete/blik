"""The group colours shared by the web and PDF reports."""

PALETTE: dict[str, dict] = {
    'green': {'light': '#10b981', 'dark': '#10b981', 'ink': '#059669'},
    'amber': {'light': '#f59e0b', 'dark': '#fbbf24', 'ink': '#d97706'},
    'blue': {'light': '#3b82f6', 'dark': '#60a5fa', 'ink': '#2563eb'},
    'berry': {'light': '#892357', 'dark': '#a75a73', 'ink': '#892357'},
    'olive': {'light': '#938632', 'dark': '#75751f', 'ink': '#81762c'},
    'purple': {'light': '#9c20b5', 'dark': '#d5b5fd', 'ink': '#9c20b5'},
    'brown': {'light': '#834e02', 'dark': '#cd7e3f', 'ink': '#834e02'},
    'sky': {'light': '#5cb5df', 'dark': '#137aa2', 'ink': '#3f7b98'},
}
SELF_INK, NEUTRAL_INK = '#111827', '#6b7280'


def ink(key) -> str:
    return PALETTE[key]['ink'] if key in PALETTE else NEUTRAL_INK


def light(key) -> str:
    return PALETTE[key]['light'] if key in PALETTE else NEUTRAL_INK
