# Copyright (c) 2024 UP-MSI COASTER TEAM.
# QSCAT Plugin — GPL-3.0 license

"""Compare two result files written by tests/test_regression_aringay.py.

Usage: python tests/compare_results.py qgis3.json qgis4.json

Pure Python (no QGIS needed). Exits with status 1 if the results differ
beyond the tolerances below.

Tolerances:
- Coordinates and intersection distances: 1e-6 m. Different QGIS releases
  ship different GEOS/PROJ builds, so bit-identical floats are not
  guaranteed; one micrometre is far below any shoreline uncertainty.
- Statistics: QSCAT rounds them to 2 decimals, so a sub-micrometre
  difference can flip the last digit. Differences up to 0.01 are reported
  as rounding flips (warnings); anything larger fails.
- Counts and trend labels must match exactly.
"""

import json
import sys

GEOM_TOL = 1e-6
ROUND_TOL = 0.01 + 1e-9


def compare(a, b):
    errors, warnings = [], []

    for name in sorted(set(a["baselines"]) | set(b["baselines"])):
        if name not in a["baselines"] or name not in b["baselines"]:
            errors.append(f"{name}: present in only one file")
            continue
        ra, rb = a["baselines"][name], b["baselines"][name]

        if len(ra["transects"]) != len(rb["transects"]):
            errors.append(
                f"{name}: transect count {len(ra['transects'])} != {len(rb['transects'])}"
            )
        else:
            worst = 0.0
            for ta, tb in zip(ra["transects"], rb["transects"]):
                for pa, pb in zip(ta, tb):
                    worst = max(worst, abs(pa[0] - pb[0]), abs(pa[1] - pb[1]))
            if worst > GEOM_TOL:
                errors.append(f"{name}: transect coordinates differ by {worst:.3g} m")

        ia, ib = ra["intersections"], rb["intersections"]
        if len(ia) != len(ib):
            errors.append(
                f"{name}: transects intersecting all shorelines {len(ia)} != {len(ib)}"
            )
        else:
            worst = 0.0
            for k, (xa, xb) in enumerate(zip(ia, ib)):
                if set(xa) != set(xb):
                    errors.append(f"{name}: transect {k + 1} years differ")
                    continue
                for year in xa:
                    for key in ("distance", "x", "y"):
                        worst = max(worst, abs(xa[year][key] - xb[year][key]))
            if worst > GEOM_TOL:
                errors.append(f"{name}: intersections differ by {worst:.3g} m")

        for stat in sorted(set(ra["stats"]) | set(rb["stats"])):
            sa, sb = ra["stats"].get(stat, []), rb["stats"].get(stat, [])
            if len(sa) != len(sb):
                errors.append(f"{name} {stat}: row count {len(sa)} != {len(sb)}")
                continue
            flips = 0
            for k, (rowa, rowb) in enumerate(zip(sa, sb)):
                for field in rowa:
                    va, vb = rowa[field], rowb.get(field)
                    if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                        diff = abs(va - vb)
                        if diff > ROUND_TOL:
                            errors.append(
                                f"{name} {stat} transect {k + 1} {field}: {va} != {vb}"
                            )
                        elif diff > 0:
                            flips += 1
                    elif va != vb:
                        errors.append(
                            f"{name} {stat} transect {k + 1} {field}: {va!r} != {vb!r}"
                        )
            if flips:
                warnings.append(f"{name} {stat}: {flips} value(s) differ by one rounding step (0.01)")

    return errors, warnings


def main(path_a, path_b):
    with open(path_a) as fa, open(path_b) as fb:
        a, b = json.load(fa), json.load(fb)
    print(f"A: QGIS {a['qgis_version']}  ({path_a})")
    print(f"B: QGIS {b['qgis_version']}  ({path_b})")
    for name in sorted(a["baselines"]):
        r = a["baselines"][name]
        print(
            f"  {name}: {len(r['transects'])} transects, "
            f"{len(r['intersections'])} intersecting all shorelines"
        )
    errors, warnings = compare(a, b)
    for w in warnings:
        print(f"WARNING: {w}")
    for e in errors[:50]:
        print(f"ERROR: {e}")
    if errors:
        print(f"FAILED: {len(errors)} difference(s)")
        return 1
    print("OK: results match")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
