import sqlite3
from dataclasses import dataclass
from datetime import date


def parse_day(value):
    try:
        day = date.fromisoformat(value.strip())
        if day.isoformat() != value.strip():
            raise ValueError
        return day.isoformat()
    except ValueError:
        raise ValueError("Enter a date as YYYY-MM-DD.") from None


@dataclass(frozen=True)
class Project:
    name: str
    description: str


@dataclass(frozen=True)
class Point:
    name: str
    latitude: float | None
    longitude: float | None

    @property
    def located(self):
        return self.latitude is not None

    @classmethod
    def from_form(cls, name, location):
        if not name.strip():
            raise ValueError("Enter a Point name.")
        if not location.strip():
            return cls(name.strip(), None, None)
        try:
            latitude, longitude = map(float, location.split(","))
        except ValueError:
            raise ValueError("Enter latitude and longitude separated by a comma.") from None
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError("Latitude must be between -90 and 90 and longitude between -180 and 180.")
        return cls(name.strip(), latitude, longitude)


@dataclass(frozen=True)
class Element:
    point_id: int
    name: str

    @classmethod
    def from_form(cls, point_id, name):
        if not name.strip():
            raise ValueError("Enter an Element name.")
        return cls(point_id, name.strip())


@dataclass(frozen=True)
class Reading:
    element_id: int
    recorded_at: str
    value: str

    @classmethod
    def from_form(cls, element_id, timestamp, value):
        timestamp = parse_day(timestamp)
        if not value.strip():
            raise ValueError("Enter a value.")
        return cls(element_id, timestamp, value.strip())


@dataclass(frozen=True)
class Measurement:
    point_id: int
    recorded_at: str
    name: str
    value: str


@dataclass(frozen=True)
class ImportPoint:
    point: Point
    existing_id: int | None
    readings: tuple


@dataclass(frozen=True)
class ImportResult:
    first_point: int | None
    new_points: int
    located_points: int
    values: int
    duplicates: int
    first_day: str | None = None


