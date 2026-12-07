import math
import unittest
from threading import Event

from distribution import calculate_overlap_surface
from records import Measurement, Point


class DuplicationTests(unittest.TestCase):
    def test_decimal_longitudes_keep_a_local_survey_local(self):
        points = {1: Point("A", 47.8912, 106.852923), 2: Point("B", 47.95033, 107.025786)}
        readings = [Measurement(1, "2026-12-01", "As", "3"),
                    Measurement(2, "2026-12-01", "As", "12")]
        surface = calculate_overlap_surface(points, readings, Event())
        self.assertLess(surface.east - surface.west, 0.25)
        self.assertLess(surface.north - surface.south, 0.1)
        self.assertLess(surface.west, points[1].longitude)
        self.assertGreater(surface.east, points[2].longitude)

    def test_opposing_elements_are_equally_weighted_across_units_and_dates(self):
        points = {1: Point("West", 45, 99), 2: Point("East", 45, 100)}
        readings = [Measurement(1, "2026-01-01", "As", "1"),
                    Measurement(2, "2026-01-01", "As", "2"),
                    Measurement(1, "2026-01-02", "Cr", "2000"),
                    Measurement(2, "2026-01-02", "Cr", "1000")]
        surface = calculate_overlap_surface(points, readings, Event())
        self.assertEqual(surface.engine, "2 normalized IDW layers")
        scores = [score for row in surface.rows for score in row if math.isfinite(score)]
        self.assertTrue(scores)
        self.assertAlmostEqual(min(scores), 0.5)
        self.assertAlmostEqual(max(scores), 0.5)

    def test_matching_high_values_form_one_hotspot_across_the_antimeridian(self):
        points = {1: Point("West", 45, 179.8), 2: Point("East", 45, -179.8)}
        readings = [Measurement(point, "2026-01-01", name, str(value))
                    for name, values in (("As", (1, 10)), ("Cr", (200, 500)))
                    for point, value in enumerate(values, 1)]
        surface = calculate_overlap_surface(points, readings, Event())
        self.assertLess(surface.east - surface.west, 1)
        row = surface.rows[len(surface.rows) // 2]
        self.assertLess(row[len(row) // 8], 0.1)
        self.assertGreater(row[len(row) * 7 // 8], 0.9)

    def test_distant_groups_leave_unsampled_areas_transparent(self):
        points = {1: Point("A", 45, 90), 2: Point("B", 45, 91),
                  3: Point("C", 45, 100), 4: Point("D", 45, 101)}
        readings = [Measurement(point, day, "As", str(point))
                    for day, point_ids in (("2026-01-01", (1, 2)), ("2026-01-02", (3, 4)))
                    for point in point_ids]
        surface = calculate_overlap_surface(points, readings, Event())
        row = surface.rows[len(surface.rows) // 2]
        self.assertTrue(math.isnan(row[len(row) // 2]))
        self.assertLessEqual(max(score for score in row if math.isfinite(score)), 0.5)
