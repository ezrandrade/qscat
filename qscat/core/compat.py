# Copyright (c) 2024 UP-MSI COASTER TEAM.
# QSCAT Plugin — GPL-3.0 license

"""Compatibility helpers to support both QGIS 3 (Qt5) and QGIS 4 (Qt6).

QgsField accepts QMetaType.Type since QGIS 3.38. Older QGIS 3 releases
require QVariant.Type, and PyQt6 (QGIS 4) no longer exposes QVariant.Type.
"""

from qgis.core import Qgis

if Qgis.QGIS_VERSION_INT >= 33800:
    from qgis.PyQt.QtCore import QMetaType

    class FieldType:
        Int = QMetaType.Type.Int
        Double = QMetaType.Type.Double
        String = QMetaType.Type.QString

else:
    from qgis.PyQt.QtCore import QVariant

    class FieldType:
        Int = QVariant.Int
        Double = QVariant.Double
        String = QVariant.String
