"""Unit and end-to-end AppTest coverage for streamlit_app.py."""
from __future__ import annotations

import importlib.util
import io
import json
import stat
import struct
import unittest
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HAS_STREAMLIT = importlib.util.find_spec("streamlit") is not None


def _load_app_module() -> Any:
    import streamlit_app

    return streamlit_app


@unittest.skipUnless(HAS_STREAMLIT, "streamlit is not installed")
class StreamlitHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _load_app_module()

    def test_validate_device_payload_handles_v1_minimal_and_non_object(self) -> None:
        v1_rec = json.loads((ROOT / "database/devices/example-controller.json").read_text(encoding="utf-8"))
        res_v1 = self.app.validate_device_payload(v1_rec, mode="auto")
        self.assertTrue(res_v1["valid"])
        self.assertEqual(res_v1["mode_used"], "v1")

        elec_rec = json.loads((ROOT / "examples/device-electrical.json").read_text(encoding="utf-8"))
        res_elec = self.app.validate_device_payload(elec_rec, mode="v1")
        self.assertTrue(res_elec["valid"])
        self.assertIsNotNone(res_elec["electrical"])
        self.assertAlmostEqual(res_elec["electrical"]["totals"]["estimated_current_a"], 0.15)

        minimal = json.loads((ROOT / "examples/device-record.json").read_text(encoding="utf-8"))
        res_min = self.app.validate_device_payload(minimal, mode="auto")
        self.assertTrue(res_min["valid"])
        self.assertEqual(res_min["mode_used"], "minimal")
        self.assertFalse(self.app.validate_device_payload(minimal, mode="v1")["valid"])

        for bad in ([1, 2, 3], None, "not-a-dict", 42):
            res_bad = self.app.validate_device_payload(bad, mode="auto")
            self.assertFalse(res_bad["valid"])
            self.assertTrue(res_bad["errors"])

    def test_analyze_stack_payload_supports_symmetric_asymmetric_and_direction(self) -> None:
        sym = json.loads((ROOT / "examples/tolerance-stack.json").read_text(encoding="utf-8"))
        res_sym = self.app.analyze_stack_payload(sym, unit="mm")
        self.assertAlmostEqual(res_sym["nominal"], 35.0)
        self.assertEqual(res_sym["worst_case"], [34.83, 35.17])

        bracket = json.loads((ROOT / "examples/tolerance/bracket-stack.json").read_text(encoding="utf-8"))
        res_bracket = self.app.analyze_stack_payload(bracket, unit="mm")
        self.assertAlmostEqual(res_bracket["nominal"], 22.0)
        self.assertEqual(res_bracket["worst_case"], [21.65, 22.35])

        directional = {
            "dimensions": [
                {"name": "Housing", "nominal": 20.0, "tolerance_plus": 0.2, "tolerance_minus": 0.1, "direction": 1},
                {"name": "Insert", "nominal": 15.0, "tolerance_plus": 0.05, "tolerance_minus": 0.15, "direction": -1},
            ]
        }
        res_dir = self.app.analyze_stack_payload(directional, unit="mm")
        self.assertAlmostEqual(res_dir["nominal"], 5.0)
        self.assertAlmostEqual(res_dir["worst_case_plus"], 0.35)
        self.assertAlmostEqual(res_dir["worst_case_minus"], 0.15)

        for bad in (
            [],
            {"dimensions": []},
            {"dimensions": [{"name": "A", "nominal": True, "tolerance": 0.1}]},
            {"dimensions": [{"name": "A", "nominal": float("nan"), "tolerance": 0.1}]},
            {"dimensions": [{"name": "A", "nominal": 10, "tolerance": -0.1}]},
            {"dimensions": [{"name": "A", "nominal": 10}]},
        ):
            with self.assertRaises((ValueError, TypeError)):
                self.app.analyze_stack_payload(bad)

    def test_classify_fit_variants_and_guards(self) -> None:
        self.assertEqual(self.app.classify_fit(10.05, 10.10, 9.95, 10.00)["fit"], "Clearance")
        self.assertEqual(self.app.classify_fit(9.90, 9.95, 10.00, 10.05)["fit"], "Interference")
        self.assertEqual(self.app.classify_fit(10.00, 10.10, 9.95, 10.05)["fit"], "Transition")
        with self.assertRaises(ValueError):
            self.app.classify_fit(10.2, 10.1, 9.9, 10.0)
        with self.assertRaises(ValueError):
            self.app.classify_fit(float("nan"), 10.1, 9.9, 10.0)

    def test_parse_stl_binary_ascii_and_invalid_inputs(self) -> None:
        stl_bytes = (ROOT / "examples/mechanical/tetrahedron.stl").read_bytes()
        result = self.app.parse_stl(stl_bytes)
        self.assertEqual(result["encoding"], "binary")
        self.assertEqual(result["triangles"], 4)
        self.assertEqual(result["degenerate_triangles"], 0)
        self.assertAlmostEqual(result["signed_mesh_volume_estimate"], 1.0 / 6.0, places=5)

        ascii_stl = (
            b"solid tri\n"
            b"facet normal 0 0 1\n"
            b"outer loop\n"
            b"vertex 0 0 0\nvertex 2 0 0\nvertex 0 2 0\n"
            b"endloop\nendfacet\nendsolid tri\n"
        )
        ascii_res = self.app.parse_stl(ascii_stl)
        self.assertEqual(ascii_res["encoding"], "ascii")
        self.assertEqual(ascii_res["triangles"], 1)
        self.assertAlmostEqual(ascii_res["surface_area_estimate"], 2.0)

        empty_binary = b"empty".ljust(80, b" ") + struct.pack("<I", 0)
        with self.assertRaisesRegex(ValueError, "zero triangles"):
            self.app.parse_stl(empty_binary)

        with self.assertRaisesRegex(ValueError, "neither a valid binary STL"):
            self.app.parse_stl(b"\xff\xfe\x00not-stl")

        nan_tri = struct.pack("<12fH", 0, 0, 1, float("nan"), 0, 0, 1, 0, 0, 0, 1, 0, 0)
        nan_binary = b"nan".ljust(80, b" ") + struct.pack("<I", 1) + nan_tri
        with self.assertRaisesRegex(ValueError, "non-finite"):
            self.app.parse_stl(nan_binary)

    def test_inspect_bom_csv_repo_example_multi_refs_duplicates_and_semicolons(self) -> None:
        repo_bom = (ROOT / "examples/kicad/bom.csv").read_bytes()
        res = self.app.inspect_bom_csv(repo_bom)
        self.assertEqual(res["reference_column"], "References")
        self.assertEqual(res["value_column"], "Value")
        self.assertEqual(res["component_rows"], 3)
        self.assertEqual(res["total_references"], 3)
        self.assertEqual(res["duplicate_references"], [])
        self.assertEqual(res["missing_value_rows"], [])

        tricky_csv = (
            b"References;Value;Footprint\n"
            b"R1, R2;10k;R_0603\n"
            b"R2, R3;;R_0603\n"
        )
        tricky = self.app.inspect_bom_csv(tricky_csv)
        self.assertEqual(tricky["delimiter"], ";")
        self.assertEqual(tricky["total_references"], 4)
        self.assertEqual(tricky["duplicate_references"], ["R2"])
        self.assertEqual(tricky["missing_value_rows"], [3])

    def test_inspect_zip_detects_traversal_windows_drive_symlink_and_duplicates(self) -> None:
        import warnings

        buf = io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("safe/readme.txt", b"hello")
                zf.writestr("../escape.txt", b"bad")
                zf.writestr("C:drive.txt", b"bad")
                zf.writestr("safe/readme.txt", b"duplicate")
                sym = zipfile.ZipInfo("link.txt")
                sym.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(sym, "target.txt")

        res = self.app.inspect_zip(buf.getvalue())
        self.assertFalse(res["valid_zip"])
        self.assertIn("../escape.txt", res["unsafe_paths"])
        self.assertIn("C:drive.txt", res["unsafe_paths"])
        self.assertIn("link.txt", res["symlink_paths"])
        self.assertIn("safe/readme.txt", res["duplicate_paths"])


