"""Offline supply-chain and procurement analysis for declared BOM data."""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

STATUSES = {"active", "nrnd", "obsolete", "unknown"}


def _is_finite_non_negative(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and value >= 0
    )


def _component_list(record: dict[str, Any]) -> list[dict[str, Any]]:
    raw = record.get("components", [])
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def analyze_supply_chain(record: dict[str, Any]) -> dict[str, Any]:
    findings: list[dict[str, str]] = []
    components = _component_list(record)
    for i, item in enumerate(components, 1):
        name = str(item.get("name", f"Component {i}"))
        raw_specs = item.get("specifications")
        specs = raw_specs if isinstance(raw_specs, dict) else {}
        status = str(specs.get("lifecycle_status", "unknown")).lower()
        suppliers = specs.get("suppliers", [])
        if not item.get("part_number"):
            findings.append({"severity": "medium", "component": name, "issue": "Missing manufacturer part number; sourcing identity is ambiguous."})
        if not item.get("manufacturer"):
            findings.append({"severity": "medium", "component": name, "issue": "Missing manufacturer; authenticity and substitution checks are harder."})
        if status not in STATUSES or status == "unknown":
            findings.append({"severity": "low", "component": name, "issue": "Lifecycle status is unknown; verify it against the manufacturer."})
        elif status in {"nrnd", "obsolete"}:
            findings.append({"severity": "high", "component": name, "issue": f"Declared lifecycle status is {status.upper()}; qualify an alternative."})
        if not isinstance(suppliers, list) or not suppliers:
            findings.append({"severity": "low", "component": name, "issue": "No supplier list is declared."})
        elif len(suppliers) == 1:
            findings.append({"severity": "medium", "component": name, "issue": "Only one supplier is declared; assess single-source exposure."})
        lead = specs.get("lead_time_days")
        if lead is None:
            findings.append({"severity": "low", "component": name, "issue": "Lead time is not recorded."})
        elif not _is_finite_non_negative(lead):
            findings.append({"severity": "high", "component": name, "issue": "Lead time must be a non-negative number of days."})
        cost = specs.get("unit_cost")
        if cost is None:
            findings.append({"severity": "low", "component": name, "issue": "Unit cost is not recorded; BOM cost is incomplete."})
        elif not _is_finite_non_negative(cost):
            findings.append({"severity": "high", "component": name, "issue": "Unit cost must be a non-negative number."})
    counts = {s: sum(f["severity"] == s for f in findings) for s in ("high", "medium", "low")}
    return {
        "device_id": record.get("id"),
        "component_count": len(components),
        "finding_count": len(findings),
        "severity_counts": counts,
        "findings": findings,
        "limitations": [
            "Offline analysis only; no live inventory or pricing is queried.",
            "Lifecycle and supplier data are user-provided and must be verified.",
            "A low finding count does not certify authenticity or availability.",
        ],
    }


def procurement_rows(record: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in _component_list(record):
        raw_specs = item.get("specifications")
        s = raw_specs if isinstance(raw_specs, dict) else {}
        qty = item.get("quantity", 0)
        cost = s.get("unit_cost")
        valid_cost = _is_finite_non_negative(cost) and isinstance(qty, int) and not isinstance(qty, bool) and qty > 0
        raw_suppliers = s.get("suppliers", [])
        suppliers_str = "; ".join(str(sup) for sup in raw_suppliers) if isinstance(raw_suppliers, list) else ""
        rows.append({
            "device_id": record.get("id", ""),
            "component": item.get("name", ""),
            "manufacturer": item.get("manufacturer", ""),
            "part_number": item.get("part_number", ""),
            "quantity": qty,
            "unit_cost": cost if valid_cost else "",
            "currency": s.get("currency", "USD") if valid_cost else "",
            "extended_cost": round(qty * cost, 4) if valid_cost else "",
            "lifecycle_status": s.get("lifecycle_status", "unknown"),
            "lead_time_days": s.get("lead_time_days", ""),
            "suppliers": suppliers_str,
        })
    return rows


def export_procurement_csv(record: dict[str, Any], destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = procurement_rows(record)
    cols = ["device_id", "component", "manufacturer", "part_number", "quantity", "unit_cost", "currency", "extended_cost", "lifecycle_status", "lead_time_days", "suppliers"]
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    return path


def cost_summary(record: dict[str, Any]) -> dict[str, Any]:
    totals: dict[str, float] = {}
    missing = 0
    for item in _component_list(record):
        raw_specs = item.get("specifications")
        s = raw_specs if isinstance(raw_specs, dict) else {}
        c = s.get("unit_cost")
        q = item.get("quantity", 0)
        if isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) and c >= 0 and isinstance(q, int) and not isinstance(q, bool) and q > 0:
            currency = str(s.get("currency", "USD"))
            totals[currency] = totals.get(currency, 0.0) + float(c) * q
        else:
            missing += 1
    return {
        "totals_by_currency": {k: round(v, 4) for k, v in sorted(totals.items())},
        "components_without_cost": missing,
        "is_complete": missing == 0,
    }
