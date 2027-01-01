# Hardware-Box

**Local-First Hardware Engineering Workbench — Device Registry, BOM/CAD/KiCad Analysis, Integrity Bundles & Pipe-Web Supply Availability.**

Hardware-Box is a Python workbench for documenting, validating, auditing, and stress-testing physical hardware designs (computing boards, AI GPU accelerators, PCBs, electronics, and mechanical parts) with deterministic offline checks and direct integration with [**Pipe-Web**](https://github.com/Gitcoder12/Pipe-Web) for global resource & GPU supply-chain availability.

---

## What Actually Ships Today (Verified)

| Module | CLI / API Surface | Capability |
|---|---|---|
| **Device & Component Registries** | `hardware-box init\|add\|update\|list\|show\|delete` · `catalog-*` | SQLite-backed device & MPN component catalog with strict JSON Schema validation (`device.schema.json`) and explicit `--yes` delete guard. |
| **Pipe-Web GPU & Resource Availability** | `hardware-box check-resources` · `POST /resource-availability` | Maps any BOM (`GPUs`, `HBM3E`, `ABF PCBs`, `MCUs`, `Copper`, `GaN`, `Rare Earths`, `Lithium`, `Cobalt`) onto Pipe-Web's global supply network using **Edmonds-Karp Max-Flow / Min-Cut** to report availability score (0–100), chokepoint outage impact (`taiwan_strait`, `malacca`, `suez`, `hormuz`, `panama`), bottleneck pipes, and upgrade recommendations. |
| **BOM & Sourcing Analysis** | `export-bom`, `supply-chain`, `cost-summary`, `procurement`, `catalog-link-device` | Validates BOM rows, exports UTF-8 CSVs, checks lifecycle (`active`/`nrnd`/`obsolete`), lead times, and single-source risk. |
| **Electrical & KiCad EDA Audits** | `check-electrical`, `kicad-bom`, `inspect-netlist`, `inspect-kicad`, `audit-kicad`, `inspect-eda-report`, `run-kicad-checks` | Parses KiCad CSV BOMs, XML netlists, native `.kicad_sch`/`.kicad_pcb` files, ERC/DRC reports, and declared electrical budgets. |
| **CAD Mesh & Mechanical Tolerance** | `inspect-cad`, `analyze-mesh`, `tolerance-stack`, `fit-check`, `suggest-fabrication` | Inspects STL/3MF/STEP metadata & mesh topology, runs unit-aware 1D tolerance stacks + statistical RSS hole/shaft fit checks, and suggests fabrication processes (FDM, SLA, SLS, CNC, PCB, laser). |
| **SHA-256 Integrity Bundles** | `manifest`, `verify-manifest`, `audit`, `bundle-create`, `bundle-verify`, `bundle-extract` | Seals hardware projects with SHA-256 manifests and safe ZIP extraction rejecting path traversal, symlinks, and duplicate entries. |
| **Optional REST API & UI** | `src/hardware_box/api.py` (FastAPI) · `streamlit` | Optional local HTTP API (`pip install -e ".[api]"`) and interactive dashboard. |

---

## Quickstart

```bash
git clone https://github.com/Gitcoder12/Hardware-Box.git
cd Hardware-Box
python -m pip install -e ".[dev]"

# 1. Validate device records (including the illustrative AI GPU Accelerator board)
hardware-box validate database/devices/example-controller.json
hardware-box validate database/devices/example-gpu-accelerator.json

# 2. Check global GPU, HBM & raw-material availability via Pipe-Web flow graph
hardware-box check-resources database/devices/example-gpu-accelerator.json \
  --dest in-west-south \
  --block taiwan_strait,malacca

# 3. Run declared electrical & CAD/tolerance checks
hardware-box check-electrical examples/device-electrical.json
hardware-box analyze-mesh examples/mechanical/tetrahedron.stl
hardware-box tolerance-stack examples/tolerance/bracket-stack.json

# 4. Run full test suite (152 tests across Python 3.10–3.13)
python -m pytest tests/ -q
```

---

## Hardware-Box × Pipe-Web Contract (`hardware-box-pipeweb-v1`)

`Hardware-Box` ships a synchronized snapshot of Pipe-Web's canonical global resource network (`src/hardware_box/data/pipeweb-resource-network.json`) and also accepts any live/updated Pipe-Web file via `--network <path>` or `PIPEWEB_NETWORK_PATH`:

- **Input:** Any validated Hardware-Box device record (`components` BOM) + target region (`in-west-south`, `us-west-gulf`, `eu-rotterdam-eindhoven`, etc.) + optional blocked global chokepoints.
- **Output:** Per-component and overall `availability_score` (0–100), `verdict` (`AVAILABLE`, `CONSTRAINED`, `BOTTLENECKED`, `CRITICAL_SINGLE_POINT_FAILURE`), fastest transit days, widest pipe capacity, exact Min-Cut bottleneck corridors, recommended capacity upgrades, and cited public Almanac sources (`USGS`, `EIA`, `Energy Institute`, `SEMI/SIA`, `FAO`).

---

## Repository Structure

```text
Hardware-Box/
├── src/hardware_box/       # Core Python package (CLI, API, BOM, CAD, KiCad, tolerance, bundles, pipeweb_bridge)
├── database/               # Device JSON schema & example device records (controller + AI GPU board)
├── examples/               # KiCad BOM/netlist/native PCB, STL/3MF meshes, ERC/DRC & tolerance fixtures
├── docs/                   # Architecture, engineering deep dive, hardware landscape & validation docs
└── tests/                  # 152+ automated unit, CLI, integrity & Pipe-Web bridge tests
```

---

## Scope Boundaries & Responsible Use

- **Authorized & Open Designs Only:** Hardware-Box is a documentation, analysis, and engineering verification workbench for open and authorized designs. It respects intellectual property and does not bypass hardware DRM or security locks.
- **Offline Reference Data:** Supply-chain availability scores use public annual statistical reference figures (`USGS`, `EIA`, `SEMI/SIA`, `FAO`) rather than private live distributor inventory.
- **Illustrative Fixtures:** Sample records under `database/devices/` and `examples/` are clearly marked illustrative and are not certified real-world manufacturing specs.
- See [MODEL_AUDIT_ROUTER.md](MODEL_AUDIT_ROUTER.md) for independent audit and merge-gate rules.

---

## License

Apache License 2.0. Individual hardware designs, CAD files, and documentation assets may carry their own explicitly declared licenses.
