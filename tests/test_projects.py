import sqlite3
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from records import ElementStore
from spreadsheet_import import parse_samples, prepare_import, recommend_point


class ProjectImportTests(unittest.TestCase):
    def test_import_scopes_points_and_readings_to_project_and_date(self):
        store = ElementStore(":memory:")
        self.addCleanup(store.connection.close)
        first = store.project_id
        samples = parse_samples([
            ("Name", "Latitude", "Longitude", "Date", "As"),
            ("First", 45, 100, "2026-01-01", 3),
            ("First", 45, 100, datetime(2026, 1, 2), 4),
            ("Second", 46, 101, "2026-01-02", 5),
            ("First", 47, 102, "2026-01-03", 6),
        ])
        result = store.import_points(prepare_import(samples, [None] * len(samples), ""))
        self.assertEqual(result.first_day, "2026-01-01")
        dates = {day.isoformat(): key for key, day in store.load_dates().items()}
        self.assertEqual(store.point_ids_for_date(dates["2026-01-01"]), {result.first_point})
        self.assertEqual(len(store.point_ids_for_date(dates["2026-01-02"])), 2)
        self.assertNotIn(result.first_point, store.point_ids_for_date(dates["2026-01-03"]))
        assignments = [recommend_point(sample, store.load_points()) for sample in samples]
        self.assertEqual(store.import_points(prepare_import(samples, assignments, "")).duplicates, 4)

        second = store.save_project("North", "Another field survey")
        store.project_id = second
        self.assertEqual(store.load_projects()[second].description, "Another field survey")
        self.assertEqual(store.load_points(), {})
        self.assertEqual(store.load_measurements(), ())
        self.assertEqual(store.load_dates(), {})
        store.import_points(prepare_import(samples[:1], [None], ""))
        self.assertEqual(len(store.load_measurements()), 2)
        store.delete_date(next(key for key, day in store.load_dates().items() if day == date(2026, 1, 1)))
        store.project_id = first
        self.assertEqual(len(store.load_measurements()), 4)

    def test_import_requires_coordinates_and_date_only(self):
        headers = ("Name", "Latitude", "Longitude", "Date", "As")
        with self.assertRaisesRegex(ValueError, "Latitude and longitude are required"):
            parse_samples([headers, ("First", "", "", "2026-01-01", 3)])
        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            parse_samples([headers, ("First", 45, 100, "2026-01-01 08:00", 3)])
        samples = parse_samples([headers, ("First", 45, 100, "", 3)])
        self.assertEqual(prepare_import(samples, [None], "2026-01-01")[0].readings[0][1], "2026-01-01")

    def test_migration_infers_point_dates_from_existing_readings(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "elements.sqlite3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE points(id INTEGER PRIMARY KEY, name TEXT, latitude REAL, longitude REAL);
                CREATE TABLE element_groups(id INTEGER PRIMARY KEY, point_id INTEGER, name TEXT, name_key TEXT);
                CREATE TABLE element_values(id INTEGER PRIMARY KEY, element_id INTEGER, recorded_at TEXT, value TEXT);
                CREATE TABLE measurement_dates(id INTEGER PRIMARY KEY, day TEXT UNIQUE);
                INSERT INTO points VALUES (1, 'First', 45, 100), (2, 'Second', 46, 101);
                INSERT INTO element_groups VALUES (1, 1, 'As', 'as'), (2, 2, 'As', 'as');
                INSERT INTO element_values VALUES (1, 1, '2026-01-01 09:30', '3'), (2, 2, '2026-01-02', '4');
                INSERT INTO measurement_dates VALUES (1, '2026-01-01'), (2, '2026-01-02');
            """)
            db.close()
            store = ElementStore(path)
            try:
                self.assertEqual(store.load_projects()[store.project_id].name, "Default project")
                self.assertEqual(store.point_ids_for_date(1), {1})
                self.assertEqual(store.point_ids_for_date(2), {2})
                self.assertEqual(store.load_values()[1].recorded_at, "2026-01-01 09:30")
            finally:
                store.connection.close()
