# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise export readiness without importing Blender or evaluating a real mesh."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from blender_adapter.workflow_ui import _draw_validation


class ExportReadinessTests(unittest.TestCase):
    def setUp(self):
        self.layout = Mock()
        self.context = object()
        self.settings = SimpleNamespace(output_target="GODOT", validation_results=[])
        self.ui = Mock()
        self.ui.is_ready.side_effect = lambda rows: bool(rows) and all(row.status == "PASS" for row in rows)

    def draw(self):
        return _draw_validation(self.layout, self.context, self.ui, self.settings)

    def test_game_export_flags_changed_readiness_without_replacing_report(self):
        report = [SimpleNamespace(status="PASS")]
        self.settings.validation_results = report
        self.ui._export_issues.return_value = [SimpleNamespace(status="ERROR")]
        self.assertFalse(self.draw())
        self.ui._export_issues.assert_called_once_with(self.context)
        self.assertIs(self.settings.validation_results, report)
        self.layout.box.return_value.label.assert_any_call(
            text="Asset readiness changed. Run Validation again.", icon="INFO"
        )

    def test_cura_uses_snapshot_and_skips_material_preparation(self):
        self.settings.output_target = "CURA"
        self.assertFalse(self.draw())
        self.settings.validation_results = [SimpleNamespace(status="PASS")]
        self.assertTrue(self.draw())
        self.ui._export_issues.assert_not_called()
        self.layout.box.return_value.operator.assert_not_called()
