import unittest
from concurrent.futures import Future
from datetime import date
from threading import Event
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
        app.records = SimpleNamespace(point_id=1, element_id=10, active_date=date(2026, 1, 1),
                                      elements={10: Element(1, "As")})
        app.store = Mock(project_id=1)
        app.project_id = 1
        app.playback_days = None
        app.stop_playback = Mock()
        app.record_selection = None
        app.average_selection = None
        app.index_overlay = None
        app.distribution_cache = {}
        app.distribution_batches = {}
        app.distribution_summary = {}
        app.calculation_elements = {"as": "As", "cr": "Cr"}
        app.daily_picker = Mock()
        app.daily_picker.get.return_value = "As"
        app.active_scope = Mock(return_value="daily")
        app.surface = object()
        app.draw_surface = Mock()
        return app

    def test_element_selection_without_an_overlay_never_calculates(self):
        app = self.make_app()
        app.selection_changed()
        self.assertIsNone(app.surface)
        app.root.after.assert_not_called()

    def test_invalidated_batch_cannot_restore_old_project_data(self):
        app = self.make_app()
        token = Event()
        app.distribution_batches["daily"] = token
        app.invalidate_distributions("daily")
        self.assertTrue(token.is_set())
        future = Future()
        future.set_result(({("daily", "as", "2026-01-01"): object()}, []))
        app.finish_distribution_batch("daily", token, future)
        self.assertEqual(app.distribution_cache, {})

    def test_showing_idw_preserves_the_current_map_view(self):
        for zoom, offset in ((1, (0, 0)), (8, (-250, 120))):
            with self.subTest(zoom=zoom):
                app = self.make_app()
                app.zoom, app.offset = zoom, offset
                app.draw_map = Mock()
                surface = SimpleNamespace(engine="Python", samples=2)
                app.distribution_cache["daily", "as", "2026-01-01"] = surface, (), 1, 2
                app.show_selected_overlay()
                self.assertEqual((app.zoom, app.offset), (zoom, offset))
                self.assertIs(app.surface, surface)
                app.draw_surface.assert_called_once_with()
                app.draw_map.assert_not_called()

    def test_switching_tabs_displays_only_that_tabs_cached_overlay(self):
        app = self.make_app()
        app.average_picker = Mock()
        app.average_picker.get.return_value = "As"
        app.average_metrics = {"as": "As"}
        daily = SimpleNamespace(engine="Python", samples=2)
        average = SimpleNamespace(engine="Python", samples=3)
        app.distribution_cache = {
            ("daily", "as", "2026-01-01"): (daily, (), 1, 2),
            ("average", "as"): (average, (), 1, 2),
        }
        app.show_selected_overlay()
        self.assertIs(app.surface, daily)
        app.active_scope.return_value = "average"
        app.overlay_selection_changed()
        self.assertIs(app.surface, average)
        app.average_picker.get.return_value = "Cr"
        app.overlay_selection_changed()
        self.assertIsNone(app.surface)
        app.root.after.assert_not_called()

    def test_draw_idw_queues_each_date_and_element(self):
        app = self.make_app()
        app.start_distribution_batch = Mock()
        app.store.load_measurements.return_value = [
            Measurement(1, "2026-01-01", "As", "2"),
            Measurement(2, "2026-01-01", "Cr", "3"),
            Measurement(3, "2026-01-02", "As", "4"),
        ]
        app.draw_daily_distribution()
        app.start_distribution_batch.assert_called_once_with("daily", {
            ("daily", "as", "2026-01-01"): {1: 2},
            ("daily", "cr", "2026-01-01"): {2: 3},
            ("daily", "as", "2026-01-02"): {3: 4},
        })

    def test_average_tooltip_uses_mapped_element_for_hovered_point(self):
        app = self.make_app()
        app.records.points = {1: Point("soil-1", 45, 99), 2: Point("soil-2", 46, 100)}
        app.records.elements = {10: Element(1, "Cr")}
        app.average_selection = "as"
        app.average_metrics = {"as": "As"}
        app.averages = {(1, "as"): 14.8, (2, "as"): 11.5}
        self.assertEqual(app.point_tooltip_text(2), "Period: All dates\nPoint: soil-2\nElement: As\nAverage: 11.5")

    def test_point_change_preserves_element_name(self):
        panel = RecordPanel.__new__(RecordPanel)
        panel.active_date = date(2026, 1, 1)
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
        app.records = Mock(coordinates=None, date_point_ids={2})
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