class ElementStore:
    def __init__(self, path):
        self.connection = sqlite3.connect(path)
        try:
            self.connection.execute("PRAGMA foreign_keys = OFF")
            with self.connection:
                self.connection.execute("BEGIN IMMEDIATE")
                self.ensure_points_schema()
                self.connection.execute("""
                    CREATE TABLE IF NOT EXISTS element_groups (
                        id INTEGER PRIMARY KEY, point_id INTEGER NOT NULL REFERENCES points(id) ON DELETE CASCADE,
                        name TEXT NOT NULL, name_key TEXT NOT NULL, UNIQUE (point_id, name_key)
                    )
                """)
                self.connection.execute("""
                    CREATE TABLE IF NOT EXISTS element_values (
                        id INTEGER PRIMARY KEY,
                        element_id INTEGER NOT NULL REFERENCES element_groups(id) ON DELETE CASCADE,
                        recorded_at TEXT NOT NULL, value TEXT NOT NULL
                    )
                """)
                self.connection.execute("CREATE INDEX IF NOT EXISTS element_values_parent ON element_values(element_id)")
                self.migrate_readings()
                self.ensure_project_schema()
                if self.connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("The database contains readings with missing parent records.")
            self.connection.execute("PRAGMA foreign_keys = ON")
        except Exception:
            self.connection.close()
            raise

    def ensure_project_schema(self):
        db = self.connection
        db.execute("""CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, description TEXT NOT NULL
        )""")
        if "project_id" not in {row[1] for row in db.execute("PRAGMA table_info(points)")}:
            db.execute("DROP TRIGGER IF EXISTS register_reading_date_insert")
            db.execute("DROP TRIGGER IF EXISTS register_reading_date_update")
            db.execute("INSERT INTO projects VALUES (1, 'Default project', '')")
            db.execute("ALTER TABLE points ADD COLUMN project_id INTEGER REFERENCES projects(id)")
            db.execute("UPDATE points SET project_id = 1")
            old_dates = db.execute("PRAGMA table_info(measurement_dates)").fetchall()
            if old_dates:
                db.execute("ALTER TABLE measurement_dates RENAME TO legacy_dates")
            db.execute("""CREATE TABLE measurement_dates (
                id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
                day TEXT NOT NULL, UNIQUE(project_id, day)
            )""")
            if old_dates:
                db.execute("INSERT INTO measurement_dates SELECT id, 1, day FROM legacy_dates")
                db.execute("DROP TABLE legacy_dates")
            db.execute("""INSERT OR IGNORE INTO measurement_dates (project_id, day)
                SELECT 1, substr(recorded_at, 1, 10) FROM element_values""")
            db.execute("""CREATE TABLE date_points (
                date_id INTEGER NOT NULL REFERENCES measurement_dates(id) ON DELETE CASCADE,
                point_id INTEGER NOT NULL REFERENCES points(id) ON DELETE CASCADE,
                PRIMARY KEY (date_id, point_id)
            )""")
            db.execute("""INSERT OR IGNORE INTO date_points
                SELECT d.id, g.point_id FROM element_values v
                JOIN element_groups g ON g.id = v.element_id
                JOIN measurement_dates d ON d.project_id = 1 AND d.day = substr(v.recorded_at, 1, 10)""")
        self.project_id = db.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()[0]

    def load_projects(self):
        return {key: Project(name, description) for key, name, description in self.connection.execute(
            "SELECT id, name, description FROM projects ORDER BY name COLLATE NOCASE")}

    def save_project(self, name, description, identifier=None):
        name = name.strip()
        if not name:
            raise ValueError("Enter a project name.")
        try:
            return self.save_record(identifier,
                                    "INSERT INTO projects (name, description) VALUES (?, ?)",
                                    "UPDATE projects SET name = ?, description = ? WHERE id = ?",
                                    (name, description.strip()))
        except sqlite3.IntegrityError:
            raise ValueError("This project name already exists.") from None

    def point_ids_for_date(self, date_id):
        return {row[0] for row in self.connection.execute(
            "SELECT point_id FROM date_points WHERE date_id = ?", (date_id,))}

    def register_point_date(self, point_id, day):
        db = self.connection
        db.execute("INSERT OR IGNORE INTO measurement_dates (project_id, day) VALUES (?, ?)",
                   (self.project_id, day))
        db.execute("""INSERT OR IGNORE INTO date_points (date_id, point_id)
            SELECT id, ? FROM measurement_dates WHERE project_id = ? AND day = ?""",
                   (point_id, self.project_id, day))

    def ensure_points_schema(self):
        columns = self.connection.execute("PRAGMA table_info(points)").fetchall()
        schema = """
            (id INTEGER PRIMARY KEY, name TEXT NOT NULL, latitude REAL, longitude REAL,
             CHECK ((latitude IS NULL) = (longitude IS NULL)))
        """
        if not columns:
            self.connection.execute("CREATE TABLE points " + schema)
        elif any(column[1] == "latitude" and column[3] for column in columns):
            self.connection.execute("CREATE TABLE points_import_migration " + schema)
            self.connection.execute("""
                INSERT INTO points_import_migration (id, name, latitude, longitude)
                SELECT id, name, latitude, longitude FROM points
            """)
            self.connection.execute("DROP TABLE points")
            self.connection.execute("ALTER TABLE points_import_migration RENAME TO points")

    def migrate_readings(self):
        columns = {column[1] for column in self.connection.execute("PRAGMA table_info(elements)")}
        if not columns:
            return
        if "latitude" in columns:
            self.connection.execute("""
                INSERT INTO points (id, name, latitude, longitude)
                SELECT MIN(id), 'Point ' || MIN(id), latitude, longitude
                FROM elements GROUP BY latitude, longitude
            """)
            rows = self.connection.execute("""
                SELECT elements.id, points.id, recorded_at, elements.name, value
                FROM elements JOIN points USING (latitude, longitude) ORDER BY elements.id
            """)
        else:
            rows = self.connection.execute("SELECT id, point_id, recorded_at, name, value FROM elements ORDER BY id")
        element_ids = {}
        for reading_id, point_id, timestamp, name, value in rows:
            key = point_id, name.casefold()
            if key not in element_ids:
                cursor = self.connection.execute(
                    "INSERT INTO element_groups (point_id, name, name_key) VALUES (?, ?, ?)",
                    (point_id, name, key[1]),
                )
                element_ids[key] = cursor.lastrowid
            self.connection.execute(
                "INSERT INTO element_values (id, element_id, recorded_at, value) VALUES (?, ?, ?, ?)",
                (reading_id, element_ids[key], timestamp, value),
            )
        self.connection.execute("DROP TABLE elements")

    def load_points(self, *, project_id=None):
        project_id = self.project_id if project_id is None else project_id
        rows = self.connection.execute("SELECT id, name, latitude, longitude FROM points WHERE project_id = ? ORDER BY id", (project_id,))
        return {identifier: Point(*values) for identifier, *values in rows}

    def load_dates(self, *, project_id=None):
        project_id = self.project_id if project_id is None else project_id
        return {identifier: date.fromisoformat(day) for identifier, day in self.connection.execute(
            "SELECT id, day FROM measurement_dates WHERE project_id = ? ORDER BY day DESC", (project_id,))}

    def save_date(self, day, identifier=None):
        day = parse_day(day)
        try:
            with self.connection:
                self.connection.execute("BEGIN IMMEDIATE")
                if identifier is None:
                    return self.connection.execute("INSERT INTO measurement_dates (project_id, day) VALUES (?, ?)", (self.project_id, day)).lastrowid
                previous = self.read_date(identifier)
                self.connection.execute("UPDATE measurement_dates SET day = ? WHERE id = ?", (day, identifier))
                self.connection.execute("""
                    UPDATE element_values SET recorded_at = ? || substr(recorded_at, 11)
                    WHERE substr(recorded_at, 1, 10) = ? AND element_id IN (
                        SELECT g.id FROM element_groups g JOIN points p ON p.id = g.point_id WHERE p.project_id = ?
                    )
                """, (day, previous, self.project_id))
                return identifier
        except sqlite3.IntegrityError as error:
            if "measurement_dates.day" in str(error):
                raise ValueError("This date already exists.") from None
            raise

    def read_date(self, identifier):
        row = self.connection.execute("SELECT day FROM measurement_dates WHERE id = ? AND project_id = ?", (identifier, self.project_id)).fetchone()
        if row is None:
            raise ValueError("This date no longer exists.")
        return row[0]

    def delete_date(self, identifier):
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            day = self.read_date(identifier)
            self.connection.execute("""DELETE FROM element_values
                WHERE substr(recorded_at, 1, 10) = ? AND element_id IN (
                    SELECT g.id FROM element_groups g JOIN points p ON p.id = g.point_id WHERE p.project_id = ?
                )
            """, (day, self.project_id))
            self.connection.execute("DELETE FROM measurement_dates WHERE id = ?", (identifier,))

    def load_elements(self):
        rows = self.connection.execute("""SELECT g.id, g.point_id, g.name FROM element_groups g
            JOIN points p ON p.id = g.point_id WHERE p.project_id = ? ORDER BY g.id""", (self.project_id,))
        return {identifier: Element(*values) for identifier, *values in rows}

    def load_values(self):
        rows = self.connection.execute("""SELECT v.id, v.element_id, v.recorded_at, v.value FROM element_values v
            JOIN element_groups g ON g.id = v.element_id JOIN points p ON p.id = g.point_id
            WHERE p.project_id = ? ORDER BY v.id""", (self.project_id,))
        return {identifier: Reading(*values) for identifier, *values in rows}

    def load_measurements(self, *, project_id=None):
        project_id = self.project_id if project_id is None else project_id
        rows = self.connection.execute("""
            SELECT point_id, substr(recorded_at, 1, 10), element_groups.name, value
            FROM element_values JOIN element_groups ON element_groups.id = element_values.element_id
            JOIN points ON points.id = element_groups.point_id
            WHERE points.project_id = ?
            ORDER BY substr(recorded_at, 1, 10), length(recorded_at) = 10,
                     CASE WHEN length(recorded_at) > 10 THEN recorded_at END, element_values.id
        """, (project_id,))
        return tuple(Measurement(*row) for row in rows)

    def save_point(self, point, identifier=None, *, day=None):
        values = point.name, point.latitude, point.longitude
        with self.connection:
            if identifier is None:
                identifier = self.connection.execute(
                    "INSERT INTO points (name, latitude, longitude, project_id) VALUES (?, ?, ?, ?)",
                    (*values, self.project_id),
                ).lastrowid
            elif not self.connection.execute(
                "UPDATE points SET name = ?, latitude = ?, longitude = ? WHERE id = ? AND project_id = ?",
                (*values, identifier, self.project_id),
            ).rowcount:
                raise ValueError("This Point no longer exists.")
            if day is not None:
                self.register_point_date(identifier, parse_day(day))
        return identifier

    def save_element(self, element, identifier=None):
        try:
            return self.save_record(
                identifier,
                """INSERT INTO element_groups (name, name_key, point_id)
                   SELECT ?, ?, id FROM points WHERE id = ? AND project_id = ?""",
                """UPDATE element_groups SET name = ?, name_key = ?
                   WHERE point_id = (SELECT id FROM points WHERE id = ? AND project_id = ?) AND id = ?""",
                (element.name, element.name.casefold(), element.point_id, self.project_id),
            )
        except sqlite3.IntegrityError as error:
            if "UNIQUE constraint failed" in str(error):
                raise ValueError("This Point already has an Element with that name.") from None
            raise

    def save_value(self, reading, identifier=None):
        day = parse_day(reading.recorded_at)
        with self.connection:
            point = self.connection.execute("""SELECT g.point_id FROM element_groups g
                JOIN points p ON p.id = g.point_id WHERE g.id = ? AND p.project_id = ?""",
                (reading.element_id, self.project_id)).fetchone()
            if point is None:
                raise ValueError("This Element no longer exists.")
            self.register_point_date(point[0], day)
            if identifier is None:
                return self.connection.execute(
                    "INSERT INTO element_values (recorded_at, value, element_id) VALUES (?, ?, ?)",
                    (day, reading.value, reading.element_id),
                ).lastrowid
            if not self.connection.execute(
                "UPDATE element_values SET recorded_at = ?, value = ? WHERE element_id = ? AND id = ?",
                (day, reading.value, reading.element_id, identifier),
            ).rowcount:
                raise ValueError("This value no longer exists.")
        return identifier

    def import_points(self, batch):
        first_point = first_day = None
        new_points = located_points = values = duplicates = 0
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            for item in batch:
                if not item.point.located:
                    raise ValueError("Latitude and longitude are required.")
                point_id = item.existing_id
                if point_id is None:
                    cursor = self.connection.execute(
                        "INSERT INTO points (name, latitude, longitude, project_id) VALUES (?, ?, ?, ?)",
                        (item.point.name, item.point.latitude, item.point.longitude, self.project_id),
                    )
                    point_id = cursor.lastrowid
                    new_points += 1
                else:
                    existing_point = self.connection.execute(
                        "SELECT latitude, longitude FROM points WHERE id = ? AND project_id = ?",
                        (point_id, self.project_id),
                    ).fetchone()
                    if existing_point is None:
                        raise ValueError(f'The Point assigned to "{item.point.name}" no longer exists.')
                    if existing_point[0] is None:
                        self.connection.execute("UPDATE points SET latitude = ?, longitude = ? WHERE id = ?",
                                                (item.point.latitude, item.point.longitude, point_id))
                        located_points += 1
                    elif (abs(existing_point[0] - item.point.latitude) > 0.000001
                          or abs(existing_point[1] - item.point.longitude) > 0.000001):
                        raise ValueError(f'The coordinates for "{item.point.name}" differ from its assigned Point.')
                if first_point is None:
                    first_point = point_id
                    first_day = item.readings[0][1] if item.readings else None
                element_ids = dict(self.connection.execute(
                    "SELECT name_key, id FROM element_groups WHERE point_id = ?", (point_id,)
                ))
                for reading in item.readings:
                    name, timestamp, value = reading
                    timestamp = parse_day(timestamp)
                    self.register_point_date(point_id, timestamp)
                    key = name.casefold()
                    if key not in element_ids:
                        cursor = self.connection.execute(
                            "INSERT INTO element_groups (name, name_key, point_id) VALUES (?, ?, ?)",
                            (name, key, point_id),
                        )
                        element_ids[key] = cursor.lastrowid
                    element_id = element_ids[key]
                    existing = self.connection.execute("""
                        SELECT 1 FROM element_values WHERE element_id = ? AND substr(recorded_at, 1, 10) = ? AND value = ?
                    """, (element_id, timestamp, value)).fetchone()
                    if existing:
                        duplicates += 1
                    else:
                        self.connection.execute(
                            "INSERT INTO element_values (element_id, recorded_at, value) VALUES (?, ?, ?)",
                            (element_id, timestamp, value),
                        )
                        values += 1
        return ImportResult(first_point, new_points, located_points, values, duplicates, first_day)

    def save_record(self, identifier, insert, update, parameters):
        with self.connection:
            if identifier is None:
                cursor = self.connection.execute(insert, parameters)
            else:
                cursor = self.connection.execute(update, (*parameters, identifier))
            if cursor.rowcount != 1:
                raise ValueError("This record no longer exists.")
            if identifier is None:
                return cursor.lastrowid
        return identifier

    def delete_point(self, identifier):
        self.delete_record("DELETE FROM points WHERE id = ? AND project_id = ?", identifier)

    def delete_element(self, identifier):
        self.delete_record("""DELETE FROM element_groups WHERE id = ? AND point_id IN (
            SELECT id FROM points WHERE project_id = ?
        )""", identifier)

    def delete_value(self, identifier):
        self.delete_record("""DELETE FROM element_values WHERE id = ? AND element_id IN (
            SELECT g.id FROM element_groups g JOIN points p ON p.id = g.point_id WHERE p.project_id = ?
        )""", identifier)

    def delete_record(self, statement, identifier):
        with self.connection:
            if self.connection.execute(statement, (identifier, self.project_id)).rowcount != 1:
                raise ValueError("This record no longer exists.")
