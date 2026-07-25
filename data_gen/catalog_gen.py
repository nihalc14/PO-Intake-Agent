"""Generates a synthetic 300-SKU pipe-fitting catalog with deliberate
near-duplicate clusters (same product+size, differing only in one
distinguishing attribute) so description-only matching has genuine
ambiguity to escalate on.
"""
import itertools
import json
import random
from pathlib import Path

random.seed(42)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

PRODUCT_TYPES = [
    ("elbow_90", "90° Elbow", 8.0),
    ("elbow_45", "45° Elbow", 7.5),
    ("tee", "Tee", 10.0),
    ("coupling", "Coupling", 5.0),
    ("union", "Union", 9.0),
    ("reducer", "Reducer", 6.5),
    ("cap", "Cap", 3.5),
    ("plug", "Plug", 3.0),
    ("nipple", "Nipple", 4.0),
    ("ball_valve", "Ball Valve", 28.0),
    ("gate_valve", "Gate Valve", 34.0),
    ("check_valve", "Check Valve", 31.0),
    ("flange", "Flange", 15.0),
]

SIZES = ["1/2in", "3/4in", "1in", "1-1/4in", "1-1/2in", "2in", "3in", "4in"]
SIZE_LABELS = {
    "1/2in": '1/2"', "3/4in": '3/4"', "1in": '1"', "1-1/4in": '1-1/4"',
    "1-1/2in": '1-1/2"', "2in": '2"', "3in": '3"', "4in": '4"',
}
SIZE_INDEX = {s: i for i, s in enumerate(SIZES)}

# Per-material valid thread types, pressure ratings, and schedules.
# Two thread_type options per material (and, for steels, multiple
# pressure ratings) are the deliberate source of near-duplicate SKUs:
# the same product_type + material + size will appear multiple times,
# distinguished only by thread_type or pressure_rating.
MATERIAL_PROFILES = {
    "brass": {
        "label": "Brass",
        "thread_types": ["npt", "compression"],
        "pressure_ratings": ["class_125", "class_150"],
        "schedules": [None],
        "price_mult": 1.4,
    },
    "pvc": {
        "label": "PVC",
        "thread_types": ["socket", "npt"],
        "pressure_ratings": ["class_125", None],
        "schedules": ["sch40", "sch80"],
        "price_mult": 0.6,
    },
    "copper": {
        "label": "Copper",
        "thread_types": ["sweat", "compression"],
        "pressure_ratings": [None],
        "schedules": [None],
        "price_mult": 1.7,
    },
    "stainless_steel": {
        "label": "Stainless Steel",
        "thread_types": ["npt", "flanged"],
        "pressure_ratings": ["class_150", "class_300", "class_600"],
        "schedules": ["sch10", "sch40", "sch80"],
        "price_mult": 2.6,
    },
    "carbon_steel": {
        "label": "Carbon Steel",
        "thread_types": ["npt", "flanged"],
        "pressure_ratings": ["class_150", "class_300", "class_600"],
        "schedules": ["sch40", "sch80"],
        "price_mult": 1.3,
    },
    "galvanized_steel": {
        "label": "Galvanized Steel",
        "thread_types": ["npt"],
        "pressure_ratings": ["class_150"],
        "schedules": ["sch40"],
        "price_mult": 1.5,
    },
}

THREAD_LABELS = {
    "npt": "NPT", "bsp": "BSP", "compression": "Compression",
    "sweat": "Sweat/Solder", "flanged": "Flanged", "socket": "Socket",
}
PRESSURE_LABELS = {
    "class_125": "Class 125", "class_150": "Class 150",
    "class_300": "Class 300", "class_600": "Class 600",
}
SCHEDULE_LABELS = {"sch10": "Schedule 10", "sch40": "Schedule 40", "sch80": "Schedule 80"}

MOQ_BASE = {
    "ball_valve": 1, "gate_valve": 1, "check_valve": 1, "flange": 2,
    "elbow_90": 10, "elbow_45": 10, "tee": 10, "coupling": 20,
    "union": 10, "reducer": 10, "cap": 20, "plug": 20, "nipple": 20,
}
LEAD_TIME_BASE = {
    "ball_valve": 10, "gate_valve": 14, "check_valve": 12, "flange": 7,
    "elbow_90": 3, "elbow_45": 3, "tee": 4, "coupling": 2,
    "union": 4, "reducer": 3, "cap": 2, "plug": 2, "nipple": 2,
}

