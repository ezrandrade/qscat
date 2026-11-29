# Copyright (c) 2024 UP-MSI COASTER TEAM.
# QSCAT Plugin — GPL-3.0 license

"""End-to-end numerical regression on the Aringay research dataset.

Runs, without the GUI, on data/research/aringay-sfc-shoreline-baseline.zip:
transect casting, transect-shoreline intersections, all shoreline change
statistics (SCE, NSM, EPR, LRR, WLR), area change (from the NSM layer, on a
polygon enclosing all transects) and Kalman filter forecasting (10 and 20
years).

If the environment variable QSCAT_RESULTS_OUT is set, the results are
written there as JSON. CI runs this test on QGIS 3 and QGIS 4 and compares
both files with tests/compare_results.py, to check that porting to Qt6 /
QGIS 4 did not change any result.
"""

import json
import math
import os
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from qgis.core import (
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsMapLayerComboBox
from qgis.testing import start_app

from qscat.core.compat import FieldType
from qscat.core.constants import Statistic
from qscat.core.intersections import load_all_years_intersections
from qscat.core.layer import load_shorelines, load_transects
from qscat.core.tabs.area_change import polygon as area_polygon
from qscat.core.tabs.area_change.main import compute_area_change_stats
from qscat.core.tabs.forecasting import ForecastTimePeriods, GetForecastTask
from qscat.core.tabs.shoreline_change import (
    GetTransectsIntersectionsTask,
    ShorelineChange,
)
from qscat.core.tabs.transects import cast_transects
from qscat.core.utils.date import convert_to_decimal_year

start_app()

DATA_ZIP = (
    Path(__file__).parent.parent
    / "data"
    / "research"
    / "aringay-sfc-shoreline-baseline.zip"
)
STATS = [Statistic.SCE, Statistic.NSM, Statistic.EPR, Statistic.LRR, Statistic.WLR]

# Baselines 1 and 2 run south to north, offshore (west) of the shorelines,
# with land on their right. Shoreline distances are below ~1.2 km.
BASELINES = ["Baseline1", "Baseline2"]
TRANSECTS_INPUTS = {
    "layer_output_name": "regression_transects",
    "is_by_transect_spacing": True,
    "is_by_number_of_transects": False,
    "by_transect_spacing": "50",
    "by_number_of_transects": "0",
    "length": "2000",
    "smoothing_distance": "500",
}
CONFIDENCE_INTERVAL = 99.7
DEFAULT_DATA_UNC = 15.0
FORECAST_PERIODS = [ForecastTimePeriods.TEN_YEARS, ForecastTimePeriods.TWENTY_YEARS]
# Margin (m) of the area change polygon around the bounding box of the
# clipped NSM transects
AREA_POLYGON_MARGIN = 100.0


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("aringay")
    with zipfile.ZipFile(DATA_ZIP) as zf:
        zf.extractall(out)
    return out / "Shorelines and Baselines"


def load_ogr(path, name):
    layer = QgsVectorLayer(str(path), name, "ogr")
    assert layer.isValid(), f"Could not load {path}"
    return layer


def shorelines_mm_yyyy(source):
    """Copy the shorelines to a memory layer with QSCAT's mm/yyyy date format.

    The dataset stores DSAS dates (mm/dd/yyyy); QSCAT expects mm/yyyy.
    """
    layer = QgsVectorLayer(
        f"MultiLineString?crs={source.crs().authid()}", "shorelines", "memory"
    )
    if not layer.crs().isValid():
        layer.setCrs(source.crs())
    dp = layer.dataProvider()
    dp.addAttributes(
        [QgsField("date", FieldType.String), QgsField("unc", FieldType.Double)]
    )
    layer.updateFields()
    for feat in source.getFeatures():
        mm, _dd, yyyy = str(feat["DSAS_date"]).split("/")
        new = QgsFeature(layer.fields())
        new.setGeometry(feat.geometry())
        new.setAttributes([f"{mm}/{yyyy}", float(feat["DSAS_uncy"])])
        dp.addFeature(new)
    layer.updateExtents()
    return layer


def shoreline_change_inputs(shorelines_layer):
    feats = list(shorelines_layer.getFeatures())
    dates = sorted(
        (f["date"] for f in feats), key=lambda d: convert_to_decimal_year(d)
    )
    unc_by_date = {f["date"]: float(f["unc"]) for f in feats}
    oldest, newest = dates[0], dates[-1]
    oldest_year = convert_to_decimal_year(oldest)
    newest_year = convert_to_decimal_year(newest)
    # Same formulas as qscat.core.inputs.Inputs.epr_unc / highest_unc
    epr_unc = round(
        math.sqrt(unc_by_date[newest] ** 2 + unc_by_date[oldest] ** 2)
        / (newest_year - oldest_year),
        2,
    )
    return {
        "is_clip_transects": True,
        "is_choose_by_distance": True,
        "is_choose_by_distance_farthest": True,
        "is_choose_by_distance_closest": False,
        "is_choose_by_placement": False,
        "is_choose_by_placement_seaward": False,
        "is_choose_by_placement_landward": False,
        "selected_stats": STATS,
        "oldest_date": oldest,
        "newest_date": newest,
        "oldest_year": oldest_year,
        "newest_year": newest_year,
        "confidence_interval": CONFIDENCE_INTERVAL,
        "epr_unc": epr_unc,
        "highest_unc": max(unc_by_date.values()),
        "years_uncs": {convert_to_decimal_year(d): u for d, u in unc_by_date.items()},
    }


def run_pipeline(data_dir, baseline_name):
    source_shorelines = load_ogr(data_dir / "Shorelines.shp", "shorelines_src")
    baseline_layer = load_ogr(data_dir / f"{baseline_name}.shp", baseline_name)
    QgsProject.instance().setCrs(baseline_layer.crs())

    shorelines_layer = shorelines_mm_yyyy(source_shorelines)
    shorelines_inputs = {
        "shorelines_layer": shorelines_layer,
        "date_field": "date",
        "unc_field": "unc",
        "default_data_unc": DEFAULT_DATA_UNC,
    }
    baseline_inputs = {
        "baseline_layer": baseline_layer,
        "is_baseline_placement_sea": True,
        "is_baseline_placement_land": False,
        "is_baseline_orientation_land_right": True,
        "is_baseline_orientation_land_left": False,
        "placement_field": None,
        "orientation_field": None,
        "transect_length_field": None,
        "smoothing_distance_field": None,
    }

    with patch("qscat.core.tabs.transects.display_message", return_value=None):
        result = cast_transects(
            baseline_inputs,
            shorelines_inputs,
            TRANSECTS_INPUTS,
            QgsProject.instance().crs(),
            QgsMapLayerComboBox(),
        )
    assert result is not None, "cast_transects prechecks failed (CRS mismatch?)"
    transects_layer = result[0]

    transects = load_transects(transects_layer)
    shorelines = load_shorelines(shorelines_inputs)
    sc_inputs = shoreline_change_inputs(shorelines_layer)

    task = GetTransectsIntersectionsTask(
        transects,
        shorelines,
        shorelines_inputs,
        TRANSECTS_INPUTS,
        baseline_inputs,
        sc_inputs,
    )
    assert task.run(), f"Intersections task failed: {task.exception}"
    all_years_intersections = load_all_years_intersections(task.transects_intersects)

    sc = ShorelineChange(
        baseline_inputs,
        shorelines_inputs,
        TRANSECTS_INPUTS,
        sc_inputs,
        {},
        transects,
        shorelines,
        None,
        None,
    )
    stats = {}
    for stat in STATS:
        values, _geoms = sc.compute_single_stat_all_transects(
            stat, all_years_intersections
        )
        names = [f["name"] for f in sc.fields[stat]]
        stats[stat] = [dict(zip(names, row)) for row in values]
        if stat == Statistic.NSM:
            nsm_values, nsm_geoms = values, _geoms

    area_change = run_area_change(
        sc, shorelines_layer, nsm_values, nsm_geoms, baseline_name
    )
    forecasting = {
        str(period): run_forecasting(period, all_years_intersections, sc_inputs)
        for period in FORECAST_PERIODS
    }

    return {
        "transects": [
            [[p.x(), p.y()] for p in t.asPolyline()] for t in transects
        ],
        "intersections": [
            {
                f"{year:.2f}": {
                    "distance": v["distance"],
                    "x": v["intersect_x"],
                    "y": v["intersect_y"],
                }
                for year, v in sorted(yi.items())
            }
            for yi in all_years_intersections
        ],
        "stats": stats,
        "area_change": area_change,
        "forecasting": forecasting,
    }


# Equivalence check of get_part_between_first_two_crossings() against the
# original ``line.difference(cutter).asMultiPolyline()[1]``, wherever GEOS
# still splits the line at the crossings (QGIS 3).
DIFFERENCE_CHECK = {"calls": 0, "compared": 0, "max_vertex_diff": 0.0}
_original_get_part = area_polygon.get_part_between_first_two_crossings


def _checked_get_part(line, cutter):
    part = _original_get_part(line, cutter)
    DIFFERENCE_CHECK["calls"] += 1
    divided = line.difference(cutter)
    if divided.isMultipart() and part:
        old = divided.asMultiPolyline()
        if len(old) >= 2:
            old = old[1]
            assert len(old) == len(part), "Vertex count differs from difference()[1]"
            worst = max(
                max(abs(a.x() - b.x()), abs(a.y() - b.y())) for a, b in zip(old, part)
            )
            DIFFERENCE_CHECK["compared"] += 1
            DIFFERENCE_CHECK["max_vertex_diff"] = max(
                DIFFERENCE_CHECK["max_vertex_diff"], worst
            )
    return part


def added_layers(action):
    """Run action() and return the layers it added to the project."""
    before = set(QgsProject.instance().mapLayers())
    action()
    return [
        layer
        for layer_id, layer in QgsProject.instance().mapLayers().items()
        if layer_id not in before
    ]


def run_area_change(sc, shorelines_layer, nsm_values, nsm_geoms, baseline_name):
    """Area change from the NSM layer, as the Area Change tab does.

    compute_area_change_stats() reads everything from the dock widget, so a
    mock dock widget hands it the real layers.
    """
    (nsm_layer,) = added_layers(
        lambda: sc.add_shoreline_change_stat_layer(
            Statistic.NSM, nsm_values, nsm_geoms, sc.fields[Statistic.NSM]
        )
    )

    extent = QgsGeometry.unaryUnion(nsm_geoms).boundingBox()
    extent.grow(AREA_POLYGON_MARGIN)
    polygon_layer = QgsVectorLayer(
        f"Polygon?crs={nsm_layer.crs().authid()}", f"{baseline_name}_polygon", "memory"
    )
    if not polygon_layer.crs().isValid():
        polygon_layer.setCrs(nsm_layer.crs())
    polygon_layer.dataProvider().addAttributes([QgsField("name", FieldType.String)])
    polygon_layer.updateFields()
    feat = QgsFeature(polygon_layer.fields())
    feat.setGeometry(QgsGeometry.fromRect(extent))
    feat.setAttributes(["Area 1"])
    polygon_layer.dataProvider().addFeature(feat)

    qdw = MagicMock()
    qdw.qmlcb_area_change_polygon_layer.currentLayer.return_value = polygon_layer
    qdw.qmlcb_area_change_stat_layer.currentLayer.return_value = nsm_layer
    qdw.qmlcb_shorelines_layer.currentLayer.return_value = shorelines_layer
    qdw.qfcb_shorelines_date_field.currentField.return_value = "date"
    qdw.cb_enable_report_generation.isChecked.return_value = False

    with patch.object(
        area_polygon, "get_part_between_first_two_crossings", _checked_get_part
    ):
        (area_layer,) = added_layers(lambda: compute_area_change_stats(qdw))

    names = area_layer.fields().names()
    rows = []
    for f in area_layer.getFeatures():
        row = dict(zip(names, f.attributes()))
        geom = f.geometry()
        centroid = geom.centroid().asPoint()
        # Unrounded geometry values, in addition to QSCAT's rounded fields
        row["_geom_area"] = geom.area()
        row["_centroid"] = [centroid.x(), centroid.y()]
        rows.append(row)
    return rows


def run_forecasting(period, all_years_intersections, sc_inputs):
    """Kalman filter forecast, as the Forecasting tab does."""
    task = GetForecastTask(
        period,
        all_years_intersections,
        sc_inputs["years_uncs"],
        sc_inputs["confidence_interval"],
    )
    assert task.run(), f"Forecast task failed: {task.exception}"
    return {
        "year": task.forecasted_year,
        "distances": task.forecasted_distances,
        "uncertainties": task.forecasted_uncs,
        "points": [
            [g.asPoint().x(), g.asPoint().y()] for g in task.forecasted_points_geom
        ],
        "unc_points": [
            [g.asPoint().x(), g.asPoint().y()]
            for g in task.forecasted_points_unc_geom
        ],
    }


def test_regression_aringay(data_dir):
    from qgis.core import Qgis

    results = {
        "qgis_version": Qgis.QGIS_VERSION,
        "inputs": {
            "transects": TRANSECTS_INPUTS,
            "confidence_interval": CONFIDENCE_INTERVAL,
        },
        "baselines": {},
    }
    for name in BASELINES:
        out = run_pipeline(data_dir, name)

        # Sanity checks, valid on any QGIS version
        assert len(out["transects"]) > 0
        assert len(out["intersections"]) > 0, f"No transect hit all shorelines ({name})"
        for stat in STATS:
            assert len(out["stats"][stat]) == len(out["intersections"])
            for row in out["stats"][stat]:
                for value in row.values():
                    if isinstance(value, float):
                        assert math.isfinite(value)
        assert len(out["area_change"]) > 0, f"No area change polygons ({name})"
        assert {r["area_trend"] for r in out["area_change"]} <= {
            "accreting",
            "eroding",
            "stable",
        }
        for period, fc in out["forecasting"].items():
            assert len(fc["distances"]) == len(out["intersections"])
            assert len(fc["unc_points"]) == 2 * len(fc["distances"])
            assert all(math.isfinite(d) for d in fc["distances"])
        results["baselines"][name] = out

    # Not compared between versions: GEOS splits lines on QGIS 3 only
    results["difference_check"] = DIFFERENCE_CHECK
    assert DIFFERENCE_CHECK["max_vertex_diff"] <= 1e-6, DIFFERENCE_CHECK
    print("difference() equivalence check:", DIFFERENCE_CHECK)

    out_path = os.environ.get("QSCAT_RESULTS_OUT")
    if out_path:
        Path(out_path).write_text(json.dumps(results, indent=1, sort_keys=True, default=str))
