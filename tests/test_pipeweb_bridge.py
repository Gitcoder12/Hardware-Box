"""Tests for the Hardware-Box <-> Pipe-Web global resource & GPU availability bridge."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hardware_box.cli import main as cli_main
from hardware_box.pipeweb_bridge import (
    check_design_resource_availability,
    compute_max_flow_min_cut,
    load_pipeweb_network,
    rank_resource_paths,
)
from hardware_box.validation import validate_device

GPU_RECORD_PATH = Path(__file__).resolve().parents[1] / "database" / "devices" / "example-gpu-accelerator.json"


def test_example_gpu_accelerator_record_is_valid_schema() -> None:
    record = json.loads(GPU_RECORD_PATH.read_text(encoding="utf-8"))
    assert validate_device(record) == []


def test_pipeweb_max_flow_min_cut_and_path_ranking() -> None:
    network = load_pipeweb_network()
    flow = compute_max_flow_min_cut(
        network, source="tw-hsinchu", sink="in-west-south", resource="gpu_advanced_logic"
    )
    assert flow["status"] == "flowing"
    assert flow["max_flow"] > 0
    assert len(flow["bottleneck_pipes"]) >= 1

    severed = compute_max_flow_min_cut(
        network,
        source="tw-hsinchu",
        sink="in-west-south",
        resource="gpu_advanced_logic",
        blocked_chokepoints=["taiwan_strait"],
    )
    assert severed["max_flow"] == 0
    assert severed["status"] == "severed"

    ranked = rank_resource_paths(
        network, source="in-west-south", sink="eu-rotterdam-eindhoven", resource="crude_oil"
    )
    assert ranked["fastest"] is not None
    assert ranked["widest"] is not None
    assert ranked["most_resilient"]["risk_exposure"] == 0


def test_gpu_board_availability_and_chokepoint_stress() -> None:
    record = json.loads(GPU_RECORD_PATH.read_text(encoding="utf-8"))

    normal = check_design_resource_availability(record, destination="in-west-south")
    assert normal["contract"] == "hardware-box-pipeweb-v1"
    assert normal["component_count"] == 6
    assert normal["overall_availability_score"] >= 70
    assert normal["verdict"] in {"AVAILABLE", "CONSTRAINED"}

    stressed = check_design_resource_availability(
        record,
        destination="in-west-south",
        blocked_chokepoints=["taiwan_strait", "malacca"],
    )
    assert stressed["overall_availability_score"] < normal["overall_availability_score"]

    with pytest.raises(ValueError, match="Unknown destination hub"):
        check_design_resource_availability(record, destination="mars-base")


def test_cli_check_resources_command(tmp_path: Path) -> None:
    out_file = tmp_path / "gpu_availability.json"
    rc = cli_main(
        [
            "check-resources",
            str(GPU_RECORD_PATH),
            "--dest",
            "in-west-south",
            "--block",
            "taiwan_strait",
            "--output",
            str(out_file),
        ]
    )
    assert rc == 0
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["contract"] == "hardware-box-pipeweb-v1"
    assert report["device_id"] == "example-gpu-accelerator"
    assert report["blocked_chokepoints"] == ["taiwan_strait"]
