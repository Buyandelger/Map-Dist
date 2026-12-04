import tkinter as tk
from tkinter import messagebox, ttk

from distribution import numeric_value
from record_panel import SortableTree
from soil_indices import INDEX_SETTINGS, calculate_indices


class IndexTab:
    def __init__(self, notebook, kind, app):
        self.app = app
        self.kind = kind
        self.title, self.reference_title, defaults, fixed = INDEX_SETTINGS[kind]
        self.references = defaults.copy()
        self.fixed = fixed.copy()
        self.sample_fe = {}
        self.elements = {}
        self.columns = {}
        self.results = {}
        self.day = None
        self.dialog = None
        frame = ttk.Frame(notebook, padding=5)
        notebook.add(frame, text=self.title)
        actions = ttk.Frame(frame)
        actions.pack(fill="x")
        for text, command in (("Calculate", self.calculate), ("Clear", self.clear),
                              ("Reference values…", self.edit_reference)):
            ttk.Button(actions, text=text, command=command).pack(side="left", padx=(0, 5))
        self.metric = tk.StringVar(master=frame)
        self.metric_picker = ttk.Combobox(actions, textvariable=self.metric, state="readonly", width=18)
        self.metric_picker.pack(side="left", padx=(5, 4))
        self.metric_picker.bind("<<ComboboxSelected>>", self.show_selected)
        self.draw_button = ttk.Button(actions, text="Draw IDW", command=self.draw_selected, state="disabled")
        self.draw_button.pack(side="left")
        self.status = tk.StringVar(master=frame, value="Select a date, then click Calculate.")
        ttk.Label(frame, textvariable=self.status).pack(anchor="w")
        table = ttk.Frame(frame)
        table.pack(fill="both", expand=True)
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = SortableTree(table, columns=("point",), show="headings", height=5, selectmode="browse")
        self.tree.column("point", width=120, anchor="w", stretch=False)
        self.tree.set_sort_columns({"point": ("Point", str.casefold)})
        self.tree.grid(row=0, column=0, sticky="nsew")
        horizontal = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        vertical = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        horizontal.grid(row=1, column=0, sticky="ew")
        vertical.grid(row=0, column=1, sticky="ns")
        self.tree.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)

    def sync_elements(self, elements):
        if self.elements == elements:
            return
        previous_metric = self.metric_key()
        self.elements = elements
        self.columns = {f"element:{key}": name for key, name in elements.items()}
        self.tree.configure(columns=("point", *self.columns))
        self.tree.column("point", width=120, anchor="w", stretch=False)
        for column in self.columns:
            self.tree.column(column, width=100, anchor="e", stretch=False)
        self.tree.set_sort_columns({"point": ("Point", str.casefold),
                                    **{key: (name, numeric_value) for key, name in self.columns.items()}})
        self.metric_picker.configure(values=tuple(self.columns.values()))
        self.metric.set(self.columns.get(previous_metric, ""))

    def metric_key(self):
        label = self.metric.get()
        return next((key for key, name in self.columns.items() if name == label), None)

    def show_selected(self, event=None):
        metric = self.metric_key()
        if metric is not None and not self.app.show_cached_distribution((self, metric)):
            self.status.set(f"No saved IDW for {self.columns[metric]}. Click Draw IDW.")

    def draw_selected(self):
        if self.metric_key() is None:
            self.status.set("Choose an Element to draw its IDW.")
            return
        date = self.app.records.active_date
        if date is None:
            self.status.set("Select a date to draw IDW.")
            return
        if self.day != date.isoformat():
            self.status.set("Click Calculate for the selected date before drawing IDW.")
            return
        self.app.draw_index(self)

    def clear(self):
        self.app.invalidate_distributions(self)
        if self.app.index_overlay is not None and self.app.index_overlay[0] is self:
            self.app.clear_surface()
        self.day = None
        self.results.clear()
        if rows := self.tree.get_children():
            self.tree.delete(*rows)
        self.draw_button.state(["disabled"])
        self.status.set("Select a date, then click Calculate.")

    def calculate(self):
        self.clear()
        date = self.app.records.active_date
        if date is None:
            return
        self.day = date.isoformat()
        measurements = self.app.store.load_measurements()
        references = {element: self.references.get(element) for element in self.elements}
        self.results = calculate_indices(self.kind, measurements, self.day, references, self.fixed,
                                         sample_fe=self.sample_fe)
        missing = sum(value is None for value in references.values())
        reference_hint = f" · {missing} without reference values" if missing else ""
        if self.kind == "enrichment":
            missing_fe = sum(self.sample_fe.get(element) is None for element in self.elements)
            if missing_fe:
                reference_hint += f" · {missing_fe} missing Sample Fe (%) under Reference values…"
        for point_id, scores in self.results.items():
            point = self.app.records.points[point_id]
            values = [format(scores[column], ".10g") if column in scores else "" for column in self.columns]
            self.tree.insert("", "end", iid=str(point_id), values=(point.name, *values))
        self.tree.apply_sort()
        if self.results:
            self.draw_button.state(["!disabled"])
            self.status.set(f"{self.day} · {len(self.results)} Points{reference_hint}")
        else:
            self.status.set(f"{self.day} · No calculable results{reference_hint}.")

    def edit_reference(self):
        if self.dialog is not None:
            self.dialog.lift()
            return
        dialog = self.dialog = tk.Toplevel(self.app.root)
        dialog.title(self.reference_title)
        dialog.transient(self.app.root)
        form = ttk.Frame(dialog, padding=12)
        form.pack(fill="both", expand=True)
        ttk.Label(form, text="Enter a positive reference value for each Element you want to calculate.").pack(
            anchor="w", pady=(0, 8))
        viewport = ttk.Frame(form)
        viewport.pack(fill="both", expand=True)
        canvas = tk.Canvas(viewport, width=420, height=300, highlightthickness=0)
        scrollbar = ttk.Scrollbar(viewport, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        fields = ttk.Frame(canvas)
        canvas.create_window(0, 0, anchor="nw", window=fields)
        fields.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        fixed_entries, element_entries, fe_entries = {}, {}, {}
        enrichment = self.kind == "enrichment"
        if enrichment:
            for column, name in enumerate(("Element", "Background", "Sample Fe (%)")):
                ttk.Label(fields, text=name).grid(row=len(self.fixed), column=column, sticky="w")
        for group, labels, values in ((fixed_entries, dict(zip(self.fixed, self.fixed)), self.fixed),
                                      (element_entries, self.elements, self.references)):
            for key, name in labels.items():
                row = len(fixed_entries) + len(element_entries)
                if enrichment and group is element_entries:
                    row += 1
                ttk.Label(fields, text=name).grid(row=row, column=0, sticky="w", padx=(0, 8))
                value = values.get(key)
                variable = tk.StringVar(master=dialog, value="" if value is None else str(value))
                ttk.Entry(fields, textvariable=variable, width=21).grid(row=row, column=1, sticky="ew")
                group[key] = variable
                if enrichment and group is element_entries:
                    fe = self.sample_fe.get(key)
                    variable = tk.StringVar(master=dialog, value="" if fe is None else str(fe))
                    ttk.Entry(fields, textvariable=variable, width=16).grid(row=row, column=2, padx=(8, 0))
                    fe_entries[key] = variable

        def close():
            self.dialog = None
            dialog.destroy()

        def save():
            fixed_values, element_values, fe_values = {}, {}, {}
            for source, target, required in ((fixed_entries, fixed_values, True),
                                             (element_entries, element_values, False),
                                             (fe_entries, fe_values, False)):
                for key, variable in source.items():
                    text = variable.get().strip()
                    value = numeric_value(text)
                    if (required or text) and (value is None or value <= 0):
                        messagebox.showerror(self.reference_title, "Enter positive numbers for reference values.",
                                             parent=dialog)
                        return
                    target[key] = value
            self.fixed = fixed_values
            self.references.update(element_values)
            self.sample_fe.update(fe_values)
            self.clear()
            close()

        buttons = ttk.Frame(form)
        buttons.pack(anchor="e", pady=(8, 0))
        ttk.Button(buttons, text="Cancel", command=close).pack(side="left", padx=(0, 5))
        ttk.Button(buttons, text="Save", command=save).pack(side="left")
        dialog.protocol("WM_DELETE_WINDOW", close)
        dialog.bind("<Escape>", lambda event: close())
        dialog.grab_set()
