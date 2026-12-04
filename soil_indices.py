from math import isfinite, log2

from distribution import numeric_measurements


REFERENCE_ELEMENTS = ("as", "cd", "cr", "pb", "co", "cu", "mo", "ni", "sr", "v", "zn")
BACKGROUND = dict(zip(REFERENCE_ELEMENTS, (
    62.54796126939388, 1, 27.650300624278945, 17.142010504763579,
    10.646213875670918, 27.0129762790231, 2.6425436988547482,
    13.995946386207647, 399.90479901190633, 61.826845091297066, 99.641419922366637,
)))

# Defaults are the input cells in Sheet1 of only calculations.xlsx.
INDEX_SETTINGS = {
    "contamination": (
        "Бохирдлын зэрэг", "MNS5850:2019",
        dict(zip(REFERENCE_ELEMENTS, (20, 3, 150, 100, 50, 100, 5, 150, 800, 150, 300))),
        {},
    ),
    "geo": (
        "Гео-хуримтлалын индекс", "Workbook background",
        BACKGROUND, {"Scale divisor": 1.5},
    ),
    "enrichment": (
        "Баяжилт/хуримтлалын индекс", "Workbook background and Fe units",
        BACKGROUND, {"Fe background (mg/kg)": 91550.231189946062, "Fe conversion": 10000},
    ),
    "risk": (
        "Экологийн эрсдэл", "Workbook toxic factors",
        {"as": 10, "cd": 30, "cr": 2, "pb": 5, "cu": 5, "ni": 5, "zn": 1}, {},
    ),
}


def calculate_indices(kind, measurements, day, references, fixed, *, sample_fe=None):
    elements = tuple(element for element, reference in references.items() if reference is not None)
    if kind == "enrichment":
        iron = {element: value * fixed["Fe conversion"]
                for element, value in (sample_fe or {}).items() if value is not None and value > 0}
        elements = tuple(element for element in elements
                         if element in iron and isfinite(iron[element]) and iron[element] > 0)
    daily = [reading for reading in measurements if reading.recorded_at[:10] == day]
    by_point = {}
    for element in elements:
        for point_id, value in numeric_measurements(daily, element).items():
            by_point.setdefault(point_id, {})[element] = value
    results = {}
    for point_id, readings in by_point.items():
        scores = {}
        for element in elements:
            if element not in readings:
                continue
            concentration = readings[element]
            if kind == "contamination":
                value = 1 + concentration / references[element]
            elif kind == "geo":
                argument = concentration / fixed["Scale divisor"] * references[element]
                if argument <= 0:
                    continue
                value = log2(argument)
            elif kind == "enrichment":
                if element == "fe":
                    concentration *= fixed["Fe conversion"]
                value = (concentration / iron[element]) * (fixed["Fe background (mg/kg)"] / references[element])
            else:
                value = concentration * references[element]
            if isfinite(value):
                scores[f"element:{element}"] = value
        if scores:
            results[point_id] = scores
    return results
