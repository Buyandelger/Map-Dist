import tkinter as tk
from tkinter import ttk

from distribution import calculate_overlap_surface


class DuplicationTab:
    def __init__(self, notebook, app):
        self.app = app
        self.store = app.store
        self.project_id = self.store.project_id
        self.project_keys = ()
        self.date_keys = ()
        self.points = {}

        self.frame = frame = ttk.Frame(notebook, padding=5)
        notebook.add(frame, text="Duplication")
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(1, weight=1)
        ttk.Label(frame, text="Project").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.project_picker = ttk.Combobox(frame, state="readonly")
        self.project_picker.grid(row=0, column=1, columnspan=2, sticky="ew", pady=(0, 4))
        self.project_picker.bind("<<ComboboxSelected>>", self.select_project)

        ttk.Label(frame, text="Dates").grid(row=1, column=0, sticky="nw", padx=(0, 8))
        self.dates = tk.Listbox(frame, selectmode="extended", exportselection=False, height=5)
        self.dates.grid(row=1, column=1, sticky="nsew")
        self.dates.bind("<<ListboxSelect>>", self.selection_changed)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.dates.yview)
        scroll.grid(row=1, column=2, sticky="ns")
        self.dates.configure(yscrollcommand=scroll.set)
        ttk.Label(frame, text="Ctrl-click or Shift-click to select multiple dates.").grid(
            row=2, column=1, columnspan=2, sticky="w", pady=(3, 0),
        )
        actions = ttk.Frame(frame)
        actions.grid(row=3, column=1, columnspan=2, sticky="w", pady=(4, 0))
        self.calculate_button = ttk.Button(actions, text="Calculate", command=self.calculate)
        self.calculate_button.pack(side="left")
        ttk.Button(actions, text="Clear", command=self.clear).pack(side="left", padx=(5, 0))
        self.refresh()

    def selected_dates(self):
        return tuple(self.date_keys[index] for index in self.dates.curselection())

    def refresh(self, changed_project=None):
        projects = self.store.load_projects()
        self.project_keys = tuple(projects)
        self.project_picker.configure(values=tuple(project.name for project in projects.values()))
        self.project_picker.current(self.project_keys.index(self.project_id))
        if changed_project not in (None, self.project_id):
            return
        dates = self.store.load_dates(project_id=self.project_id)
        new_keys = tuple(dates)
        if new_keys != self.date_keys or tuple(self.dates.get(0, "end")) != tuple(map(str, dates.values())):
            selected = set(self.selected_dates())
            self.date_keys = new_keys
            self.dates.delete(0, "end")
            if dates:
                self.dates.insert("end", *map(str, dates.values()))
                for index, identifier in enumerate(self.date_keys):
                    if identifier in selected:
                        self.dates.selection_set(index)
                if not self.dates.curselection():
                    self.dates.selection_set(0)
        self.load_points()
        if changed_project == self.project_id:
            self.app.invalidate_distributions("duplication")

    def load_points(self):
        visible = set().union(*(self.store.point_ids_for_date(key) for key in self.selected_dates()))
        self.points = {key: point for key, point in self.store.load_points(project_id=self.project_id).items()
                       if key in visible}
        self.calculate_button.state(["!disabled"] if self.selected_dates() else ["disabled"])

    def select_project(self, event=None):
        self.project_id = self.project_keys[self.project_picker.current()]
        self.refresh()
        self.clear()
        self.app.draw_points()

    def selection_changed(self, event=None):
        self.load_points()
        self.clear()
        self.app.draw_points()

    def calculate(self):
        dates = self.store.load_dates(project_id=self.project_id)
        days = {dates[key].isoformat() for key in self.selected_dates()}
        if not days:
            return
        points = self.points.copy()
        readings = tuple(reading for reading in self.store.load_measurements(project_id=self.project_id)
                         if reading.recorded_at in days and reading.point_id in points)

        def build(cancelled):
            surface = calculate_overlap_surface(points, readings, cancelled)
            if surface is None:
                return {}, []
            return {("duplication", "overlap"): self.app.encode_surface(surface, 0, 1)}, []

        self.app.start_overlay_work("duplication", build)

    def clear(self):
        self.app.invalidate_distributions("duplication")
        if self.app.active_scope() == "duplication":
            self.app.clear_surface()
