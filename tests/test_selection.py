import unittest
from concurrent.futures import Future
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import ElementMap
from distribution import calculate_surface
from record_panel import RecordPanel
from records import Element, Measurement, Point


class SelectionTests(unittest.TestCase):
    def make_app(self):
        app = ElementMap.__new__(ElementMap)
        app.root = Mock()
        app.canvas = Mock()
        app.legend = Mock()
        app.clear_button = Mock()
        app.refresh_calculate = Mock()
        app.draw_points = Mock()
        app.sync_calculation_elements = Mock()
        app.records = SimpleNamespace(point_id=1, element_id=10, active_date=date(2026, 1, 1))
        app.playback_selecting = False
        app.stop_playback = Mock()
        app.map_selection = 1
        app.distribution_selection = (1, 9, 0)
        app.average_selection = None
        app.index_overlay = None
        app.distribution_request = 1
        app.distribution_job = None
        app.measurement_revision = 0
        app.pending = True
        app.surface = object()
        return app

    def test_selection_clears_old_overlay_and_rejects_old_result(self):
        app = self.make_app()
        app.selection_changed()
        self.assertIsNone(app.surface)
        self.assertFalse(app.pending)
        app.root.after.assert_called_once_with(120, app.calculate_distribution)
        future = Future()
        future.set_result(object())
        app.show_distribution(future, 'Point', 'As', 0, 1)
        self.assertIsNone(app.surface)
        app.selection_changed()
        self.assertEqual(app.root.after.call_count, 1)

    def test_clear_invalidates_pending_result(self):
        app = self.make_app()
        app.distribution_job = 'scheduled'
        app.clear_surface()
        app.root.after_cancel.assert_called_once_with('scheduled')
        app.show_distribution(Future(), 'Point', 'As', 0, 1)
        app.root.after.assert_not_called()

    def test_average_tooltip_uses_mapped_element_for_hovered_point(self):
        app = self.make_app()
        app.records.points = {1: Point("soil-1", 45, 99), 2: Point("soil-2", 46, 100)}
        app.records.elements = {10: Element(1, "Cr")}
        app.average_selection = (1, "as")
        app.average_metrics = {"as": "As"}
        app.averages = {(1, "as"): 14.8, (2, "as"): 11.5}
        app.selection_changed()
        self.assertEqual(app.point_tooltip_text(2), "Period: All dates\nPoint: soil-2\nElement: As\nAverage: 11.5")
        app.root.after.assert_not_called()

    @patch("app.calculate_value_surface")
    def test_average_draw_maps_that_element_across_points(self, calculate_surface):
        app = self.make_app()
        app.records.points = {1: Point("soil-1", 45, 99), 2: Point("soil-2", 46, 100)}
        app.average_metrics = {"as": "As", "cr": "Cr"}
        app.calculation_elements = app.average_metrics
        app.averages = {(1, "as"): 14.8, (2, "as"): 11.5, (1, "cr"): 50.75}
        app.averages_loaded = True
        app.average_picker = Mock()
        app.average_picker.get.return_value = "As"
        app.average_status = Mock()
        app.clear_distribution = Mock()
        app.start_distribution = Mock()
        app.calculate_average_distribution()
        build_surface, point, metric, period, cache_key = app.start_distribution.call_args.args
        self.assertEqual((point, metric, period), ("soil-1", "As", "All dates average"))
        self.assertEqual(cache_key, ("average", "as"))
        build_surface()
        calculate_surface.assert_called_once_with(app.records.points, {1: 14.8, 2: 11.5}, 1)

    def test_dropdown_restores_cached_overlay_without_drawing_new_idw(self):
        app = self.make_app()
        app.average_picker = Mock()
        app.average_picker.get.return_value = "As"
        app.average_status = Mock()
        app.clear_distribution = Mock()
        app.show_distribution = Mock()
        app.calculate_average_distribution = Mock()
        future = Future()
        future.set_result(object())
        app.distribution_cache = {("average", "as"): (future, "soil-1", "As", "All dates average",
                                                       (1, "as"), None, None)}
        app.show_average_distribution()
        app.show_distribution.assert_called_once()
        app.calculate_average_distribution.assert_not_called()
        self.assertEqual(app.average_selection, (1, "as"))

    def test_point_change_preserves_element_name(self):
        panel = RecordPanel.__new__(RecordPanel)
        panel.point_id = 1
        panel.element_id = 11
        panel.elements = {11: Element(1, 'Cr'), 20: Element(2, 'As'), 21: Element(2, 'cr')}
        panel.point_list = Mock()
        panel.point_list.selected_id.return_value = 2
        panel.status = Mock()
        panel.show_elements = Mock()
        panel.point_selected()
        panel.show_elements.assert_called_once_with(21)

    def test_marker_click_uses_position_not_current_tag(self):
        app = self.make_app()
        app.records = Mock(coordinates=None)
        app.canvas.find_overlapping.return_value = (4, 5)
        app.canvas.gettags.return_value = ('point-2', 'points')
        app.pick_location(SimpleNamespace(x=100, y=200))
        app.records.select_point.assert_called_once_with(2)
        app.canvas.gettags.assert_called_once_with(5)

    @patch('distribution.arcgis_idw', return_value=None)
    def test_elements_produce_separate_surfaces(self, _):
        points = {1: Point('A', 45, 99), 2: Point('B', 46, 100)}
        measurements = [Measurement(i, '2026-01-01', name, str(value))
                        for name, values in [('As', [1, 2]), ('Cr', [100, 200])]
                        for i, value in enumerate(values, 1)]
        arsenic = calculate_surface(points, measurements, 1, 'As')
        chromium = calculate_surface(points, measurements, 1, 'Cr')
        self.assertEqual((arsenic.minimum, arsenic.maximum), (1, 2))
        self.assertEqual((chromium.minimum, chromium.maximum), (100, 200))
        self.assertNotEqual(arsenic.rows, chromium.rows)


if __name__ == '__main__':
    unittest.main()
