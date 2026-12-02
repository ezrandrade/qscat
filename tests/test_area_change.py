# Copyright (c) 2024 UP-MSI COASTER TEAM.
# QSCAT Plugin — GPL-3.0 license

from qgis.core import QgsGeometry, QgsPointXY
from qgis.testing import start_app

from qscat.core.tabs.area_change.polygon import get_part_between_first_two_crossings

start_app()


def line(*points):
    return QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in points])


def test_part_between_first_two_crossings():
    """Part of a shoreline between its crossings with two transects."""
    shoreline = line((0, 0), (2, 1), (5, 1), (8, 0), (10, 0))
    transects = line((3, -5), (3, 5)).combine(line((7, -5), (7, 5)))

    part = get_part_between_first_two_crossings(shoreline, transects)

    expected = [(3, 1), (5, 1), (7, 1 / 3)]
    assert len(part) == len(expected)
    for p, (x, y) in zip(part, expected):
        assert abs(p.x() - x) < 1e-9
        assert abs(p.y() - y) < 1e-9


def test_part_between_first_two_crossings_matches_difference():
    """Same vertices as difference()[1] when GEOS keeps the line split."""
    shoreline = line((0, 0), (2, 1), (5, 1), (8, 0), (10, 0))
    transects = line((3, -5), (3, 5)).combine(line((7, -5), (7, 5)))

    part = get_part_between_first_two_crossings(shoreline, transects)
    divided = shoreline.difference(transects)
    if divided.isMultipart() and len(divided.asMultiPolyline()) >= 2:
        old = divided.asMultiPolyline()[1]
        assert len(old) == len(part)
        for a, b in zip(old, part):
            assert abs(a.x() - b.x()) < 1e-9
            assert abs(a.y() - b.y()) < 1e-9


def test_part_between_first_two_crossings_needs_two_crossings():
    shoreline = line((0, 0), (10, 0))
    assert (
        get_part_between_first_two_crossings(shoreline, line((3, -5), (3, 5))) is None
    )
    assert get_part_between_first_two_crossings(shoreline, line((3, 1), (7, 1))) is None
