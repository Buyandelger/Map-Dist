import json
import math
import os
import sys
import tkinter as tk
from concurrent.futures import Future
from datetime import date
from pathlib import Path
from threading import Thread
from tkinter import messagebox, ttk

from detailed_contours import contour_interval as online_contour_interval, load_contours
from distribution import (average_measurements, calculate_surface, calculate_value_surface,
                          numeric_measurements, numeric_value, png_image, raster_color)
from index_tab import IndexTab
from online_water import load_water, tile_request
from record_panel import RecordPanel, SortableTree
from records import ElementStore
from soil_indices import INDEX_SETTINGS
from terrain import Terrain, intersects, shape_bounds


PROJECT = Path(__file__).resolve().parent
OCEAN = "#dcecf3"


def load_basemap(path, places_path):
    data = json.loads(path.read_text(encoding="utf-8"))
    polygons, labels = [], []
    for feature in data["features"]:
        geometry = feature["geometry"]
        coordinates = geometry["coordinates"]
        for polygon in ([coordinates] if geometry["type"] == "Polygon" else coordinates):
            polygons.append((polygon, shape_bounds(polygon[0])))
        props = feature["properties"]
        min_zoom = max(0.0, (props["LABELRANK"] - 2) / 2)
        labels.append((2 ** min_zoom, False, 0, props["NAME"], props["LABEL_X"], props["LABEL_Y"]))
    places = json.loads(places_path.read_text(encoding="utf-8"))
    for feature in places["features"]:
        longitude, latitude = feature["geometry"]["coordinates"]
        props = feature["properties"]
        labels.append((2 ** props["min_zoom"], True, -props["pop_max"], props["name"], longitude, latitude))
    return polygons, sorted(labels)


def simplify_overview(polygons):
    overview = []
    for polygon, bounds in polygons:
        if max(bounds[2] - bounds[0], bounds[3] - bounds[1]) < 0.35:
            continue
        rings = []
        for ring in polygon:
            kept = [ring[0]]
            for vertex in ring[1:-1]:
                x, y = kept[-1]
                if max(abs(vertex[0] - x), abs(vertex[1] - y)) >= 0.22:
                    kept.append(vertex)
            if len(kept) >= 3:
                rings.append(kept + [kept[0]])
            elif not rings:
                rings.append(ring)
        overview.append((rings, bounds))
    return overview


