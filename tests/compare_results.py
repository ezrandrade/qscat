# Copyright (c) 2024 UP-MSI COASTER TEAM.
# QSCAT Plugin — GPL-3.0 license

"""Compare two result files written by tests/test_regression_aringay.py.

Usage: python tests/compare_results.py qgis3.json qgis4.json

Pure Python (no QGIS needed). Exits with status 1 if the results differ
beyond the tolerances below. Every value in the files is compared.

Tolerances:
- Unrounded floats (coordinates, distances, areas, forecasts):
  |a - b| <= max(1e-6, 1e-9 * |a|). Different QGIS releases ship
  different GEOS/PROJ builds, so bit-identical floats are not guaranteed;
  one micrometre is far below any shoreline uncertainty.
- Values QSCAT rounds to 2 decimals (shoreline change statistics and the
  area change attribute fields): a sub-micrometre difference can flip the
  last digit, so differences up to 0.01 are reported as rounding flips
  (warnings); anything larger fails.
- Counts, list lengths, keys, strings (e.g. trends) must match exactly.
"""

import json
import sys

ABS_TOL = 1e-6
REL_TOL = 1e-9
ROUND_TOL = 0.01 + 1e-9

# Top-level sections (per baseline) whose numeric values QSCAT rounds to
# 2 decimals. Keys starting with "_" inside them are unrounded extras.
ROUNDED_SECTIONS = {"stats", "area_change"}


class Diff:
    def __init__(self):
        self.errors = []
        self.flips = {}
        self.worst = {}

    def compare(self, a, b, path, rounded):
        where = "/".join(path)
        if isinstance(a, dict) and isinstance(b, dict):
            if set(a) != set(b):
                self.errors.append(f"{where}: keys differ: {sorted(set(a) ^ set(b))}")
            for key in sorted(set(a) & set(b)):
                self.compare(
                    a[key],
                    b[key],
                    path + [str(key)],
                    rounded and not str(key).startswith("_"),
                )
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                self.errors.append(f"{where}: length {len(a)} != {len(b)}")
                return
            for i, (xa, xb) in enumerate(zip(a, b)):
                self.compare(xa, xb, path + [str(i + 1)], rounded)
        elif _is_number(a) and _is_number(b):
            diff = abs(a - b)
            section = "/".join(path[:2])
            self.worst[section] = max(self.worst.get(section, 0.0), diff)
            if rounded:
                if diff > ROUND_TOL:
                    self.errors.append(f"{where}: {a} != {b}")
                elif diff > 0:
                    self.flips[section] = self.flips.get(section, 0) + 1
            elif diff > max(ABS_TOL, REL_TOL * abs(a)):
                self.errors.append(f"{where}: {a!r} != {b!r} (diff {diff:.3g})")
        elif a != b:
            self.errors.append(f"{where}: {a!r} != {b!r}")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def compare(a, b):
    diff = Diff()
    names = sorted(set(a["baselines"]) | set(b["baselines"]))
    for name in names:
        if name not in a["baselines"] or name not in b["baselines"]:
            diff.errors.append(f"{name}: present in only one file")
            continue
        ra, rb = a["baselines"][name], b["baselines"][name]
        if set(ra) != set(rb):
            diff.errors.append(f"{name}: sections differ: {sorted(set(ra) ^ set(rb))}")
        for section in sorted(set(ra) & set(rb)):
            diff.compare(
                ra[section], rb[section], [name, section], section in ROUNDED_SECTIONS
            )
    return diff


def main(path_a, path_b):
    with open(path_a) as fa, open(path_b) as fb:
        a, b = json.load(fa), json.load(fb)
    print(f"A: QGIS {a['qgis_version']}  ({path_a})")
    print(f"B: QGIS {b['qgis_version']}  ({path_b})")
    for name in sorted(a["baselines"]):
        r = a["baselines"][name]
        line = (
            f"  {name}: {len(r['transects'])} transects, "
            f"{len(r['intersections'])} intersecting all shorelines"
        )
        if "area_change" in r:
            line += f", {len(r['area_change'])} area change polygons"
        if "forecasting" in r:
            line += f", forecasts for {', '.join(sorted(r['forecasting']))} years"
        print(line)

    diff = compare(a, b)
    print("Largest absolute difference per section:")
    for section, worst in sorted(diff.worst.items()):
        print(f"  {section}: {worst:.3g}")
    for section, n in sorted(diff.flips.items()):
        print(f"WARNING: {section}: {n} value(s) differ by one rounding step (0.01)")
    for e in diff.errors[:50]:
        print(f"ERROR: {e}")
    if diff.errors:
        print(f"FAILED: {len(diff.errors)} difference(s)")
        return 1
    print("OK: results match")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
