"""Regression tests for core engineering guards, schema alignment, CLI validator, and REST API."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from hardware_box.cad_inspector import inspect_model
from hardware_box.catalog import add_component
from hardware_box.compatibility import compare_devices
from hardware_box.electrical import analyze_electrical
from hardware_box.manufacturing import suggest_processes
from hardware_box.project_bundle import verify_bundle
from hardware_box.supply_chain import (
    analyze_supply_chain,
    cost_summary,
    procurement_rows,
)
from hardware_box.units import convert
from hardware_box.validation import validate_device
from tools.validators.validate_device import main as validator_main

ROOT = Path(__file__).resolve().parents[1]
HAS_API_DEPS = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
)
HAS_JSONSCHEMA = importlib.util.find_spec("jsonschema") is not None


class CoreRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.record = json.loads((ROOT / "database/devices/example-controller.json").read_text(encoding="utf-8"))

    def test_validation_handles_non_numeric_voltage_bounds_nan_and_unhashable_verification(self) -> None:
        rec = json.loads(json.dumps(self.record))
        rec["interfaces"] = [
            {"name": "UART", "voltage_min_v": "3.3", "voltage_max_v": 5.0},
            {"name": "I2C", "voltage_min_v": float("nan"), "voltage_max_v": float("inf")},
        ]
        rec["provenance"]["verification"] = ["documented"]
        errors = validate_device(rec)
        self.assertTrue(any("voltage_min_v" in e for e in errors))
        self.assertTrue(any("provenance.verification" in e for e in errors))

    def test_electrical_rejects_nan_inf_and_bool_voltage_limits(self) -> None:
        result = analyze_electrical({
            "electrical": {
                "supply": {"voltage_v": float("nan"), "current_limit_a": float("inf")},
                "loads": [
                    {"name": "mcu", "current_a": float("nan"), "voltage_min_v": True, "voltage_max_v": 5.0},
                ],
            }
        })
        self.assertFalse(result["valid"])
        self.assertGreaterEqual(len(result["errors"]), 4)
        self.assertIsNone(result["totals"]["estimated_current_a"])
        self.assertIsNone(result["totals"]["estimated_power_w"])

    def test_compatibility_treats_nan_voltage_as_unknown_not_compatible(self) -> None:
        a = {"interfaces": [{"name": "SPI", "voltage_min_v": float("nan"), "voltage_max_v": 3.6}]}
        b = {"interfaces": [{"name": "SPI", "voltage_min_v": 3.0, "voltage_max_v": 3.6}]}
        result = compare_devices(a, b)
        self.assertEqual(result["interface_details"][0]["status"], "unknown")

    def test_supply_chain_handles_malformed_specs_non_string_suppliers_and_nan(self) -> None:
        rec = {
            "id": "demo",
            "components": [
                "not-a-dict",
                {
                    "name": "MCU",
                    "quantity": 2,
                    "specifications": {
                        "suppliers": [123, "DistributorA"],
                        "lead_time_days": float("nan"),
                        "unit_cost": float("inf"),
                    },
                },
            ],
        }
        sc = analyze_supply_chain(rec)
        self.assertEqual(sc["component_count"], 1)
        self.assertGreaterEqual(sc["severity_counts"]["high"], 2)

        rows = procurement_rows(rec)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["suppliers"], "123; DistributorA")
        self.assertEqual(rows[0]["unit_cost"], "")

        costs = cost_summary(rec)
        self.assertFalse(costs["is_complete"])
        self.assertEqual(costs["totals_by_currency"], {})

    def test_cad_inspector_rejects_empty_binary_stl_and_nan_vertices_and_reads_step_3mf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_stl = root / "empty.stl"
            empty_stl.write_bytes(b"empty".ljust(80, b" ") + struct.pack("<I", 0))
            with self.assertRaisesRegex(ValueError, "zero triangles"):
                inspect_model(empty_stl)

            nan_stl = root / "nan.stl"
            tri = struct.pack("<12fH", 0, 0, 1, float("nan"), 0, 0, 1, 0, 0, 0, 1, 0, 0)
            nan_stl.write_bytes(b"nan".ljust(80, b" ") + struct.pack("<I", 1) + tri)
            with self.assertRaisesRegex(ValueError, "non-finite"):
                inspect_model(nan_stl)

            step = root / "bracket.step"
            step.write_text("HEADER;\nFILE_NAME('bracket.step');\nMANIFOLD_SOLID_BREP\n", encoding="utf-8")
            step_info = inspect_model(step)
            self.assertEqual(step_info["format"], "STEP")
            self.assertEqual(step_info["entity_counts"]["MANIFOLD_SOLID_BREP"], 1)

        mf_info = inspect_model(ROOT / "examples/mechanical/tetrahedron.3mf")
        self.assertEqual(mf_info["triangle_count"], 4)
        self.assertEqual(mf_info["vertex_count"], 4)

    def test_catalog_rejects_unhashable_lifecycle_status_as_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cat.sqlite3"
            with self.assertRaises(ValueError):
                add_component(
                    db,
                    {
                        "mpn": "X-1",
                        "manufacturer": "Acme",
                        "name": "Part",
                        "lifecycle_status": ["active"],
                    },
                )

    def test_units_rejects_non_finite_values(self) -> None:
        with self.assertRaises(ValueError):
            convert(float("nan"), "mm", "in", "length")
        with self.assertRaises(ValueError):
            convert(float("inf"), "V", "mV", "voltage")

    def test_project_bundle_rejects_windows_drive_letter_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "bad.zip"
            manifest = {
                "bundle_version": 1,
                "tool": "Hardware-Box",
                "file_count": 1,
                "assets": [{"path": "C:evil.txt", "size_bytes": 1, "sha256": "0" * 64}],
            }
            with zipfile.ZipFile(bundle, "w") as zf:
                zf.writestr("HARDWARE-BOX-BUNDLE.json", json.dumps(manifest))
                zf.writestr("C:evil.txt", b"x")
            with self.assertRaisesRegex(ValueError, "Unsafe archive path"):
                verify_bundle(bundle)

    def test_manufacturing_suggestions_cover_mesh_cad_and_unknown(self) -> None:
        self.assertTrue(any(p["process"] == "FDM/FFF" for p in suggest_processes({"format": "STL"})))
        self.assertTrue(any(p["process"] == "CNC machining" for p in suggest_processes({"format": "STEP"})))
        self.assertEqual(suggest_processes({"format": "PDF"}), [])

    def test_validator_cli_exit_codes(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(validator_main([]), 2)
            self.assertEqual(validator_main(["nonexistent-file.json"]), 2)
            self.assertEqual(validator_main([str(ROOT / "database/devices/example-controller.json")]), 0)
            self.assertEqual(validator_main([str(ROOT / "examples/device-record.json")]), 1)

    @unittest.skipUnless(HAS_JSONSCHEMA, "jsonschema is not installed")
    def test_device_schema_validates_checked_in_v1_records(self) -> None:
        import jsonschema

        schema = json.loads((ROOT / "database/configurations/device.schema.json").read_text(encoding="utf-8"))
        for rel in ("database/devices/example-controller.json", "examples/device-electrical.json"):
            data = json.loads((ROOT / rel).read_text(encoding="utf-8"))
            jsonschema.validate(data, schema)


@unittest.skipUnless(HAS_API_DEPS, "fastapi and httpx are not installed")
class RestApiTests(unittest.TestCase):
    def setUp(self) -> None:
        from fastapi.testclient import TestClient

        from hardware_box import api

        self.tmp = tempfile.TemporaryDirectory()
        self.orig_db = api.DB
        self.orig_catalog_db = api.CATALOG_DB
        api.DB = str(Path(self.tmp.name) / "registry.sqlite3")
        api.CATALOG_DB = str(Path(self.tmp.name) / "catalog.sqlite3")
        self.api = api
        self.client = TestClient(api.app)
        self.device = json.loads((ROOT / "examples/device-electrical.json").read_text(encoding="utf-8"))
        self.component = json.loads((ROOT / "examples/components/example-mcu.json").read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.api.DB = self.orig_db
        self.api.CATALOG_DB = self.orig_catalog_db
        self.tmp.cleanup()

    def test_health_and_device_crud_lifecycle(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")

        # Create, duplicate conflict (409), get, list, update, mismatch (400), delete, 404
        created = self.client.post("/devices", json=self.device)
        self.assertEqual(created.status_code, 201)

        dup = self.client.post("/devices", json=self.device)
        self.assertEqual(dup.status_code, 409)

        fetched = self.client.get(f"/devices/{self.device['id']}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["id"], self.device["id"])

        listed = self.client.get("/devices", params={"category": "electronics", "q": "5V"})
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)

        updated_rec = dict(self.device, name="Updated 5V Controller")
        updated = self.client.put(f"/devices/{self.device['id']}", json=updated_rec)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["name"], "Updated 5V Controller")

        mismatch = self.client.put("/devices/wrong-id", json=updated_rec)
        self.assertEqual(mismatch.status_code, 400)

        deleted = self.client.delete(f"/devices/{self.device['id']}")
        self.assertEqual(deleted.status_code, 204)

        missing = self.client.get(f"/devices/{self.device['id']}")
        self.assertEqual(missing.status_code, 404)

    def test_compare_electrical_check_and_component_catalog_endpoints(self) -> None:
        cmp_res = self.client.post("/compare", json={"left": self.device, "right": self.device})
        self.assertEqual(cmp_res.status_code, 200)
        self.assertIn("usb", cmp_res.json()["shared_interfaces"])

        bad_cmp = self.client.post("/compare", json={"left": "invalid"})
        self.assertEqual(bad_cmp.status_code, 422)

        elec_res = self.client.post("/electrical-check", json=self.device)
        self.assertEqual(elec_res.status_code, 200)
        self.assertTrue(elec_res.json()["valid"])

        bad_elec = self.client.post("/electrical-check", json={"electrical": {"supply": {"voltage_v": -5}, "loads": []}})
        self.assertEqual(bad_elec.status_code, 422)

        comp_add = self.client.post("/components", json=self.component)
        self.assertEqual(comp_add.status_code, 201)
        self.assertEqual(comp_add.json()["mpn"], self.component["mpn"])

        comp_dup = self.client.post("/components", json=self.component)
        self.assertEqual(comp_dup.status_code, 409)

        comp_search = self.client.get("/components", params={"q": "EX-MCU"})
        self.assertEqual(comp_search.status_code, 200)
        self.assertEqual(len(comp_search.json()), 1)

        comp_get = self.client.get(f"/components/{self.component['mpn']}")
        self.assertEqual(comp_get.status_code, 200)
        self.assertEqual(self.client.get("/components/DOES-NOT-EXIST").status_code, 404)


if __name__ == "__main__":
    unittest.main()
