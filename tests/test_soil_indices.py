import unittest
from unittest.mock import Mock
from datetime import date

from app import ElementMap
from index_tab import IndexTab
from record_panel import RecordPanel
from records import Element, Measurement
from soil_indices import INDEX_SETTINGS, calculate_indices


class SoilIndexTests(unittest.TestCase):
    day = "2026-06-30"

    def test_index_dropdown_only_looks_for_a_cached_overlay(self):
        app = ElementMap.__new__(ElementMap)
        app.records = Mock(active_date=date.fromisoformat(self.day))
        app.show_cached_distribution = Mock(return_value=False)
        app.draw_index = Mock()
        tab = IndexTab.__new__(IndexTab)
        tab.app = app
        tab.day = None
        tab.columns = {"element:cf": "CF"}
        tab.references = {}
        tab.metric = Mock()
        tab.metric.get.return_value = "CF"
        tab.status = Mock()
        tab.calculate = Mock()
        tab.show_selected()
        app.show_cached_distribution.assert_called_once_with((tab, "element:cf"))
        tab.calculate.assert_not_called()
        app.draw_index.assert_not_called()
        self.assertIn("No saved IDW for CF", tab.status.set.call_args.args[0])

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

    def test_calculation_tabs_use_only_the_elements_in_the_visible_list(self):
        panel = RecordPanel.__new__(RecordPanel)
        panel.elements = {1: Element(1, "As"), 2: Element(1, "EF As"), 3: Element(2, "V")}
        panel.element_id = 1
        panel.element_list = Mock()
        panel.element_list.tree.get_children.return_value = ("1",)
        app = ElementMap.__new__(ElementMap)
        app.records = panel
        app.calculation_elements = {}
        app.daily_picker = Mock()
        app.average_picker = Mock()
        app.average_picker.get.return_value = ""
        app.index_tabs = [Mock() for _ in range(4)]
        app.averages_loaded = True
        app.calculate_averages = Mock()
        app.sync_calculation_elements()
        self.assertEqual(app.calculation_elements, {"as": "As"})
        for tab in app.index_tabs:
            tab.sync_elements.assert_called_once_with({"as": "As"})
        app.calculate_averages.assert_called_once()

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