class ElementMap:
    def __init__(self, root, store, basemap, terrain, detailed_terrain):
        self.root = root
        self.store = store
        self.land, self.labels = basemap
        self.overview_land = simplify_overview(self.land)
        self.terrain = terrain
        self.detailed_terrain = detailed_terrain
        self.relief_key = None
        self.relief_image = None
        self.contour_request = None
        self.contour_result = None
        self.contour_job = None
        self.contour_future = None
        self.water_request = None
        self.water_result = None
        self.water_job = None
        self.water_future = None
        self.bounds = (0, 0, 1)
        self.zoom = 1
        self.offset = (0, 0)
        self.drag_origin = (0, 0)
        self.dragged = False
        self.redraw_job = None
        self.zoom_refine_job = None
        self.painted_bounds = None
        self.surface = None
        self.surface_images = []
        self.surface_colors = []
        self.pending = False
        self.distribution_request = 0
        self.distribution_job = None
        self.distribution_selection = None
        self.average_selection = None
        self.index_overlay = None
        self.daily_overlay_metric = None
        self.distribution_cache = {}
        self.calculation_elements = {}
        self.averages = {}
        self.average_metrics = {}
        self.averages_loaded = False
        self.measurement_revision = 0
        self.map_selection = None
        self.playback_days = None
        self.playback_job = None
        self.playback_limits = None
        self.playback_selecting = False

        root.title("Element Map")
        root.geometry("1180x790")
        root.minsize(720, 700)
        root.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=3, uniform="main")
        root.columnconfigure(1, weight=1, uniform="main", minsize=295)
        map_panel = ttk.Frame(root, padding=18)
        form = ttk.Frame(root, padding=10)
        map_panel.grid(row=0, column=0, sticky="nsew")
        form.grid(row=0, column=1, sticky="nsew")

        ttk.Label(map_panel, text="World map", font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
        map_header = ttk.Frame(map_panel)
        map_header.pack(fill="x", pady=(3, 12))
        ttk.Label(map_header, text="Scroll to zoom. Drag to move the map. Click to select a Point or pick coordinates.",
                  wraplength=340).pack(side="left")
        coordinate_fields = ttk.Frame(map_header)
        coordinate_fields.pack(side="right", padx=(8, 14))
        self.cursor_latitude = tk.StringVar(master=root, value="—")
        self.cursor_longitude = tk.StringVar(master=root, value="—")
        for label, variable in (("Lat", self.cursor_latitude), ("Lon", self.cursor_longitude)):
            ttk.Label(coordinate_fields, text=label).pack(side="left", padx=(8, 4))
            ttk.Entry(coordinate_fields, textvariable=variable, width=12, state="readonly",
                      takefocus=False).pack(side="left")
        map_view = ttk.Frame(map_panel)
        map_view.pack(fill="both", expand=True)
        map_view.rowconfigure(0, weight=1)
        map_view.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(map_view, background=OCEAN, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar_colors = dict(background="#529494", activebackground="#357578", troughcolor="#dcebed",
                                highlightthickness=0, borderwidth=0, relief="flat", width=14)
        self.horizontal_scroll = tk.Scrollbar(map_view, orient="horizontal",
                                              command=lambda *args: self.scroll_map(0, *args), **scrollbar_colors)
        self.horizontal_scroll.grid(row=1, column=0, sticky="ew")
        self.vertical_scroll = tk.Scrollbar(map_view, orient="vertical",
                                            command=lambda *args: self.scroll_map(1, *args), **scrollbar_colors)
        self.vertical_scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.bind("<Configure>", self.draw_map)
        self.canvas.bind("<Motion>", self.map_hover)
        self.canvas.bind("<Enter>", self.map_hover)
        self.canvas.bind("<Leave>", self.leave_map)
        self.canvas.bind("<MouseWheel>", self.zoom_map)
        self.canvas.bind("<Button-4>", self.zoom_map)
        self.canvas.bind("<Button-5>", self.zoom_map)
        for button in (1, 2, 3):
            self.canvas.bind(f"<ButtonPress-{button}>", self.start_pan)
            self.canvas.bind(f"<B{button}-Motion>", self.pan_map)
            self.canvas.bind(f"<ButtonRelease-{button}>", self.end_pan)
        tabs = ttk.Notebook(map_panel)
        tabs.pack(fill="x", pady=(8, 0))
        controls = ttk.Frame(tabs, padding=5)
        averages_tab = ttk.Frame(tabs, padding=5)
        tabs.add(controls, text="Map controls")
        tabs.add(averages_tab, text="Averages")
        map_actions = ttk.Frame(controls)
        map_actions.pack(fill="x")
        ttk.Button(map_actions, text="Zoom in", command=lambda: self.zoom_center(1)).pack(side="left")
        ttk.Button(map_actions, text="Zoom out", command=lambda: self.zoom_center(-1)).pack(side="left", padx=(4, 0))
        ttk.Button(map_actions, text="Reset map view", command=self.reset_map).pack(side="left", padx=(4, 0))
        self.show_terrain = tk.BooleanVar(value=True)
        ttk.Checkbutton(map_actions, text="Terrain", variable=self.show_terrain, command=self.draw_map).pack(
            side="left", padx=(10, 0))
        self.cursor_coordinates = ttk.Label(controls, text="Lat: —    Lon: —")
        self.cursor_coordinates.pack(anchor="w")
        self.show_online_contours = tk.BooleanVar(value=True)
        ttk.Checkbutton(controls, text="Detailed online contours", variable=self.show_online_contours,
                        command=self.draw_map).pack(anchor="w")
        self.contour_info = ttk.Label(controls, wraplength=340)
        self.contour_info.pack(anchor="w")
        self.show_online_water = tk.BooleanVar(value=True)
        ttk.Checkbutton(controls, text="Detailed online waterways", variable=self.show_online_water,
                        command=self.draw_map).pack(anchor="w")
        self.water_info = ttk.Label(controls, wraplength=340)
        self.water_info.pack(anchor="w")
        distribution_actions = ttk.Frame(controls)
        distribution_actions.pack(anchor="w", pady=(3, 0))
        self.clear_button = ttk.Button(distribution_actions, text="Clear distribution",
                                       command=self.clear_distribution, state="disabled")
        self.clear_button.pack(side="left")
        self.play_button = ttk.Button(distribution_actions, text="Play dates", command=self.toggle_playback,
                                      state="disabled")
        self.play_button.pack(side="left", padx=(5, 0))
        self.daily_picker = ttk.Combobox(distribution_actions, state="readonly", width=18)
        self.daily_picker.pack(side="left", padx=(8, 0))
        self.daily_picker.bind("<<ComboboxSelected>>", self.show_daily_distribution)
        ttk.Button(distribution_actions, text="Draw IDW", command=self.draw_daily_distribution).pack(
            side="left", padx=(5, 0))
        average_actions = ttk.Frame(averages_tab)
        average_actions.pack(fill="x")
        ttk.Button(average_actions, text="Calculate average", command=self.calculate_averages).pack(side="left")
        ttk.Button(average_actions, text="Clear", command=self.clear_averages).pack(side="left", padx=(5, 0))
        self.average_picker = ttk.Combobox(average_actions, state="readonly", width=18)
        self.average_picker.pack(side="left", padx=(8, 0))
        self.average_picker.bind("<<ComboboxSelected>>", self.show_average_distribution)
        ttk.Button(average_actions, text="Draw IDW", command=self.calculate_average_distribution).pack(
            side="left", padx=(5, 0))
        self.average_status = ttk.Label(averages_tab, text="Calculate averages, choose an Element, then click Draw IDW.")
        self.average_status.pack(anchor="w")
        grid = ttk.Frame(averages_tab)
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=1)
        grid.rowconfigure(0, weight=1)
        self.average_tree = SortableTree(grid, columns=("point",), show="headings", height=5, selectmode="browse")
        self.average_tree.set_sort_columns({"point": ("Point", str.casefold)})
        self.average_tree.grid(row=0, column=0, sticky="nsew")
        for axis, row, column, sticky in (("x", 1, 0, "ew"), ("y", 0, 1, "ns")):
            scrollbar = ttk.Scrollbar(grid, orient="horizontal" if axis == "x" else "vertical",
                                      command=getattr(self.average_tree, axis + "view"))
            scrollbar.grid(row=row, column=column, sticky=sticky)
            self.average_tree.configure({axis + "scrollcommand": scrollbar.set})
        self.index_tabs = [IndexTab(tabs, kind, self) for kind in INDEX_SETTINGS]
        self.legend = ttk.Label(controls, wraplength=350)
        self.legend.pack(anchor="w", pady=(6, 0))
        ttk.Label(controls, text="Map data: Natural Earth · Elevation: GMT Earth Relief").pack(anchor="w", pady=(8, 0))
        ttk.Label(controls, text="OpenFreeMap · © OpenMapTiles · © OpenStreetMap contributors",
                  wraplength=340).pack(anchor="w")

        self.records = RecordPanel(form, root, store, self.measurements_changed,
                                   self.selection_changed, self.calculate_distribution)
        self.records.reload()

    def sync_calculation_elements(self):
        elements = self.records.visible_elements()
        selected = self.records.elements.get(self.records.element_id)
        self.daily_picker.set(selected.name if selected else "")
        if elements == self.calculation_elements:
            return
        self.calculation_elements = elements
        self.daily_picker.configure(values=tuple(elements.values()))
        self.average_picker.configure(values=tuple(elements.values()))
        average_element = self.average_picker.get().casefold()
        self.average_picker.set(elements.get(average_element, ""))
        for tab in self.index_tabs:
            tab.clear()
            tab.sync_elements(elements)
        if self.averages_loaded:
            self.calculate_averages()

    def show_daily_distribution(self, event=None):
        day = self.records.active_date
        label = self.daily_picker.get()
        if day is not None and label:
            if not self.show_cached_distribution(("daily", label.casefold(), day.isoformat())):
                self.legend.configure(text=f"No saved IDW for {label} on {day}. Click Draw IDW.")

    def draw_daily_distribution(self):
        name = self.daily_picker.get().casefold()
        element = next((element for element in self.records.elements.values()
                        if element.point_id == self.records.point_id and element.name.casefold() == name), None)
        if element is not None:
            self.clear_distribution()
            self.calculate_distribution(element)

    def project(self, longitude, latitude):
        left, top, scale = self.bounds
        return left + (longitude + 180) * scale, top + (90 - latitude) * scale

    def unproject(self, x, y):
        left, top, scale = self.bounds
        return (x - left) / scale - 180, 90 - (y - top) / scale

    def update_cursor_coordinates(self, event=None):
        canvas = self.canvas
        if event is None:
            pointer_x, pointer_y = canvas.winfo_pointerxy()
            x, y = pointer_x - canvas.winfo_rootx(), pointer_y - canvas.winfo_rooty()
        else:
            x, y = event.x, event.y
        latitude_text = longitude_text = "—"
        if 0 <= x < canvas.winfo_width() and 0 <= y < canvas.winfo_height():
            longitude, latitude = self.unproject(x, y)
            if -180 <= longitude <= 180 and -90 <= latitude <= 90:
                latitude_text, longitude_text = f"{latitude:.5f}°", f"{longitude:.5f}°"
        self.cursor_latitude.set(latitude_text)
        self.cursor_longitude.set(longitude_text)
        self.cursor_coordinates.configure(text=f"Lat: {latitude_text}    Lon: {longitude_text}")

    def map_hover(self, event):
        self.update_cursor_coordinates(event)
        self.show_point_tooltip(event.x, event.y)

    def leave_map(self, event):
        self.update_cursor_coordinates()
        self.canvas.delete("point-tooltip")

    def point_at(self, x, y):
        for item in reversed(self.canvas.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            for tag in self.canvas.gettags(item):
                if tag.startswith("point-") and tag[6:].isdigit():
                    return int(tag[6:])
        return None

    def show_point_tooltip(self, x, y):
        canvas = self.canvas
        canvas.delete("point-tooltip")
        point_id = self.point_at(x, y)
        if point_id is None:
            return

        text = canvas.create_text(x + 16, y + 18, anchor="nw", width=min(260, max(1, canvas.winfo_width() - 12)),
                                  text=self.point_tooltip_text(point_id),
                                  fill="#183840", tags="point-tooltip")
        left, top, right, bottom = canvas.bbox(text)
        dx = min(0, canvas.winfo_width() - right - 6)
        dy = min(0, canvas.winfo_height() - bottom - 6)
        if dy < 0:
            dy = max(6 - top, y - bottom - 12)
        canvas.move(text, dx, dy)
        left, top, right, bottom = canvas.bbox(text)
        background = canvas.create_rectangle(left - 5, top - 4, right + 5, bottom + 4,
                                             fill="#fffdf3", outline="#53747b", tags="point-tooltip")
        canvas.tag_lower(background, text)

    def point_tooltip_text(self, point_id):
        records = self.records
        point = records.points[point_id]
        if self.index_overlay is not None:
            tab, metric = self.index_overlay
            value = tab.results.get(point_id, {}).get(metric)
            score = "—" if value is None else format(value, ".10g")
            return f"Date: {tab.day}\nPoint: {point.name}\n{tab.title}\n{tab.columns[metric]}: {score}"
        if self.average_selection is not None:
            _, metric = self.average_selection
            value = self.averages.get((point_id, metric))
            average = "—" if value is None else format(value, ".10g")
            return (f"Period: All dates\nPoint: {point.name}\n"
                    f"Element: {self.average_metrics[metric]}\nAverage: {average}")

        selected = records.elements.get(records.element_id)
        metric = self.daily_overlay_metric or (selected.name if selected else None)
        element_name = metric or "—"
        timestamp = value = "—"
        day = records.active_date.isoformat() if records.active_date else None
        for reading in reversed(records.readings.values()):
            if reading.recorded_at[:10] != day:
                continue
            element = records.elements[reading.element_id]
            if element.point_id == point_id and (metric is None or element.name.casefold() == metric.casefold()):
                element_name = element.name
                timestamp, value = reading.recorded_at, reading.value
                break
        return f"Date and time: {timestamp}\nPoint: {point.name}\nElement: {element_name}\nValue: {value}"

    def project_line(self, line):
        return [pixel for longitude, latitude in line for pixel in self.project(longitude, latitude)]

    def zoom_map(self, event):
        if event.num in (4, 5):
            self.zoom_at(1 if event.num == 4 else -1, event.x, event.y)
        elif event.delta:
            steps = max(1, abs(event.delta) // 120)
            self.zoom_at(steps if event.delta > 0 else -steps, event.x, event.y)
        return "break"

    def zoom_center(self, direction):
        self.zoom_at(direction, self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2)

    def zoom_at(self, direction, pointer_x, pointer_y):
        zoom = max(1, min(65536, self.zoom * 1.25 ** direction))
        if zoom != self.zoom:
            x, y = self.offset
            center_x = self.canvas.winfo_width() / 2
            center_y = self.canvas.winfo_height() / 2
            ratio = zoom / self.zoom
            self.offset = (
                pointer_x - center_x + (center_x + x - pointer_x) * ratio,
                pointer_y - center_y + (center_y + y - pointer_y) * ratio,
            )
            self.zoom = zoom
            if self.zoom_refine_job is not None:
                self.root.after_cancel(self.zoom_refine_job)
            self.zoom_refine_job = self.root.after(110, self.finish_zoom)
            self.schedule_redraw(20)

    def finish_zoom(self):
        self.zoom_refine_job = None
        self.schedule_redraw(1, replace=True)

    def scroll_map(self, axis, action, amount, unit=None):
        scale = self.bounds[2]
        size = (self.canvas.winfo_width(), self.canvas.winfo_height())[axis]
        world_size = (360, 180)[axis] * scale
        if world_size <= size:
            return
        offset = list(self.offset)
        if action == "moveto":
            offset[axis] = (world_size - size) / 2 - float(amount) * world_size
        elif action == "scroll":
            step = size * 0.9 if unit == "pages" else 32
            offset[axis] -= int(amount) * step
        self.offset = tuple(offset)
        self.preview_pan()

    @staticmethod
    def update_scrollbar(scrollbar, start, size, world_size):
        if world_size <= size:
            scrollbar.set(0, 1)
        else:
            scrollbar.set(max(0, -start / world_size), min(1, (size - start) / world_size))

    def start_pan(self, event):
        self.canvas.delete("point-tooltip")
        self.drag_origin = (event.x, event.y)
        self.dragged = False

    def pan_map(self, event):
        previous_x, previous_y = self.drag_origin
        dx, dy = event.x - previous_x, event.y - previous_y
        if not self.dragged and max(abs(dx), abs(dy)) < 4:
            self.update_cursor_coordinates(event)
            return
        if not self.dragged:
            self.canvas.configure(cursor="fleur")
            self.dragged = True
        x, y = self.offset
        self.offset = (x + dx, y + dy)
        self.drag_origin = (event.x, event.y)
        self.preview_pan()

    def end_pan(self, event):
        self.canvas.configure(cursor="")
        if self.dragged:
            self.dragged = False
            self.schedule_redraw(1, replace=True)
        elif event.num == 1:
            self.pick_location(event)

    def preview_pan(self):
        self.update_viewport()
        previous = self.painted_bounds
        if previous is not None and previous[2] == self.bounds[2]:
            dx, dy = self.bounds[0] - previous[0], self.bounds[1] - previous[1]
            self.canvas.move("all", dx, dy)
            self.painted_bounds = self.bounds
            self.schedule_redraw(90, replace=True)
        else:
            self.schedule_redraw(20)

    def schedule_redraw(self, delay, replace=False):
        if self.redraw_job is not None:
            if not replace:
                return
            self.root.after_cancel(self.redraw_job)
        self.redraw_job = self.root.after(delay, self.finish_redraw)

    def finish_redraw(self):
        self.redraw_job = None
        self.draw_map()

    def reset_map(self):
        if self.zoom_refine_job is not None:
            self.root.after_cancel(self.zoom_refine_job)
            self.zoom_refine_job = None
        self.zoom = 1
        self.offset = (0, 0)
        self.draw_map()

    def update_viewport(self):
        canvas = self.canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        scale = min(width / 360, height / 180) * self.zoom
        x_limit = max(0, (360 * scale - width) / 2)
        y_limit = max(0, (180 * scale - height) / 2)
        x, y = self.offset
        x = max(-x_limit, min(x_limit, x))
        y = max(-y_limit, min(y_limit, y))
        self.offset = (x, y)
        self.bounds = ((width - 360 * scale) / 2 + x, (height - 180 * scale) / 2 + y, scale)
        self.update_scrollbar(self.horizontal_scroll, self.bounds[0], width, 360 * scale)
        self.update_scrollbar(self.vertical_scroll, self.bounds[1], height, 180 * scale)
        self.update_cursor_coordinates()
        return width, height, scale

    def draw_map(self, event=None):
        if self.redraw_job is not None:
            self.root.after_cancel(self.redraw_job)
            self.redraw_job = None
        canvas = self.canvas
        width, height, scale = self.update_viewport()
        self.painted_bounds = self.bounds
        canvas.delete("all")
        canvas.create_rectangle(*self.project(-180, 90), *self.project(180, -90), outline="#a4c2ce")
        for longitude in range(-150, 180, 30):
            canvas.create_line(*self.project(longitude, -90), *self.project(longitude, 90), fill="#c4dce7")
        for latitude in range(-60, 90, 30):
            canvas.create_line(*self.project(-180, latitude), *self.project(180, latitude), fill="#c4dce7")
        west = -180 - self.bounds[0] / scale
        east = west + width / scale
        north = 90 + self.bounds[1] / scale
        south = north - height / scale
        viewport = west, south, east, north
        terrain_enabled = self.show_terrain.get()
        terrain = self.detailed_terrain if self.zoom >= 6 else self.terrain
        outlines = []
        land = self.overview_land if self.zoom < 3 else self.land
        for polygon, bounds in land:
            if not intersects(bounds, viewport):
                continue
            if max(bounds[2] - bounds[0], bounds[3] - bounds[1]) * scale < 1:
                continue
            for index, ring in enumerate(polygon):
                points = self.project_line(ring)
                canvas.create_polygon(points, fill=OCEAN if index else "#eef1e8",
                                      outline="" if terrain_enabled else "#aab7a8")
                if terrain_enabled:
                    outlines.append(points)

        if terrain_enabled:
            self.draw_terrain(terrain, width, height, viewport, outlines)
        else:
            self.request_contours(None)
            self.contour_info.configure(text="")
        water_labels = self.draw_water(terrain, viewport)

        canvas.create_line(0, 0, 0, 0, state="hidden", tags=("surface-layer",))
        self.draw_surface()
        occupied = []
        for minimum_zoom, is_city, _, label, longitude, latitude in self.labels:
            if minimum_zoom > self.zoom:
                break
            x, y = self.project(longitude, latitude)
            if not self.reserve_label(x, y, label, width, height, occupied):
                continue
            if is_city:
                canvas.create_oval(x - 2, y - 8, x + 2, y - 4, fill="#607483", outline="")
                y += 3
            canvas.create_text(x, y, text=label, fill="#46574d", font=("Segoe UI", 9))
        for name, position in water_labels.items():
            x, y = self.project(*position)
            if self.reserve_label(x, y, name, width, height, occupied):
                canvas.create_text(x, y, text=name, fill="#285d77", font=("Segoe UI", 9, "italic"))

        self.draw_points()

    def draw_points(self):
        canvas = self.canvas
        canvas.delete("points")
        selected = self.records.point_id
        for identifier, point in self.records.points.items():
            if not point.located:
                continue
            x, y = self.project(point.longitude, point.latitude)
            radius = 7 if selected == identifier else 5
            tag = f"point-{identifier}"
            color = "#bd422f" if selected == identifier else "#095b72"
            label = canvas.create_text(x + radius + 5, y, text=point.name, anchor="w",
                                       fill=color, font=("Segoe UI", 9, "bold"), tags="points")
            left, top, right, bottom = canvas.bbox(label)
            if right + 2 > canvas.winfo_width() and x - radius - 5 >= right - left:
                canvas.itemconfigure(label, anchor="e")
                canvas.coords(label, x - radius - 5, y)
                left, top, right, bottom = canvas.bbox(label)
            background = canvas.create_rectangle(left - 2, top, right + 2, bottom,
                                                 fill="#fffdf3", outline="", tags="points")
            canvas.tag_lower(background, label)
            canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                               fill=color, outline="white", width=2, tags=(tag, "points", "point-markers"))
        canvas.tag_raise("point-markers")
        if selected is not None:
            canvas.tag_raise(f"point-{selected}")

    @staticmethod
    def reserve_label(x, y, label, width, height, occupied):
        label_width = len(label) * 4
        if not (label_width <= x <= width - label_width and 8 <= y <= height - 8):
            return False
        if any(abs(x - lx) < label_width + lw + 4 and abs(y - ly) < 13 for lx, ly, lw in occupied):
            return False
        occupied.append((x, y, label_width))
        return True

    def draw_terrain(self, terrain, width, height, viewport, outlines):
        step = 2 if self.zoom_refine_job is not None else 1
        key = self.bounds, width, height, step
        if key != self.relief_key:
            relief = terrain.relief_image(self.bounds, width, height, step)
            self.relief_image = None
            if relief is not None:
                x, y, data = relief
                image = tk.PhotoImage(master=self.canvas, data=data, format="png")
                self.relief_image = (x, y, image.zoom(step) if step > 1 else image)
            self.relief_key = key
        if self.relief_image is not None:
            x, y, image = self.relief_image
            self.canvas.create_image(x, y, image=image, anchor="nw")
        for line in outlines:
            self.canvas.create_line(line, fill="#aab7a8")
        west, south, east, north = viewport
        clipped = max(-180, west), max(-90, south), min(180, east), min(90, north)
        online_interval = online_contour_interval(clipped) if self.show_online_contours.get() else None
        request = (clipped, online_interval) if online_interval else None
        self.request_contours(request)
        result = self.contour_result if request and self.contour_result and self.contour_result[0] == request else None
        if result and result[1] is not None:
            lines, spacing = result[1]
            interval = online_interval
            caption = f"{interval} m contours · Mapzen / AWS (~{spacing:.0f} m grid)"
        else:
            lines = terrain.contour_lines(self.zoom, viewport)
            interval = terrain.contour_interval(self.zoom)
            caption = f"{interval:,} m offline contours" if interval else "Zoom in to see elevation contours"
            if result:
                caption += " · Online elevation unavailable"
            elif request:
                caption += " · Loading finer contours"
        self.contour_info.configure(text=caption)
        for elevation, line in lines:
            self.canvas.create_line(self.project_line(line),
                                    fill="#8f735e" if elevation % (interval * 4) == 0 else "#b19b7e")

    def request_contours(self, request):
        if request == self.contour_request:
            return
        self.contour_request = request
        if self.contour_job is not None:
            self.root.after_cancel(self.contour_job)
            self.contour_job = None
        if request is None and self.contour_result and self.contour_result[1] is None:
            self.contour_result = None
        if request and self.contour_future is None and (
                self.contour_result is None or request != self.contour_result[0]):
            self.contour_job = self.root.after(180, self.start_contours)

    def start_contours(self):
        self.contour_job = None
        request = self.contour_request
        if request is None:
            return
        future = Future()
        self.contour_future = future

        def calculate():
            try:
                future.set_result(load_contours(*request))
            except Exception as error:
                future.set_exception(error)

        Thread(target=calculate, daemon=True).start()
        self.root.after(75, self.finish_contours, request, future)

    def finish_contours(self, request, future):
        if not future.done():
            self.root.after(75, self.finish_contours, request, future)
            return
        self.contour_future = None
        if request == self.contour_request:
            try:
                data = future.result()
            except Exception:
                data = None
            self.contour_result = (request, data)
            self.draw_map()
        elif self.contour_request and (self.contour_result is None or self.contour_request != self.contour_result[0]):
            self.contour_job = self.root.after(180, self.start_contours)

    def draw_water(self, terrain, viewport):
        request = tile_request(viewport) if self.show_online_water.get() else None
        self.request_water(request)
        result = self.water_result if request and self.water_result and self.water_result[0] == request else None
        if result is not None and result[1] is not None:
            self.water_info.configure(text="")
            return self.draw_online_water(result[1], viewport)
        if result is not None:
            caption = "Online waterways unavailable · showing offline water"
        elif request is not None:
            caption = "Loading detailed waterways…"
        else:
            caption = ""
        self.water_info.configure(text=caption)
        labels = {}
        west, south, east, north = viewport
        for kind, name, shapes, (longitude, latitude) in terrain.water_features(self.zoom, viewport):
            if kind == "river":
                self.canvas.create_line(self.project_line(shapes[0]), fill="#69a6bf")
            else:
                for index, ring in enumerate(shapes):
                    self.canvas.create_polygon(self.project_line(ring), fill="#d4e3bf" if index else "#b4d8e8",
                                               outline="#78aec4")
            if name and self.zoom >= 10 and west <= longitude <= east and south <= latitude <= north:
                labels.setdefault(name, (longitude, latitude))
        return labels

    def draw_online_water(self, features, viewport):
        labels = {}
        for kind, name, paths, bounds in features:
            if not intersects(bounds, viewport):
                continue
            west, south, east, north = bounds
            location = (west + east) / 2, (south + north) / 2
            if kind == "lake":
                # A bridge traversed in both directions keeps holes in the canvas polygon.
                anchor = paths[0][0]
                outline = [anchor]
                for path in paths:
                    outline.extend(path)
                    outline.append(anchor)
                self.canvas.create_polygon(self.project_line(outline), fill="#b4d8e8", outline="")
            elif kind == "river":
                line = paths[0]
                self.canvas.create_line(self.project_line(line), fill="#69a6bf")
                location = line[len(line) // 2]
            if name and intersects((*location, *location), viewport):
                labels.setdefault(name, location)
        return labels

    def request_water(self, request):
        if request == self.water_request:
            return
        self.water_request = request
        if self.water_job is not None:
            self.root.after_cancel(self.water_job)
            self.water_job = None
        if request is None and self.water_result and self.water_result[1] is None:
            self.water_result = None
        self.queue_water()

    def queue_water(self):
        if self.water_request and self.water_future is None and (
                self.water_result is None or self.water_result[0] != self.water_request):
            self.water_job = self.root.after(160, self.start_water)

    def start_water(self):
        self.water_job = None
        request = self.water_request
        if request is None:
            return
        future = Future()
        self.water_future = future

        def fetch():
            try:
                future.set_result(load_water(*request))
            except Exception as error:
                future.set_exception(error)

        Thread(target=fetch, daemon=True).start()
        self.root.after(75, self.finish_water, request, future)

    def finish_water(self, request, future):
        if not future.done():
            self.root.after(75, self.finish_water, request, future)
            return
        self.water_future = None
        if request == self.water_request:
            try:
                data = future.result()
            except Exception:
                data = None
            self.water_result = (request, data)
            self.draw_map()
        else:
            self.queue_water()

    def selection_changed(self):
        self.canvas.delete("point-tooltip")
        self.sync_calculation_elements()
        if self.map_selection != self.records.point_id:
            self.map_selection = self.records.point_id
            self.draw_points()
        selection = (self.records.point_id, self.records.element_id, self.measurement_revision,
                     self.records.active_date)
        if selection != self.distribution_selection:
            self.distribution_selection = selection
            if not self.playback_selecting and self.average_selection is None and self.index_overlay is None:
                self.stop_playback()
                self.clear_surface()
                self.distribution_job = self.root.after(120, self.calculate_distribution)
        self.refresh_calculate()

    def refresh_calculate(self):
        element_id = self.records.element_id
        point = self.records.points.get(self.records.point_id)
        eligible = (point is not None and point.located and element_id is not None
                    and self.records.active_date is not None)
        can_calculate = eligible and not self.pending and self.playback_days is None
        self.records.calculate_button.state(["!disabled"] if can_calculate else ["disabled"])
        self.play_button.state(["!disabled"] if eligible else ["disabled"])

    def toggle_playback(self):
        if self.playback_days is not None:
            self.stop_playback()
            return
        element = self.records.elements.get(self.records.element_id)
        if element is None:
            return
        by_day = {}
        for measurement in self.store.load_measurements():
            if measurement.name.casefold() == element.name.casefold():
                day = date.fromisoformat(measurement.recorded_at[:10])
                by_day.setdefault(day, []).append(measurement)
        days, values = [], []
        for day, measurements in sorted(by_day.items()):
            readings = numeric_measurements(measurements, element.name)
            points = self.records.points
            located = {identifier: value for identifier, value in readings.items() if points[identifier].located}
            coordinates = {(points[identifier].latitude, (points[identifier].longitude + 180) % 360)
                           for identifier in located}
            if len(coordinates) >= 2:
                days.append(day)
                values.extend(located.values())
        if len(days) < 2:
            self.records.status.set("Playback needs at least two dates with numeric readings at two locations each.")
            return
        self.clear_surface()
        self.records.status.set("")
        self.playback_days = iter(days)
        self.playback_limits = min(values), max(values)
        self.play_button.configure(text="Stop playback")
        self.advance_playback()

    def advance_playback(self):
        self.playback_job = None
        day = next(self.playback_days, None)
        if day is None:
            self.stop_playback()
            return
        self.playback_selecting = True
        try:
            self.records.set_date(day)
        finally:
            self.playback_selecting = False
        self.calculate_distribution()

    def stop_playback(self):
        if self.playback_job is not None:
            self.root.after_cancel(self.playback_job)
            self.playback_job = None
        self.playback_days = self.playback_limits = None
        self.play_button.configure(text="Play dates")
        self.refresh_calculate()

    def clear_distribution(self):
        self.stop_playback()
        self.clear_surface()

    def calculate_averages(self):
        self.invalidate_distributions("average")
        self.averages_loaded = True
        tree = self.average_tree
        selection = tree.selection()
        if self.average_selection is not None:
            self.clear_surface()
        self.average_metrics = self.calculation_elements.copy()
        self.averages = average_measurements(
            reading for reading in self.store.load_measurements()
            if reading.name.casefold() in self.average_metrics
        )
        columns = tuple(f"element:{metric}" for metric in self.average_metrics)
        tree.configure(columns=("point", *columns))
        tree.column("point", width=120, stretch=False)
        for column in columns:
            tree.column(column, width=100, stretch=False, anchor="e")
        if children := tree.get_children():
            tree.delete(*children)
        for point_id, point in sorted(self.records.points.items(), key=lambda item: item[1].name.casefold()):
            values = ["" if (point_id, metric) not in self.averages
                      else format(self.averages[point_id, metric], ".10g") for metric in self.average_metrics]
            tree.insert("", "end", iid=str(point_id), values=(point.name, *values))
        tree.set_sort_columns({"point": ("Point", str.casefold),
                               **{column: (title, numeric_value)
                                  for column, title in zip(columns, self.average_metrics.values())}})
        self.average_status.configure(text="Choose an Element and click Draw IDW."
                                      if self.averages else "No numeric readings to average.")
        if selection and tree.exists(selection[0]):
            tree.selection_set(selection[0])
            tree.focus(selection[0])

    def clear_averages(self):
        self.invalidate_distributions("average")
        if self.average_selection is not None:
            self.clear_surface()
        self.averages_loaded = False
        self.averages.clear()
        self.average_metrics.clear()
        self.average_picker.set("")
        self.average_status.configure(text="Calculate averages, choose an Element, then click Draw IDW.")
        tree = self.average_tree
        if children := tree.get_children():
            tree.delete(*children)
        tree.configure(columns=("point",))
        tree.set_sort_columns({"point": ("Point", str.casefold)})

    def show_average_distribution(self, event=None):
        label = self.average_picker.get()
        if label and not self.show_cached_distribution(("average", label.casefold())):
            self.average_status.configure(text=f"No saved IDW for {label}. Click Draw IDW.")

    def calculate_average_distribution(self):
        metric = self.average_picker.get().casefold()
        if metric not in self.calculation_elements:
            self.average_status.configure(text="Choose an Element to draw its IDW.")
            return
        if not self.averages_loaded:
            self.average_status.configure(text="Click Calculate average before drawing IDW.")
            return
        points = self.records.points.copy()
        values = {identifier: value for (identifier, name), value in self.averages.items()
                  if name == metric and points[identifier].located}
        self.clear_distribution()
        locations = {(points[key].latitude, (points[key].longitude + 180) % 360) for key in values}
        label = self.average_metrics[metric]
        if len(locations) < 2:
            self.average_status.configure(text=f"{label} needs averages at two or more distinct map locations.")
            return
        center = self.records.point_id if self.records.point_id in values else next(iter(values))
        self.average_selection = (center, metric)
        self.average_status.configure(text=f"All dates · Drawing {label} IDW…")
        self.start_distribution(lambda: calculate_value_surface(points, values, center),
                                points[center].name, label, "All dates average", ("average", metric))

    def calculate_distribution(self, element=None):
        if self.distribution_job is not None:
            self.root.after_cancel(self.distribution_job)
            self.distribution_job = None
        if element is None:
            element = self.records.elements.get(self.records.element_id)
        derived_overlay = self.average_selection is not None or self.index_overlay is not None
        if (self.pending and not derived_overlay) or element is None or self.records.active_date is None:
            return
        if derived_overlay:
            self.clear_surface()
        point = self.records.points.get(element.point_id)
        if point is None or not point.located:
            self.legend.configure(text="Set coordinates on the selected Point to show IDW.")
            return
        point_id, metric = element.point_id, element.name
        day = self.records.active_date.isoformat()
        points = self.records.points.copy()
        measurements = [reading for reading in self.store.load_measurements() if reading.recorded_at[:10] == day]
        self.daily_overlay_metric = metric
        cache_key = ("daily", metric.casefold(), day) if self.playback_days is None else None
        self.start_distribution(lambda: calculate_surface(points, measurements, point_id, metric,
                                                          require_selected=False),
                                point.name, metric, cache_key=cache_key)

    def draw_index(self, tab):
        metric = tab.metric_key()
        if metric is None:
            return
        label = tab.columns[metric]
        self.clear_distribution()
        if tab.references.get(label.casefold()) is None:
            tab.status.set(f"{label} has no reference value. Enter one under Reference values…")
            return
        if tab.kind == "enrichment" and tab.sample_fe.get(label.casefold()) is None:
            tab.status.set(f"Enter Sample Fe (%) for {label} under Reference values…")
            return
        if tab.day is None:
            tab.status.set("Click Calculate before drawing IDW.")
            return
        points = self.records.points.copy()
        values = {point_id: scores[metric] for point_id, scores in tab.results.items()
                  if metric in scores and points[point_id].located}
        locations = {(points[point_id].latitude, (points[point_id].longitude + 180) % 360)
                     for point_id in values}
        if len(locations) < 2:
            tab.status.set(f"{label} needs results at two or more distinct map locations.")
            return
        selection = tab.tree.selection()
        center = int(selection[0]) if selection else self.records.point_id
        if center not in values:
            center = next(iter(values))
        self.index_overlay = tab, metric
        tab.status.set(f"{tab.day} · Drawing {label} IDW…")
        self.start_distribution(lambda: calculate_value_surface(points, values, center), tab.title, label,
                                tab.day, (tab, metric))

    def invalidate_distributions(self, scope):
        for key in tuple(self.distribution_cache):
            if key[0] == scope:
                del self.distribution_cache[key]

    def show_cached_distribution(self, key):
        self.clear_distribution()
        cached = self.distribution_cache.get(key)
        if cached is None:
            return False
        future, point_name, label, period, average, index, daily = cached
        if not future.done() or future.exception() is not None:
            return False
        self.average_selection, self.index_overlay, self.daily_overlay_metric = average, index, daily
        self.show_distribution(future, point_name, label, self.measurement_revision,
                               self.distribution_request, period)
        return True

    def start_distribution(self, build_surface, point_name, metric, period=None, cache_key=None):
        self.distribution_request += 1
        request = self.distribution_request
        self.pending = True
        self.refresh_calculate()
        if self.surface is None:
            self.legend.configure(text=f"Calculating {metric} · {period or self.records.active_date}…")
        future = Future()
        if cache_key is not None:
            self.distribution_cache[cache_key] = (future, point_name, metric, period, self.average_selection,
                                                  self.index_overlay, self.daily_overlay_metric)
        color_limits = self.playback_limits

        def calculate():
            try:
                surface = build_surface()
                minimum, maximum = color_limits or (surface.minimum, surface.maximum)
                colors = [[raster_color(value, minimum, maximum) for value in row]
                          for row in surface.rows]
                future.set_result((surface, colors, minimum, maximum))
            except Exception as error:
                future.set_exception(error)

        Thread(target=calculate, daemon=True).start()
        self.root.after(75, self.show_distribution, future, point_name, metric,
                        self.measurement_revision, request, period)

    def show_distribution(self, future, point_name, metric, revision, request, period=None):
        if request != self.distribution_request or revision != self.measurement_revision:
            return
        if not future.done():
            self.root.after(75, self.show_distribution, future, point_name, metric, revision, request, period)
            return
        self.pending = False
        self.refresh_calculate()
        try:
            surface, colors, minimum, maximum = future.result()
        except Exception as error:
            if self.index_overlay is not None:
                self.index_overlay[0].status.set(str(error))
            if self.average_selection is not None:
                self.average_status.configure(text=str(error))
            self.clear_distribution()
            self.legend.configure(text=f"{metric} · {period or self.records.active_date}: {error}")
            return
        focus = (period is not None or self.playback_days is not None) and self.surface is None and self.zoom == 1
        self.surface = surface
        self.surface_colors = colors
        if self.index_overlay is not None:
            tab, _ = self.index_overlay
            tab.status.set(f"{tab.day} · {metric} IDW · {surface.samples} locations")
        if self.average_selection is not None:
            self.average_status.configure(text=f"All dates · {metric} IDW · {surface.samples} locations")
        limits = f"Blue {minimum:g} → Red {maximum:g}" if minimum != maximum else f"Constant value {minimum:g}"
        self.surface_caption = (f"{point_name} · {metric} · {period or self.records.active_date}\n"
                                f"{surface.engine} | {surface.samples} locations\n{limits}")
        self.legend.configure(text=self.surface_caption)
        self.clear_button.state(["!disabled"])
        if focus:
            self.focus_surface(surface)
        else:
            self.canvas.delete("distribution")
            self.draw_surface()
        if self.playback_days is not None and self.playback_job is None:
            self.playback_job = self.root.after(850, self.advance_playback)

    def focus_surface(self, surface):
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        base_scale = min(width / 360, height / 180)
        scale = min(width * 0.8 / (surface.east - surface.west),
                    height * 0.8 / (surface.north - surface.south))
        self.zoom = max(1, min(65536, scale / base_scale))
        scale = self.zoom * base_scale
        longitude = ((surface.west + surface.east) / 2 + 180) % 360 - 180
        self.offset = (-longitude * scale, (surface.south + surface.north) / 2 * scale)
        self.draw_map()

    def clear_surface(self):
        self.distribution_request += 1
        self.average_selection = None
        self.index_overlay = None
        self.daily_overlay_metric = None
        self.canvas.delete("point-tooltip")
        if self.distribution_job is not None:
            self.root.after_cancel(self.distribution_job)
            self.distribution_job = None
        self.pending = False
        self.surface = None
        self.surface_colors = []
        self.legend.configure(text="")
        self.clear_button.state(["disabled"])
        self.canvas.delete("distribution")
        self.surface_images = []
        self.refresh_calculate()

    def draw_surface(self):
        self.surface_images = []
        if self.surface is None:
            return
        surface, canvas = self.surface, self.canvas
        rows = self.surface_colors
        world_left, world_top = self.project(-180, 90)
        world_right, world_bottom = self.project(180, -90)
        for shift in (-360, 0, 360):
            left, top = self.project(surface.west + shift, surface.north)
            right, bottom = self.project(surface.east + shift, surface.south)
            x0, x1 = math.ceil(max(0, world_left, left)), math.ceil(min(canvas.winfo_width(), world_right, right))
            y0, y1 = math.ceil(max(0, world_top, top)), math.ceil(min(canvas.winfo_height(), world_bottom, bottom))
            if x1 <= x0 or y1 <= y0:
                continue
            columns = [int((x - left) * len(rows[0]) / (right - left)) for x in range(x0, x1)]
            row_indices = [int((y - top) * len(rows) / (bottom - top)) for y in range(y0, y1)]
            pixel_rows = {index: b"".join(rows[index][column] for column in columns)
                          for index in set(row_indices)}
            data = png_image(x1 - x0, y1 - y0, (pixel_rows[index] for index in row_indices))
            image = tk.PhotoImage(master=canvas, data=data, format="png")
            self.surface_images.append(image)
            canvas.create_image(x0, y0, image=image, anchor="nw", tags=("distribution",))
        canvas.tag_lower("distribution", "surface-layer")

    def pick_location(self, event):
        if self.records.coordinates is None:
            # Hit-test the click itself; Tk's current item can be lost after a redraw.
            point_id = self.point_at(event.x, event.y)
            if point_id is not None:
                self.records.select_point(point_id)
                return
        longitude, latitude = self.unproject(event.x, event.y)
        if -180 <= longitude <= 180 and -90 <= latitude <= 90:
            self.records.pick_coordinates(latitude, longitude)

    def measurements_changed(self):
        self.measurement_revision += 1
        self.distribution_cache.clear()
        for tab in self.index_tabs:
            if tab.day is not None:
                tab.clear()
        self.selection_changed()
        if self.averages_loaded:
            self.calculate_averages()
        self.schedule_redraw(1)



def main():
    root = tk.Tk()
    basemap = load_basemap(PROJECT / "world-countries.geojson", PROJECT / "world-places.geojson")
    data_dir = PROJECT
    if getattr(sys, "frozen", False):
        if sys.platform == "win32":
            data_dir = Path(os.environ["LOCALAPPDATA"]) / "ElementMap" / "Data"
        elif sys.platform == "darwin":
            data_dir = Path.home() / "Library" / "Application Support" / "ElementMap"

    data_dir.mkdir(parents=True, exist_ok=True)
    store = ElementStore(data_dir / "elements.sqlite3")
    try:
        lake = PROJECT / "boon-tsagaan-lake.geojson"
        terrain = Terrain(PROJECT / "world-physical.json.gz", PROJECT / "world-relief.rgba.gz", lake)
        detailed_terrain = Terrain(PROJECT / "world-physical-detail.json.gz", PROJECT / "world-relief-detail.rgba.gz", lake)
        ElementMap(root, store, basemap, terrain, detailed_terrain)
        root.mainloop()
    finally:
        store.connection.close()


if __name__ == "__main__":
    main()