PT_CODE = {
    "elbow_90": "EL90", "elbow_45": "EL45", "tee": "TEE", "coupling": "CPL",
    "union": "UNI", "reducer": "RED", "cap": "CAP", "plug": "PLG",
    "nipple": "NIP", "ball_valve": "BVL", "gate_valve": "GVL",
    "check_valve": "CVL", "flange": "FLG",
}
MAT_CODE = {
    "brass": "BRS", "pvc": "PVC", "copper": "CU", "stainless_steel": "SS",
    "carbon_steel": "CS", "galvanized_steel": "GAL",
}
SIZE_CODE = {
    "1/2in": "050", "3/4in": "075", "1in": "100", "1-1/4in": "125",
    "1-1/2in": "150", "2in": "200", "3in": "300", "4in": "400",
}
THREAD_CODE = {
    "npt": "NPT", "bsp": "BSP", "compression": "CMP", "sweat": "SWT",
    "flanged": "FLD", "socket": "SOK",
}


def build_description(pt_label, mat_label, size, thread, pressure, schedule):
    parts = [SIZE_LABELS[size], mat_label, pt_label]
    if thread:
        parts.append(THREAD_LABELS[thread])
    if pressure:
        parts.append(PRESSURE_LABELS[pressure])
    if schedule:
        parts.append(SCHEDULE_LABELS[schedule])
    return ", ".join(parts)


def generate_catalog(target_count=300):
    combos = []
    for (pt_key, pt_label, base_price), size, material in itertools.product(
        PRODUCT_TYPES, SIZES, MATERIAL_PROFILES.keys()
    ):
        profile = MATERIAL_PROFILES[material]
        for thread, pressure, schedule in itertools.product(
            profile["thread_types"], profile["pressure_ratings"], profile["schedules"]
        ):
            combos.append((pt_key, pt_label, base_price, size, material, thread, pressure, schedule))

    random.shuffle(combos)
    chosen = combos[:target_count]
    chosen.sort(key=lambda c: (PT_CODE[c[0]], c[3], MAT_CODE[c[4]]))

    catalog = []
    seq = 0
    for pt_key, pt_label, base_price, size, material, thread, pressure, schedule in chosen:
        seq += 1
        profile = MATERIAL_PROFILES[material]
        size_mult = 1.0 + SIZE_INDEX[size] * 0.35
        price = round(base_price * profile["price_mult"] * size_mult * random.uniform(0.92, 1.08), 2)

        pressure_code = pressure.replace("class_", "CL") if pressure else "NA"
        sku_code = (
            f"{PT_CODE[pt_key]}-{MAT_CODE[material]}-{SIZE_CODE[size]}-"
            f"{THREAD_CODE[thread]}-{pressure_code}-{seq:03d}"
        )

        catalog.append({
            "sku_code": sku_code,
            "description": build_description(
                pt_label, profile["label"], size, thread, pressure, schedule
            ),
            "product_type": pt_key,
            "material": material,
            "thread_type": thread,
            "pressure_rating": pressure,
            "size": size,
            "schedule": schedule,
            "unit_of_measure": "EA",
            "moq": MOQ_BASE[pt_key],
            "list_price": price,
            "lead_time_days": LEAD_TIME_BASE[pt_key] + (SIZE_INDEX[size] // 3),
        })

    return catalog


def main():
    catalog = generate_catalog(300)
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    out_path = FIXTURES_DIR / "catalog.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2)

    # Report ambiguity clusters: same product_type + size + material with
    # 2+ SKUs differing only in thread/pressure/schedule.
    clusters = {}
    for item in catalog:
        key = (item["product_type"], item["size"], item["material"])
        clusters.setdefault(key, []).append(item["sku_code"])
    ambiguous = {k: v for k, v in clusters.items() if len(v) > 1}
    print(f"Wrote {len(catalog)} SKUs to {out_path}")
    print(f"{len(ambiguous)} product+size+material clusters have 2+ SKUs (ambiguity source)")


if __name__ == "__main__":
    main()
