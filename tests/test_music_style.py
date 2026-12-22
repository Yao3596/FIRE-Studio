"""Music effect and palette math. No Qt, audio or device operations."""

import colorsys
import sys
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fire100_inspector.music_style import (
    EFFECTS,
    PALETTES,
    WIRELESS_PRESETS,
    MusicStyle,
    effect_levels,
    render_spectrum,
    wireless_mode,
    wireless_notice,
)
from fire100_inspector.music_transport import spectrum_colors
from fire100_inspector.palette import DEFAULT_COLORS, sample_color

FULL = (6,) * 20
SILENCE = (0,) * 20


class StyleTests(unittest.TestCase):
    def test_frozen_and_validated(self):
        style = MusicStyle()
        with self.assertRaises(FrozenInstanceError):
            style.brightness = 3
        for values in (
            {"brightness": 0},
            {"brightness": 6},
            {"brightness": True},
            {"effect": "other"},
            {"palette": "other"},
            {"primary": True},
            {"primary": 0x1000000},
            {"secondary": -1},
            {"wireless_mode": False},
            {"stops": (1,)},
            {"stops": (0xFFFFFF, True)},
            {"stops": (1, 2, 3, 4, 5, 6, 7)},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                replace(style, **values)

    def test_default_gradient_matches_previous_colors(self):
        grid = render_spectrum(FULL)
        for row in range(6):
            for col in range(20):
                original = colorsys.hsv_to_rgb(
                    (45 + col * 8) / 360, 140 / 255, (255 - row * 10) / 255
                )
                self.assertEqual(
                    grid[row][col].to_bytes(3, "big"),
                    bytes(round(v * 255) for v in original),
                )
        self.assertEqual(
            sum(
                sum(x.to_bytes(3, "big")) + i for i, x in spectrum_colors(FULL).items()
            ),
            0xE021,
        )

    def test_every_render_path_preserves_silence(self):
        for effect in EFFECTS:
            for palette in PALETTES:
                for wireless in (False, True):
                    style = MusicStyle(effect=effect, palette=palette)
                    self.assertEqual(
                        render_spectrum(SILENCE, style, wireless=wireless),
                        (SILENCE,) * 6,
                    )
                    self.assertFalse(
                        any(spectrum_colors(SILENCE, style, wireless=wireless).values())
                    )

    def test_mirror_pairs_peaks_and_places_bass_in_the_centre(self):
        levels = (1, 6, 3, 2) + (0,) * 14 + (0, 4)
        half = (6, 3) + (0,) * 7 + (4,)
        self.assertEqual(effect_levels(levels, "mirror"), half[::-1] + half)
        style = MusicStyle(effect="mirror", palette="solid", primary=0x123456)
        grid = render_spectrum(levels, style)
        self.assertEqual(grid[0][9:11], (0x123456, 0x123456))
        self.assertEqual(grid[2][0], grid[2][-1])
        self.assertEqual(grid[1][0], 0)

    def test_pulse_uses_true_peak_even_under_gapped_matrix(self):
        style = MusicStyle(effect="pulse", palette="solid", primary=0xF0C060)
        for peak in range(7):
            levels = (0,) * 19 + (peak,)
            self.assertEqual(effect_levels(levels, "pulse"), (peak,) * 20)
            expected = 0x282010 * peak
            self.assertEqual(set(spectrum_colors(levels, style).values()), {expected})
            self.assertEqual(render_spectrum(levels, style), ((expected,) * 20,) * 6)
        radio = render_spectrum((2,) * 20, style, wireless=True)
        self.assertEqual(radio[:4], (SILENCE,) * 4)
        self.assertIn("等高", wireless_notice(style))

    def test_single_and_dual_colors_brightness_and_rainbow_motion(self):
        solid = MusicStyle(palette="solid", primary=0xFF6432)
        for step in range(1, 6):
            dimmed = replace(solid, brightness=step)
            self.assertEqual(
                set(spectrum_colors(FULL, dimmed).values()), {step * 0x33140A}
            )
        duo = MusicStyle(palette="duo", primary=0xFF0000, secondary=0x0000FF)
        row = render_spectrum(FULL, duo)[0]
        self.assertEqual((row[0], row[-1]), (duo.primary, duo.secondary))
        self.assertEqual(len(set(row)), 20)
        self.assertEqual(spectrum_colors(FULL, duo)[123], duo.secondary)
        rainbow = MusicStyle(palette="rainbow")
        self.assertNotEqual(
            render_spectrum(FULL, rainbow, 0), render_spectrum(FULL, rainbow, 2)
        )
        self.assertEqual(render_spectrum(FULL, rainbow, 2)[0][0], 0x00FF00)

    def test_wireless_ids_and_usb_selection_are_independent(self):
        self.assertEqual(set(WIRELESS_PRESETS), set(range(1, 12)))
        solid = MusicStyle(palette="solid", primary=0x010203, brightness=1)
        for mode in WIRELESS_PRESETS:
            style = replace(solid, wireless_mode=mode)
            self.assertEqual(wireless_mode(style), mode)
            self.assertEqual(wireless_notice(style), "")
            self.assertEqual(render_spectrum(FULL, style), render_spectrum(FULL, solid))
        red = replace(solid, wireless_mode=7)
        self.assertEqual(
            set(spectrum_colors(FULL, red, wireless=True).values()), {0xFF0000}
        )
        forward = render_spectrum(FULL, MusicStyle(wireless_mode=2), wireless=True)
        reverse = render_spectrum(FULL, MusicStyle(wireless_mode=3), wireless=True)
        self.assertEqual(reverse[0], forward[0][::-1])
        cycle = MusicStyle(wireless_mode=5)
        self.assertNotEqual(
            render_spectrum(FULL, cycle, 0, wireless=True),
            render_spectrum(FULL, cycle, 2, wireless=True),
        )

    def test_custom_stops_applied_to_usb_columns_only(self):
        self.assertEqual(MusicStyle(palette="custom").stops, DEFAULT_COLORS)
        source = [0xFF0066, 0x99FF66, 0x550099]
        style = MusicStyle(palette="custom", stops=source, wireless_mode=11)
        source.clear()
        self.assertEqual(style.stops, (0xFF0066, 0x99FF66, 0x550099))
        row = tuple(sample_color(style.stops, col / 19) for col in range(20))
        self.assertEqual(render_spectrum(FULL, style), (row,) * 6)
        leds = spectrum_colors(FULL, style)
        self.assertEqual((leds[1], leds[123]), (style.stops[0], style.stops[-1]))
        self.assertEqual(
            set(spectrum_colors(FULL, style, wireless=True).values()), {0x00FF00}
        )
        self.assertEqual(wireless_mode(replace(style, wireless_mode=None)), 1)

    def test_wireless_only_encodes_known_palette_ids(self):
        for mode, rgb in enumerate(
            (0xFFFFFF, 0xFF0000, 0xFF8000, 0xFFFF00, 0x0000FF, 0x00FF00), 6
        ):
            self.assertEqual(
                wireless_mode(MusicStyle(palette="solid", primary=rgb)), mode
            )
        for style in (
            MusicStyle(palette="solid"),
            MusicStyle(palette="duo"),
            MusicStyle(wireless_mode=100),
            MusicStyle(wireless_mode=-1),
        ):
            self.assertEqual(wireless_mode(style), 1)
            self.assertIn("绿黄红", wireless_notice(style))
        self.assertIn("亮度", wireless_notice(MusicStyle(brightness=1)))
