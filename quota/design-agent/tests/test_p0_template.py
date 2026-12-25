#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0 门禁测试：模板清洗 -> 校验 -> 黄金回灌。

运行:
    python3 -m unittest discover -s design-agent/tests -v
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "source_20261202.xlsx"
# 测试只写入 reports/test_out/，绝不覆盖 templates/design_template_clean_v2.xlsx（用户手修版，已作为正式模板）
REPORTS = ROOT / "reports"
TEST_OUT = REPORTS / "test_out"
TEMPLATE = TEST_OUT / "design_template_test.xlsx"
MANIFEST = TEST_OUT / "template_manifest_test.yaml"


def run(script, *args):
    cmd = [sys.executable, str(ROOT / "scripts" / script), *map(str, args)]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


class TestP0Template(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TEST_OUT.mkdir(parents=True, exist_ok=True)
        cls.clean = run(
            "clean_template.py",
            "--src", FIXTURE,
            "--out-xlsx", TEMPLATE,
            "--out-manifest", MANIFEST,
            "--report", REPORTS / "clean_report.json",
        )

    def test_clean_succeeds(self):
        self.assertEqual(self.clean.returncode, 0, self.clean.stderr[-1000:])
        self.assertTrue(TEMPLATE.exists())
        self.assertTrue(MANIFEST.exists())

    def test_template_verification(self):
        r = run(
            "verify_template.py",
            "--src", FIXTURE,
            "--template", TEMPLATE,
            "--manifest", MANIFEST,
            "--report", REPORTS / "verify_report.json",
        )
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-500:])
        report = json.loads((REPORTS / "verify_report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["passed"])
        self.assertEqual(report["summary"]["sheets"], 16)
        self.assertEqual(report["summary"]["formulas"], 1368)
        self.assertEqual(report["summary"]["defined_names"], 0)

    def test_golden_roundtrip(self):
        r = run(
            "golden_roundtrip.py",
            "--src", FIXTURE,
            "--template", TEMPLATE,
            "--out-xlsx", REPORTS / "golden_roundtrip.xlsx",
            "--report", REPORTS / "golden_roundtrip_report.json",
        )
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-500:])
        report = json.loads((REPORTS / "golden_roundtrip_report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["passed"])
        self.assertEqual(report["value_mismatch_count"], 0)
        self.assertEqual(report["merge_mismatch_count"], 0)


if __name__ == "__main__":
    unittest.main()
