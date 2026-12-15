import datetime as dt
import unittest
import xml.etree.ElementTree as ET

import activity


class ActivityTests(unittest.TestCase):
    def test_calendar_starts_in_january_and_excludes_future_cells(self):
        days = activity.validate([
            {"date": "2025-12-31", "level": 4},
            {"date": "2026-01-01", "level": 1},
            {"date": "2026-01-02", "level": 2},
            {"date": "2026-01-03", "level": 0},
        ], dt.date(2026, 1, 2))
        self.assertEqual([day["date"] for day in days], ["2026-01-01", "2026-01-02"])
        svg = ET.fromstring(activity.render(days, "dark"))
        self.assertIn("JAN", [node.text for node in svg.findall("{*}text")])
        self.assertEqual(len(svg.findall(".//{*}rect[@data-date]")), 2)

    def test_missing_public_day_does_not_pass_validation(self):
        with self.assertRaisesRegex(RuntimeError, "missing 2026-01-02"):
            activity.validate([{"date": "2026-01-01", "level": 0}], dt.date(2026, 1, 2))

    def test_every_route_enters_and_leaves_the_grid(self):
        for width in (1, 2, 52):
            targets = {(0, 0), (0, 6), (width - 1, 1), (width - 1, 4)}
            inside = lambda cell: 0 <= cell[0] < width and 0 <= cell[1] < 7
            for variant in range(activity.SNAKE_VARIANTS):
                with self.subTest(width=width, variant=variant):
                    path = activity.route(targets, width, variant)
                    self.assertFalse(inside(path[0]))
                    self.assertTrue(inside(path[1]))
                    self.assertTrue(targets.issubset(path))
                    self.assertTrue(all(not inside(cell) for cell in path[-activity.MAX_SNAKE_SEGMENTS:]))
                    for previous, current, following in zip(path, path[1:], path[2:]):
                        self.assertNotEqual(previous, following)
                        self.assertEqual(sum(abs(a - b) for a, b in zip(current, following)), 1)

    def test_landing_positions_stack_without_overlap(self):
        stack = activity.landing_positions([(0, 2), (0, 6), (0, 4), (1, 3)])
        self.assertEqual(stack[(0, 6)], activity.FLOOR_Y - activity.CELL / 2)
        self.assertEqual(stack[(0, 6)] - stack[(0, 4)], activity.CELL + 1)
        self.assertEqual(stack[(0, 4)] - stack[(0, 2)], activity.CELL + 1)

    def test_dense_route_only_extends_the_snake_phase(self):
        short = activity.AnimationTiming(20)
        self.assertEqual(short.duration, activity.PERIOD)
        dense = activity.AnimationTiming(500)
        self.assertGreater(dense.duration, short.duration)
        for index in range(2, 500):
            begin = dense.at(activity.snake_time(index - 1, 500))
            end = dense.at(activity.snake_time(index, 500))
            self.assertAlmostEqual(end - begin, activity.MIN_SNAKE_STEP)
        self.assertAlmostEqual(dense.at(33) - dense.at(27), 6)

    def test_sparse_activity_uses_all_three_particle_patterns(self):
        days = activity.validate([{"date": "2026-01-01", "level": 3}], dt.date(2026, 1, 1))
        svg = ET.fromstring(activity.render(days, "light"))
        particles = svg.findall(".//{*}circle[@class='particle']")
        self.assertEqual(len(particles), 10)
        self.assertEqual({particle.attrib['style'].split('--path:')[1] for particle in particles},
                         set(activity.PARTICLE_PATTERNS))

    def test_tiled_calendar_uses_the_exact_profile_tooltip_count(self):
        raw = '''<td class="ContributionCalendar-day" id="day1" data-date="2026-01-01" data-level="4"></td>
            <td class="ContributionCalendar-day" id="day2" data-date="2026-01-02" data-level="0"></td>
            <tool-tip for="day2">No contributions on January 2nd.</tool-tip>
            <tool-tip for="day1"><b>1,024</b> contributions on January 1st.</tool-tip>'''
        days = activity.validate(activity.parse_public_html(raw), dt.date(2026, 1, 2))
        markup, panels = activity.render_tiled_year(days, "malirty", 0, current=True)
        self.assertIn('title="1 January 2026 · 1,024 contributions"', markup)
        self.assertIn('title="2 January 2026 · 0 contributions"', markup)
        self.assertIn('<details name="profile-activity-year" open>', markup)
        self.assertIn("activity-2026-tiles.svg#svgView(viewBox(47,133,13,19))", markup)
        svg = ET.fromstring(panels["activity-2026-tiles.svg"])
        self.assertIsNotNone(svg.find('.//{*}mask[@id="eaten"]'))

    def test_missing_day_count_is_not_replaced_by_its_intensity(self):
        days = activity.validate([{"date": "2026-01-01", "level": 3}], dt.date(2026, 1, 1))
        with self.assertRaisesRegex(RuntimeError, "valid count for 2026-01-01"):
            activity.render_tiled_year(days, "malirty", 0, current=True)

    def test_readme_regeneration_preserves_text_outside_the_calendar(self):
        text = f"intro\n{activity.README_START}\nold\n{activity.README_END}\nend\n"
        result = activity.updated_readme(text, ["new"])
        self.assertEqual(result, f"intro\n{activity.README_START}\n\nnew\n\n{activity.README_END}\nend\n")


if __name__ == "__main__":
    unittest.main()
