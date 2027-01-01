"""Hardware-Box <-> Pipe-Web Global Resource & GPU Supply Availability Bridge.

Links any Hardware-Box device BOM to Pipe-Web's global capacitated resource network
(GPUs, HBM3E, EUV lithography, ABF substrates/PCBs, MCUs, copper, lithium, cobalt,
rare earths, energy, and food/water) using exact Edmonds-Karp Max-Flow / Min-Cut
bottleneck analysis, Fastest/Widest/Resilient path ranking, and pipe upgrade simulation.
"""

from __future__ import annotations

import json
import math
import os
from collections import deque
from pathlib import Path
from typing import Any

from .bom import bom_rows

DEFAULT_NETWORK_PATH = Path(__file__).resolve().parent / "data" / "pipeweb-resource-network.json"
HIGH_RISK_CHOKEPOINTS = frozenset({"hormuz", "suez", "malacca", "taiwan_strait", "panama"})


def load_pipeweb_network(network_path: str | Path | None = None) -> dict[str, Any]:
    """Load the canonical Pipe-Web global resource network JSON."""
    if network_path is not None:
        target = Path(network_path)
    else:
        env_path = os.environ.get("PIPEWEB_NETWORK_PATH", "").strip()
        target = Path(env_path) if env_path else DEFAULT_NETWORK_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("contract") != "pipeweb-global-resources-v1":
        raise ValueError(f"Unsupported Pipe-Web resource network contract in {target}")
    return data


