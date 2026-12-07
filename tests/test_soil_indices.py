import unittest
from unittest.mock import Mock
from datetime import date

from app import ElementMap
from index_tab import IndexTab
from record_panel import RecordPanel
from records import Element, Measurement, Point
from soil_indices import INDEX_SETTINGS, calculate_indices


class SoilIndexTests(unittest.TestCase):
    day = "2026-06-30"

    def test_index_calculate_sends_all_calculated_metrics_to_idw(self):
        app = Mock(index_overlay=None)
        app.records.active_date = date.fromisoformat(self.day)
        app.records.points = {1: Point("A", 45, 99), 2: Point("B", 46, 100)}
        app.store.load_measurements.return_value = [
            Measurement(point, self.day, metric, "12") for point in (1, 2) for metric in ("As", "Cr")
        ]
        tab = IndexTab.__new__(IndexTab)
        tab.app = app
        tab.kind = "geo"
        tab.references = {"as": 2, "cr": 4}
        tab.fixed = INDEX_SETTINGS["geo"][3]
        tab.sample_fe = {}
        tab.elements = {"as": "As", "cr": "Cr"}
        tab.columns = {"element:as": "As", "element:cr": "Cr"}
        tab.results = {}
        tab.status = Mock()
        tab.tree = Mock()
        tab.tree.get_children.return_value = ()
        tab.calculate()
        self.assertEqual(set(tab.results[1]), {"element:as", "element:cr"})
        app.calculate_index_overlays.assert_called_once_with(tab)

    def test_app_element_can_be_calculated_in_every_index(self):
        readings = [Measurement(1, self.day, "Custom", "12"),
                    Measurement(1, self.day, "V", "400")]
        expected = {
            "contamination": 7,
            "geo": 4,
            "enrichment": (12 / 20000) / (2 / 91550.231189946062),
            "risk": 24,
        }
        for kind, value in expected.items():
            with self.subTest(kind=kind):
                fixed = INDEX_SETTINGS[kind][3]
                results = calculate_indices(kind, readings, self.day, {"custom": 2, "fe": None}, fixed,
                                            sample_fe={"custom": 2})
                self.assertAlmostEqual(results[1]["element:custom"], value)
                self.assertNotIn("element:v", results[1])
                self.assertNotIn("element:fe", results[1])

    def test_enrichment_uses_a_separate_fe_value_for_each_element(self):
        readings = [Measurement(1, self.day, name, "12") for name in ("As", "Cr", "Pb")]
        fixed = INDEX_SETTINGS["enrichment"][3]
        result = calculate_indices("enrichment", readings, self.day, {"as": 2, "cr": 2, "pb": 2}, fixed,
                                   sample_fe={"as": 2, "cr": 4})[1]
        self.assertAlmostEqual(result["element:as"], 2 * result["element:cr"])
        self.assertNotIn("element:pb", result)

    def test_calculation_tabs_use_the_project_elements(self):
        panel = RecordPanel.__new__(RecordPanel)
        panel.elements = {1: Element(1, "As"), 2: Element(1, "EF As"), 3: Element(2, "V")}
        app = ElementMap.__new__(ElementMap)
        app.records = panel
        app.daily_picker = Mock()
        app.daily_picker.get.return_value = ""
        app.average_picker = Mock()
        app.average_picker.get.return_value = ""
        app.index_tabs = [Mock() for _ in range(4)]
        app.refresh_calculate = Mock()
        app.sync_calculation_elements()
        expected = {"as": "As", "ef as": "EF As", "v": "V"}
        self.assertEqual(app.calculation_elements, expected)
        for tab in app.index_tabs:
            tab.sync_elements.assert_called_once_with(expected)

    def test_index_columns_follow_app_element_additions_and_removals(self):
        tab = IndexTab.__new__(IndexTab)
        tab.kind = "geo"
        tab.columns = {}
        tab.elements = {}
        tab.tree = Mock()
        tab.metric = Mock()
        tab.metric.get.return_value = ""
        tab.metric_picker = Mock()
        tab.sync_elements({"as": "As", "custom": "Custom"})
        tab.tree.configure.assert_called_with(columns=("point", "element:as", "element:custom"))
        tab.sync_elements({"custom": "Custom"})
        tab.tree.configure.assert_called_with(columns=("point", "element:custom"))