@unittest.skipUnless(HAS_STREAMLIT, "streamlit is not installed")
class StreamlitAppTestEndToEnd(unittest.TestCase):
    def test_all_pages_and_sample_workflows_end_to_end(self) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(ROOT / "streamlit_app.py")).run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.warning), 0)

        # Device records with built-in v1 electrical sample
        at.sidebar.radio[0].set_value("Device records").run()
        self.assertEqual(len(at.exception), 0)
        at.selectbox[0].set_value("5V Controller + Electrical Budget (v1 schema)").run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.error), 0)
        self.assertTrue(any("valid" in s.value.lower() for s in at.success))
        self.assertTrue(any(m.label == "Estimated power" and "0.75" in m.value for m in at.metric))

        # Tolerance & fit: bracket preset + hole/shaft fit
        at.sidebar.radio[0].set_value("Tolerance & fit").run()
        at.selectbox[1].set_value("Bracket mounting stack (examples/tolerance/bracket-stack.json)").run()
        at.button[0].click().run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.error), 0)
        self.assertTrue(any(m.label == "Nominal" and "22" in m.value for m in at.metric))

        at.radio[0].set_value("Hole / shaft fit").run()
        at.button[0].click().run()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(any(m.label == "Fit classification" and m.value == "Transition" for m in at.metric))

        # STL inspection with sample mesh
        at.sidebar.radio[0].set_value("STL inspection").run()
        sample_stl_btn = next(b for b in at.button if "tetrahedron" in b.label.lower())
        sample_stl_btn.click().run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.error), 0)
        self.assertTrue(any(m.label == "Triangles" and m.value == "4" for m in at.metric))

        # KiCad BOM with sample bom.csv
        at.sidebar.radio[0].set_value("KiCad BOM").run()
        at.button[0].click().run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.error), 0)
        self.assertEqual(len(at.warning), 0)
        self.assertTrue(any(m.label == "Total refs" and m.value == "3" for m in at.metric))

        # Project integrity with sample bundle
        at.sidebar.radio[0].set_value("Project integrity").run()
        sample_zip_btn = next(b for b in at.button if "sample" in b.label.lower())
        sample_zip_btn.click().run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.error), 0)
        self.assertTrue(any("passed" in s.value.lower() for s in at.success))


if __name__ == "__main__":
    unittest.main()