def _filter_corridors(
    network: dict[str, Any],
    *,
    resource: str = "all",
    blocked_chokepoints: tuple[str, ...] | list[str] = (),
    upgraded_pipes: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    blocked = {str(c).strip().lower() for c in blocked_chokepoints if str(c).strip()}
    upgrades = upgraded_pipes or {}
    out: list[dict[str, Any]] = []
    for c in network.get("corridors", []):
        if resource != "all" and resource not in (c.get("resources") or []):
            continue
        cp = str(c.get("chokepoint", "none")).lower()
        if cp != "none" and cp in blocked:
            continue
        boost_pct = float(upgrades.get(str(c["id"]), 0.0))
        eff_cap = max(0, round(float(c.get("capacity", 0)) * (1.0 + boost_pct / 100.0)))
        if eff_cap <= 0:
            continue
        out.append({**c, "effective_capacity": eff_cap, "boost_pct": boost_pct})
    return out


def compute_max_flow_min_cut(
    network: dict[str, Any],
    *,
    source: str,
    sink: str,
    resource: str = "all",
    blocked_chokepoints: tuple[str, ...] | list[str] = (),
    upgraded_pipes: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Exact Edmonds-Karp Max-Flow & Min-Cut bottleneck pipe detector."""
    if source == sink:
        return {
            "source": source,
            "sink": sink,
            "resource": resource,
            "max_flow": 0,
            "bottleneck_pipes": [],
            "status": "self_loop",
        }

    active = _filter_corridors(
        network,
        resource=resource,
        blocked_chokepoints=blocked_chokepoints,
        upgraded_pipes=upgraded_pipes,
    )
    adj: dict[str, list[int]] = {source: [], sink: []}
    edges: list[dict[str, Any]] = []

    for c in active:
        u, v = str(c["from"]), str(c["to"])
        adj.setdefault(u, [])
        adj.setdefault(v, [])
        fwd = len(edges)
        rev = fwd + 1
        edges.append(
            {
                "id": c["id"],
                "from": u,
                "to": v,
                "cap": int(c["effective_capacity"]),
                "flow": 0,
                "rev": rev,
                "is_forward": True,
                "meta": c,
            }
        )
        edges.append(
            {
                "id": f"{c['id']}__rev",
                "from": v,
                "to": u,
                "cap": 0,
                "flow": 0,
                "rev": fwd,
                "is_forward": False,
                "meta": c,
            }
        )
        adj[u].append(fwd)
        adj[v].append(rev)

    max_flow = 0
    while True:
        parent: dict[str, int] = {source: -1}
        q: deque[str] = deque([source])
        while q and sink not in parent:
            u = q.popleft()
            for e_idx in adj.get(u, []):
                e = edges[e_idx]
                if e["to"] not in parent and e["cap"] - e["flow"] > 0:
                    parent[e["to"]] = e_idx
                    q.append(e["to"])
        if sink not in parent:
            break
        bottleneck = math.inf
        cur = sink
        while cur != source:
            e = edges[parent[cur]]
            bottleneck = min(bottleneck, e["cap"] - e["flow"])
            cur = e["from"]
        b_int = int(bottleneck)
        cur = sink
        while cur != source:
            e = edges[parent[cur]]
            e["flow"] += b_int
            edges[e["rev"]]["flow"] -= b_int
            cur = e["from"]
        max_flow += b_int

    reachable = {source}
    rq: deque[str] = deque([source])
    while rq:
        u = rq.popleft()
        for e_idx in adj.get(u, []):
            e = edges[e_idx]
            if e["to"] not in reachable and e["cap"] - e["flow"] > 0:
                reachable.add(e["to"])
                rq.append(e["to"])

    bottleneck_pipes = [
        {
            "id": e["id"],
            "label": e["meta"]["label"],
            "chokepoint": e["meta"].get("chokepoint", "none"),
            "capacity": e["cap"],
            "flow": e["flow"],
            "upgradeable_by_pct": e["meta"].get("upgradeable_by_pct", 25),
            "upgrade_label": e["meta"].get("upgrade_label", f"Expand {e['meta']['label']}"),
        }
        for e in edges
        if e["is_forward"] and max_flow > 0 and e["from"] in reachable and e["to"] not in reachable
    ]
    return {
        "source": source,
        "sink": sink,
        "resource": resource,
        "max_flow": max_flow,
        "bottleneck_pipes": bottleneck_pipes,
        "status": "flowing" if max_flow > 0 else "severed",
    }


def rank_resource_paths(
    network: dict[str, Any],
    *,
    source: str,
    sink: str,
    resource: str = "all",
    blocked_chokepoints: tuple[str, ...] | list[str] = (),
    max_hops: int = 4,
) -> dict[str, Any]:
    """Compare Fastest (min days), Widest (max capacity), and Most Resilient paths."""
    active = _filter_corridors(
        network, resource=resource, blocked_chokepoints=blocked_chokepoints
    )
    adj: dict[str, list[dict[str, Any]]] = {}
    for e in active:
        adj.setdefault(str(e["from"]), []).append(e)

    paths: list[dict[str, Any]] = []

    def dfs(node: str, visited: set[str], taken: list[dict[str, Any]]) -> None:
        if len(taken) > max_hops:
            return
        if node == sink and taken:
            days = sum(int(e.get("transit_days", 0)) for e in taken)
            cap = min(int(e["effective_capacity"]) for e in taken)
            cps = sorted(
                {
                    str(e.get("chokepoint", "none")).lower()
                    for e in taken
                    if str(e.get("chokepoint", "none")).lower() != "none"
                }
            )
            risk = sum(1 for cp in cps if cp in HIGH_RISK_CHOKEPOINTS)
            paths.append(
                {
                    "pipe_ids": [e["id"] for e in taken],
                    "labels": [e["label"] for e in taken],
                    "total_days": days,
                    "bottleneck_capacity": cap,
                    "chokepoints": cps,
                    "risk_exposure": risk,
                }
            )
            return
        for e in adj.get(node, []):
            nxt = str(e["to"])
            if nxt in visited:
                continue
            visited.add(nxt)
            taken.append(e)
            dfs(nxt, visited, taken)
            taken.pop()
            visited.remove(nxt)

    dfs(source, {source}, [])
    if not paths:
        return {"fastest": None, "widest": None, "most_resilient": None}

    fastest = min(paths, key=lambda p: (p["total_days"], -p["bottleneck_capacity"]))
    widest = max(paths, key=lambda p: (p["bottleneck_capacity"], -p["total_days"]))
    resilient = min(paths, key=lambda p: (p["risk_exposure"], p["total_days"], -p["bottleneck_capacity"]))
    return {"fastest": fastest, "widest": widest, "most_resilient": resilient}


def classify_component_resources(network: dict[str, Any], component_name: str) -> list[str]:
    """Map a BOM component name to Pipe-Web global resource / hardware classes."""
    text = component_name.lower()
    matched = [
        str(item["id"])
        for item in network.get("resource_catalog", [])
        if any(str(kw).lower() in text for kw in item.get("hardware_keywords", []))
    ]
    return matched or ["pcb_substrate", "mcu_silicon"]


def check_design_resource_availability(
    record: dict[str, Any],
    *,
    destination: str = "in-west-south",
    blocked_chokepoints: tuple[str, ...] | list[str] = (),
    network_path: str | Path | None = None,
) -> dict[str, Any]:
    """Check global resource, GPU, and supply-corridor availability for a Hardware-Box design."""
    network = load_pipeweb_network(network_path)
    nodes = network.get("nodes", [])
    valid_nodes = {str(n["id"]) for n in nodes}
    if destination not in valid_nodes:
        raise ValueError(
            f"Unknown destination hub {destination!r}. Valid hubs: {sorted(valid_nodes)}"
        )

    rows = bom_rows(record)
    component_reports: list[dict[str, Any]] = []

    for row in rows:
        comp_name = str(row["component"])
        specs_text = str(row.get("specifications", ""))
        resource_ids = classify_component_resources(network, f"{comp_name} {specs_text}")
        res_details: list[dict[str, Any]] = []

        for res_id in resource_ids:
            producers = [n for n in nodes if res_id in (n.get("resources") or {})]
            total_flow = 0
            best_days: int | None = None
            widest_cap = 0
            primary_hub: str | None = None
            bottlenecks: list[str] = []
            upgrades: list[str] = []

            for prod in producers:
                pid = str(prod["id"])
                if pid == destination:
                    total_flow += 100
                    best_days = 1 if best_days is None else min(best_days, 1)
                    widest_cap = max(widest_cap, 100)
                    primary_hub = primary_hub or str(prod["name"])
                    continue
                flow_res = compute_max_flow_min_cut(
                    network,
                    source=pid,
                    sink=destination,
                    resource=res_id,
                    blocked_chokepoints=blocked_chokepoints,
                )
                if flow_res["max_flow"] > 0:
                    total_flow += int(flow_res["max_flow"])
                    ranked = rank_resource_paths(
                        network,
                        source=pid,
                        sink=destination,
                        resource=res_id,
                        blocked_chokepoints=blocked_chokepoints,
                    )
                    if ranked["fastest"] is not None:
                        d = int(ranked["fastest"]["total_days"])
                        if best_days is None or d < best_days:
                            best_days = d
                            primary_hub = str(prod["name"])
                    if ranked["widest"] is not None:
                        widest_cap = max(widest_cap, int(ranked["widest"]["bottleneck_capacity"]))
                    for bp in flow_res["bottleneck_pipes"]:
                        bottlenecks.append(str(bp["label"]))
                        upgrades.append(str(bp["upgrade_label"]))

            score = (
                0
                if total_flow <= 0
                else min(
                    100,
                    round(35 + min(45.0, total_flow * 0.4) + (20 if len(producers) >= 2 else 5)),
                )
            )
            res_details.append(
                {
                    "resource_id": res_id,
                    "producer_count": len(producers),
                    "primary_hub": primary_hub,
                    "aggregate_max_flow": total_flow,
                    "fastest_days": best_days,
                    "widest_pipe_capacity": widest_cap,
                    "availability_score": score,
                    "bottlenecks": sorted(set(bottlenecks))[:3],
                    "recommended_upgrades": sorted(set(upgrades))[:2],
                }
            )

        comp_score = min((r["availability_score"] for r in res_details), default=0)
        status = (
            "SEVERED"
            if comp_score == 0
            else "BOTTLENECKED"
            if comp_score < 55
            else "CONSTRAINED"
            if comp_score < 80
            else "AVAILABLE"
        )
        component_reports.append(
            {
                "reference": row["reference"],
                "component": comp_name,
                "quantity": row["quantity"],
                "mapped_resources": resource_ids,
                "availability_score": comp_score,
                "status": status,
                "resource_details": res_details,
            }
        )

    overall = (
        round(sum(c["availability_score"] for c in component_reports) / len(component_reports))
        if component_reports
        else 0
    )
    if any(c["status"] == "SEVERED" for c in component_reports):
        verdict = "CRITICAL_SINGLE_POINT_FAILURE"
    elif any(c["status"] == "BOTTLENECKED" for c in component_reports):
        verdict = "BOTTLENECKED"
    elif overall < 80:
        verdict = "CONSTRAINED"
    else:
        verdict = "AVAILABLE"

    return {
        "contract": "hardware-box-pipeweb-v1",
        "device_id": record.get("id"),
        "device_name": record.get("name"),
        "destination": destination,
        "blocked_chokepoints": list(blocked_chokepoints),
        "overall_availability_score": overall,
        "verdict": verdict,
        "component_count": len(component_reports),
        "components": component_reports,
        "almanac_sources": network.get("almanac_sources", []),
    }
