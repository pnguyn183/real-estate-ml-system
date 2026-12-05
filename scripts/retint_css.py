"""Move the legacy CSS onto the restrained HomeNest palette.

One-off, repeatable migration used for the 2026-11 UI rework:
- warm orange/brown and navy accents become desaturated moss green, keeping lightness;
- decorative gradients without an image become flat surfaces;
- large corner radii are capped so cards stop looking like soft tiles;
- the hard-coded "Segoe UI" stack becomes the theme font variable.

Run: python scripts/retint_css.py [--check]
"""
from __future__ import annotations

import argparse
import colorsys
import re
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
SKIP = {'theme.css', 'property_map.css'}
MOSS_HUE = 148 / 360
MAX_RADIUS = 10
HEX = re.compile(r'#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?\b')
GRADIENT_DECL = re.compile(r'(background(?:-image)?\s*:\s*)([^;{}]*gradient\([^;{}]*)(;|(?=\}))')
RADIUS = re.compile(r'(border(?:-(?:top|bottom)-(?:left|right))?-radius\s*:\s*)(\d+(?:\.\d+)?)px')
FONT = re.compile(r'"Segoe UI",\s*Arial,\s*sans-serif')


def retint(match):
    rgb, alpha = match.group(1), match.group(2) or ''
    r, g, b = (int(rgb[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    degrees = hue * 360
    warm = 8 <= degrees <= 50 and sat > 0.12
    navy = 195 <= degrees <= 235 and sat > 0.12
    if not (warm or navy):
        return match.group(0)
    if light >= 0.955:
        # Warm near-whites become a quiet ivory instead of a green tint.
        hue, sat = 45 / 360, min(sat, 0.35)
    elif light < 0.30:
        # Dark text and dark panels: near-neutral charcoal with a faint green cast.
        hue, sat = MOSS_HUE, min(sat, 0.12)
    elif light < 0.70 and sat > 0.40:
        # Saturated accents (the old orange, mid navy) become the deep moss primary.
        hue, sat, light = MOSS_HUE, 0.23, light * 0.62
    elif light < 0.70:
        # Muted text stays grey.
        hue, sat = MOSS_HUE, min(sat, 0.08)
    else:
        # Borders and tinted backgrounds: barely tinted.
        hue, sat = MOSS_HUE, min(sat, 0.14)
    r, g, b = colorsys.hls_to_rgb(hue, light, sat)
    return '#' + ''.join(f'{round(c * 255):02x}' for c in (r, g, b)) + alpha


def flatten_gradient(match):
    prefix, value, end = match.groups()
    if 'url(' in value or 'image' in value:
        return match.group(0)
    colors = HEX.findall(value)
    if not colors:
        variables = re.findall(r'var\(--[\w-]+(?:,\s*#[0-9a-fA-F]{6})?\)', value)
        flat = variables[-1] if variables else 'var(--hn-card)'
    else:
        rgb, alpha = colors[-1]
        flat = '#' + rgb + (alpha or '')
    important = ' !important' if '!important' in value else ''
    return f'{prefix}{flat}{important}{end}'


def cap_radius(match):
    value = float(match.group(2))
    if value >= 999 or value <= MAX_RADIUS:
        return match.group(0)
    return f'{match.group(1)}{MAX_RADIUS}px'


def transform(text):
    text = GRADIENT_DECL.sub(flatten_gradient, text)
    text = HEX.sub(retint, text)
    text = RADIUS.sub(cap_radius, text)
    return FONT.sub('var(--hn-font)', text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--check', action='store_true', help='report files that would change')
    args = parser.parse_args(argv)
    changed = []
    for path in sorted(ASSETS.glob('*.css')):
        if path.name in SKIP:
            continue
        original = path.read_text(encoding='utf-8')
        updated = transform(original)
        if updated != original:
            changed.append(path.name)
            if not args.check:
                path.write_text(updated, encoding='utf-8')
    print(('Would change: ' if args.check else 'Changed: ') + (', '.join(changed) or 'nothing'))
    return 1 if args.check and changed else 0


if __name__ == '__main__':
    sys.exit(main())
