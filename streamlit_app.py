"""Hardware-Box: read-only hardware engineering workbench."""
from __future__ import annotations

import csv
import hashlib
import inspect
import io
import json
import math
import re
import stat
import struct
import sys
import zipfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent
_SRC_DIR = REPO_ROOT / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

_hb_analyze_electrical: Callable[[dict[str, Any]], dict[str, Any]] | None = None
_hb_validate_device: Callable[[object], list[str]] | None = None
try:
    from hardware_box.electrical import analyze_electrical as _hb_analyze_electrical
    from hardware_box.validation import validate_device as _hb_validate_device
except ImportError:  # pragma: no cover - standalone fallback without src/
    pass

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_V1_HINT_KEYS = {"schema_version", "revision", "interfaces", "provenance", "electrical"}
_BOM_REF_ALIASES = ("references", "reference", "refs", "ref", "designators", "designator")
_BOM_VAL_ALIASES = ("value", "valuepart", "component", "name", "part", "description")

_SAMPLE_DEVICE_FILES: dict[str, Path] = {
    "Example Controller (v1 schema)": REPO_ROOT / "database/devices/example-controller.json",
    "5V Controller + Electrical Budget (v1 schema)": REPO_ROOT / "examples/device-electrical.json",
    "Minimal Device Record": REPO_ROOT / "examples/device-record.json",
}
_SAMPLE_STACK_FILES: dict[str, Path] = {
    "Symmetric 3-part stack (examples/tolerance-stack.json)": REPO_ROOT / "examples/tolerance-stack.json",
    "Bracket mounting stack (examples/tolerance/bracket-stack.json)": REPO_ROOT / "examples/tolerance/bracket-stack.json",
}
_SAMPLE_STL_FILE = REPO_ROOT / "examples/mechanical/tetrahedron.stl"
_SAMPLE_BOM_FILE = REPO_ROOT / "examples/kicad/bom.csv"


def _stretch_kwargs(widget_fn: Any) -> dict[str, Any]:
    """Use width='stretch' on Streamlit >=1.50 and use_container_width on older 1.x releases."""
    params = inspect.signature(widget_fn).parameters
    if "width" in params:
        return {"width": "stretch"}
    return {"use_container_width": True}


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _norm_header(header: str) -> str:
    return "".join(ch.lower() for ch in header if ch.isalnum())


def _split_references(raw: str) -> list[str]:
    return [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]


def validate_device_payload(obj: Any, mode: str = "auto") -> dict[str, Any]:
    """Validate a parsed JSON device payload in minimal, v1 strict, or auto mode."""
    if not isinstance(obj, dict):
        return {
            "valid": False,
            "mode_used": mode,
            "errors": ["Root JSON value must be an object ({...})."],
            "electrical": None,
        }

    if mode == "auto":
        effective_mode = "v1" if (set(obj.keys()) & _V1_HINT_KEYS) else "minimal"
    elif mode in {"v1", "minimal"}:
        effective_mode = mode
    else:
        raise ValueError(f"Unsupported validation mode: {mode!r}")

    errors: list[str]
    if effective_mode == "v1" and _hb_validate_device is not None:
        errors = _hb_validate_device(obj)
    else:
        errors = [
            f"Missing or empty: {key}"
            for key in ("id", "name", "category", "manufacturer")
            if not isinstance(obj.get(key), str) or not obj[key].strip()
        ]
        if "components" in obj and not isinstance(obj["components"], list):
            errors.append("components must be an array")
        if effective_mode == "v1":
            for key in ("revision", "components", "interfaces", "provenance"):
                if key not in obj:
                    errors.append(f"{key}: missing required field")

    electrical: dict[str, Any] | None = None
    if "electrical" in obj and _hb_analyze_electrical is not None:
        electrical = _hb_analyze_electrical(obj)

    return {
        "valid": not errors,
        "mode_used": effective_mode,
        "errors": errors,
        "electrical": electrical,
    }


def analyze_stack_payload(payload: Any, unit: str = "mm") -> dict[str, Any]:
    """Analyze a 1D tolerance stack JSON payload (symmetric or asymmetric tolerances)."""
    if not isinstance(payload, dict):
        raise TypeError("Tolerance stack root must be a JSON object")
    dims = payload.get("dimensions")
    if not isinstance(dims, list) or not dims:
        raise ValueError("dimensions must be a non-empty list")

    nominal_total = 0.0
    wc_plus = 0.0
    wc_minus = 0.0
    rss_plus_sq = 0.0
    rss_minus_sq = 0.0
    contributors: list[dict[str, Any]] = []

    for index, entry in enumerate(dims, start=1):
        if not isinstance(entry, dict):
            raise TypeError(f"dimensions[{index - 1}] must be an object")
        name = str(entry.get("name", f"Dim {index}"))
        nominal = _finite_number(entry.get("nominal"), f"{name}.nominal")

        raw_dir = entry.get("direction", entry.get("sign", 1))
        if isinstance(raw_dir, str):
            direction_map = {"+": 1.0, "+1": 1.0, "1": 1.0, "-": -1.0, "-1": -1.0}
            if raw_dir.strip() not in direction_map:
                raise ValueError(f"{name}.direction must be +1 or -1")
            coeff = direction_map[raw_dir.strip()]
        else:
            coeff = _finite_number(raw_dir, f"{name}.direction")
            if coeff == 0:
                raise ValueError(f"{name}.direction must be non-zero")

        if "tolerance" in entry:
            sym = _finite_number(entry["tolerance"], f"{name}.tolerance")
            if sym < 0:
                raise ValueError(f"{name}.tolerance must be non-negative")
            t_plus = sym
            t_minus = sym
        elif "tolerance_plus" in entry or "tolerance_minus" in entry:
            t_plus = _finite_number(entry.get("tolerance_plus", 0.0), f"{name}.tolerance_plus")
            t_minus = _finite_number(entry.get("tolerance_minus", 0.0), f"{name}.tolerance_minus")
            if t_plus < 0 or t_minus < 0:
                raise ValueError(f"{name} tolerances must be non-negative")
        else:
            raise ValueError(f"{name} must provide 'tolerance' or 'tolerance_plus'/'tolerance_minus'")

        scale = abs(coeff)
        plus_contrib = (t_plus if coeff > 0 else t_minus) * scale
        minus_contrib = (t_minus if coeff > 0 else t_plus) * scale

        nominal_total += coeff * nominal
        wc_plus += plus_contrib
        wc_minus += minus_contrib
        rss_plus_sq += plus_contrib**2
        rss_minus_sq += minus_contrib**2
        contributors.append({
            "name": name,
            "nominal": nominal,
            "direction": coeff,
            "plus_contribution": round(plus_contrib, 6),
            "minus_contribution": round(minus_contrib, 6),
        })

    rss_plus = math.sqrt(rss_plus_sq)
    rss_minus = math.sqrt(rss_minus_sq)
    return {
        "unit": unit,
        "contributors": len(dims),
        "nominal": round(nominal_total, 6),
        "worst_case": [round(nominal_total - wc_minus, 6), round(nominal_total + wc_plus, 6)],
        "worst_case_plus": round(wc_plus, 6),
        "worst_case_minus": round(wc_minus, 6),
        "rss_tolerance": round(max(rss_plus, rss_minus), 6),
        "rss_range": [round(nominal_total - rss_minus, 6), round(nominal_total + rss_plus, 6)],
        "breakdown": contributors,
    }


def classify_fit(hmin: float, hmax: float, smin: float, smax: float, unit: str = "mm") -> dict[str, Any]:
    """Classify a 1D cylindrical hole/shaft fit from min/max limits."""
    hmin = _finite_number(hmin, "hole minimum")
    hmax = _finite_number(hmax, "hole maximum")
    smin = _finite_number(smin, "shaft minimum")
    smax = _finite_number(smax, "shaft maximum")
    if hmin > hmax or smin > smax:
        raise ValueError("Minimum dimensions must not exceed maximum dimensions.")
    low = hmin - smax
    high = hmax - smin
    fit = "Clearance" if low > 0 else "Interference" if high < 0 else "Transition"
    return {
        "fit": fit,
        "minimum_clearance": round(low, 6),
        "maximum_clearance": round(high, 6),
        "unit": unit,
    }


def parse_stl(data: bytes) -> dict[str, Any]:
    """Inspect binary or UTF-8 ASCII STL bytes and compute bounds, area, and volume estimate."""
    triangles: list[list[tuple[float, float, float]]] = []
    encoding = "ascii"
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if 84 + count * 50 == len(data):
            if count == 0:
                raise ValueError("Binary STL contains zero triangles.")
            encoding = "binary"
            for i in range(count):
                v = struct.unpack_from("<12fH", data, 84 + i * 50)
                tri = [
                    (float(v[3]), float(v[4]), float(v[5])),
                    (float(v[6]), float(v[7]), float(v[8])),
                    (float(v[9]), float(v[10]), float(v[11])),
                ]
                if not all(math.isfinite(coord) for pt in tri for coord in pt):
                    raise ValueError("STL contains non-finite vertex coordinates.")
                triangles.append(tri)
    if not triangles:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("File is neither a valid binary STL nor UTF-8 ASCII STL.") from exc
        vertices: list[tuple[float, float, float]] = []
        for line in text.splitlines():
            parts = line.strip().split()
            if len(parts) == 4 and parts[0].lower() == "vertex":
                pt = (float(parts[1]), float(parts[2]), float(parts[3]))
                if not all(math.isfinite(coord) for coord in pt):
                    raise ValueError("STL contains non-finite vertex coordinates.")
                vertices.append(pt)
        if not vertices or len(vertices) % 3 != 0:
            raise ValueError("No complete STL triangle groups found.")
        triangles = [vertices[i : i + 3] for i in range(0, len(vertices), 3)]

    points = [p for triangle in triangles for p in triangle]
    lo = [min(p[i] for p in points) for i in range(3)]
    hi = [max(p[i] for p in points) for i in range(3)]
    degenerate = 0
    volume = 0.0
    surface_area = 0.0
    for a, b, c in triangles:
        ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        cross = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        cross_sq = cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2
        if cross_sq < 1e-20:
            degenerate += 1
        surface_area += 0.5 * math.sqrt(cross_sq)
        volume += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            + a[1] * (b[2] * c[0] - b[0] * c[2])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        ) / 6.0

    return {
        "encoding": encoding,
        "triangles": len(triangles),
        "vertices": len(points),
        "bounds_min": [round(x, 6) for x in lo],
        "bounds_max": [round(x, 6) for x in hi],
        "size": [round(hi[i] - lo[i], 6) for i in range(3)],
        "surface_area_estimate": round(surface_area, 6),
        "degenerate_triangles": int(degenerate),
        "signed_mesh_volume_estimate": round(volume, 6),
        "note": "Triangle-soup estimate only. Confirm watertightness and orientation in CAD.",
    }


def inspect_bom_csv(raw_bytes: bytes) -> dict[str, Any]:
    """Parse a KiCad BOM CSV (comma or semicolon delimited) and flag duplicate refs / missing values."""
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("BOM CSV must be UTF-8 encoded.") from exc

    stripped = text.strip()
    if not stripped:
        return {
            "component_rows": 0,
            "total_references": 0,
            "reference_column": None,
            "value_column": None,
            "duplicate_references": [],
            "missing_value_rows": [],
            "missing_reference_rows": [],
            "rows": [],
        }

    first_line = stripped.splitlines()[0]
    delimiter = ";" if (";" in first_line and "," not in first_line) else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV contains no header row.")

    clean_rows: list[dict[str, str]] = []
    for raw_row in reader:
        cleaned = {str(k): ("" if v is None else str(v)) for k, v in raw_row.items() if k is not None}
        if any(val.strip() for val in cleaned.values()):
            clean_rows.append(cleaned)

    keys = {_norm_header(k): k for k in reader.fieldnames if k}
    ref_key = next((keys[alias] for alias in _BOM_REF_ALIASES if alias in keys), None)
    val_key = next((keys[alias] for alias in _BOM_VAL_ALIASES if alias in keys), None)

    ref_counts: Counter[str] = Counter()
    missing_value_rows: list[int] = []
    missing_ref_rows: list[int] = []

    for index, row in enumerate(clean_rows, start=2):
        if ref_key:
            refs = _split_references(row.get(ref_key, ""))
            if not refs:
                missing_ref_rows.append(index)
            ref_counts.update(refs)
        if val_key and not row.get(val_key, "").strip():
            missing_value_rows.append(index)

    duplicates = sorted(ref for ref, count in ref_counts.items() if count > 1)
    return {
        "component_rows": len(clean_rows),
        "total_references": sum(ref_counts.values()),
        "reference_column": ref_key,
        "value_column": val_key,
        "delimiter": delimiter,
        "duplicate_references": duplicates,
        "missing_value_rows": missing_value_rows,
        "missing_reference_rows": missing_ref_rows,
        "rows": clean_rows,
    }


def inspect_zip(data: bytes) -> dict[str, Any]:
    """Scan a project ZIP archive for unsafe paths, symlinks, and duplicate entries."""
    files: list[dict[str, Any]] = []
    unsafe_paths: list[str] = []
    symlink_paths: list[str] = []
    duplicate_paths: list[str] = []
    seen_paths: set[str] = set()
    total_bytes = 0

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for item in zf.infolist():
            name = item.filename
            path = PurePosixPath(name)
            if name in seen_paths:
                duplicate_paths.append(name)
            seen_paths.add(name)

            mode = (item.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                symlink_paths.append(name)

            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in name
                or bool(_WINDOWS_DRIVE_RE.match(name))
            ):
                unsafe_paths.append(name)
            elif not item.is_dir():
                files.append({"path": name, "bytes": item.file_size})
                total_bytes += item.file_size

    valid_zip = not unsafe_paths and not symlink_paths and not duplicate_paths
    return {
        "valid_zip": valid_zip,
        "files": files,
        "unsafe_paths": sorted(set(unsafe_paths)),
        "symlink_paths": sorted(set(symlink_paths)),
        "duplicate_paths": sorted(set(duplicate_paths)),
        "total_bytes": total_bytes,
    }


def _build_sample_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, source in (
            ("device/example-controller.json", REPO_ROOT / "database/devices/example-controller.json"),
            ("kicad/bom.csv", _SAMPLE_BOM_FILE),
            ("mechanical/tetrahedron.stl", _SAMPLE_STL_FILE),
        ):
            if source.is_file():
                zf.writestr(rel, source.read_bytes())
        if not zf.namelist():
            zf.writestr("README.txt", b"Hardware-Box sample bundle\n")
    return buf.getvalue()


def report_download(data: dict[str, Any], name: str) -> None:
    st.download_button(
        "Download JSON report",
        json.dumps(data, indent=2),
        file_name=name,
        mime="application/json",
        **_stretch_kwargs(st.download_button),
    )


def render_app() -> None:
    st.set_page_config(page_title="Hardware-Box", page_icon="🔧", layout="wide")
    st.title("🔧 Hardware-Box")
    st.caption("Open-source engineering workbench · read-only analysis · Apache-2.0")

    with st.sidebar:
        page = st.radio(
            "Workspace",
            [
                "Overview",
                "Device records",
                "Tolerance & fit",
                "STL inspection",
                "KiCad BOM",
                "Project integrity",
            ],
        )
        st.caption("Uploaded files are processed in memory and are not saved by this app.")

    if page == "Overview":
        st.subheader("Understand hardware. Verify the details.")
        st.write(
            "Inspect device records, calculate tolerance stacks, review mechanical meshes and "
            "PCB bills of materials, and verify project bundles."
        )
        cols = st.columns(4)
        for col, (label, value) in zip(
            cols,
            [
                ("Device data", "JSON v1"),
                ("Mechanical", "STL"),
                ("PCB", "KiCad BOM"),
                ("Integrity", "ZIP + SHA-256"),
            ],
            strict=True,
        ):
            col.metric(label, value)
        st.markdown(
            """
            - **Device records:** validate Hardware-Box v1 or minimal JSON metadata and screen declared electrical budgets.
            - **Tolerance & fit:** 1D worst-case and RSS stack calculations (symmetric or asymmetric tolerances); hole/shaft fit.
            - **STL inspection:** binary/ASCII mesh bounds, surface area, triangle count and degenerate facets.
            - **KiCad BOM:** component rows, multi-designator parsing, duplicate references and missing values.
            - **Project integrity:** ZIP path-safety, symlink, duplicate-entry scan and SHA-256 digest.
            """
        )
        st.info(
            "Engineering support only. Results do not replace CAD validation, simulation, "
            "ERC/DRC, GD&T or manufacturing sign-off."
        )

    elif page == "Device records":
        st.subheader("Device record validation")
        available_samples = {label: p for label, p in _SAMPLE_DEVICE_FILES.items() if p.is_file()}
        col_mode, col_sample = st.columns(2)
        with col_mode:
            mode_label = st.radio(
                "Validation profile",
                ["Auto (v1 if schema fields present)", "Hardware-Box v1 strict", "Minimal metadata"],
                horizontal=True,
            )
        with col_sample:
            sample_choice = st.selectbox(
                "Try a built-in sample (optional)",
                ["None (use uploaded file)", *available_samples.keys()],
            )

        mode_map = {
            "Auto (v1 if schema fields present)": "auto",
            "Hardware-Box v1 strict": "v1",
            "Minimal metadata": "minimal",
        }
        upload = st.file_uploader("Upload device JSON", type=["json"])
        raw_bytes: bytes | None = None
        source_label = ""
        if upload is not None:
            raw_bytes = upload.getvalue()
            source_label = upload.name
        elif sample_choice in available_samples:
            sample_path = available_samples[sample_choice]
            raw_bytes = sample_path.read_bytes()
            source_label = sample_path.name

        if raw_bytes is not None:
            try:
                obj = json.loads(raw_bytes.decode("utf-8-sig"))
                outcome = validate_device_payload(obj, mode=mode_map[mode_label])
                if outcome["errors"]:
                    st.error(f"Record needs correction ({outcome['mode_used']} profile · {source_label})")
                    for error in outcome["errors"]:
                        st.write(f"- {error}")
                else:
                    st.success(f"Record is valid ({outcome['mode_used']} profile · {source_label})")
                    a, b, c = st.columns(3)
                    a.metric("Device", str(obj.get("name", "")))
                    b.metric("Components", len(obj.get("components", [])))
                    c.metric("Fields", len(obj))
                    electrical = outcome["electrical"]
                    if electrical is not None:
                        st.markdown("**Electrical budget screening**")
                        totals = electrical.get("totals", {})
                        e1, e2 = st.columns(2)
                        curr = totals.get("estimated_current_a")
                        pwr = totals.get("estimated_power_w")
                        e1.metric("Estimated current", f"{curr} A" if curr is not None else "Unknown")
                        e2.metric("Estimated power", f"{pwr} W" if pwr is not None else "Unknown")
                        if electrical.get("checks"):
                            st.dataframe(
                                electrical["checks"],
                                hide_index=True,
                                **_stretch_kwargs(st.dataframe),
                            )
                    st.json(obj)
                    report_download(
                        {
                            "valid": True,
                            "mode": outcome["mode_used"],
                            "source": source_label,
                            "device": obj,
                            "electrical": electrical,
                            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                        },
                        "device-review.json",
                    )
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                st.error(f"Could not read JSON: {exc}")
        else:
            st.code(
                '{"id":"controller-001","name":"Example Controller","category":"electronics","manufacturer":"Example Labs","components":[]}',
                language="json",
            )

    elif page == "Tolerance & fit":
        st.subheader("Tolerance stack analysis")
        unit = st.selectbox("Unit", ["mm", "cm", "in"])
        mode = st.radio("Analysis", ["Tolerance stack", "Hole / shaft fit"], horizontal=True)
        if mode == "Tolerance stack":
            sample_options = {label: p for label, p in _SAMPLE_STACK_FILES.items() if p.is_file()}
            default_payload = {
                "dimensions": [
                    {"name": "A", "nominal": 20, "tolerance": 0.10},
                    {"name": "B", "nominal": 10, "tolerance": 0.05},
                    {"name": "C", "nominal": 5, "tolerance": 0.02},
                ]
            }
            preset = st.selectbox(
                "Load preset",
                ["Default symmetric stack", *sample_options.keys()],
            )
            if preset in sample_options:
                initial_text = sample_options[preset].read_text(encoding="utf-8")
            else:
                initial_text = json.dumps(default_payload, indent=2)

            raw = st.text_area("Dimensions JSON", initial_text, height=210)
            if st.button("Calculate stack", type="primary"):
                try:
                    result = analyze_stack_payload(json.loads(raw), unit=unit)
                    a, b, c = st.columns(3)
                    a.metric("Nominal", f"{result['nominal']:g} {unit}")
                    wc_lo, wc_hi = result["worst_case"]
                    b.metric("Worst-case range", f"{wc_lo:g} – {wc_hi:g} {unit}")
                    c.metric("RSS tolerance", f"±{result['rss_tolerance']:.4g} {unit}")
                    st.dataframe(
                        result["breakdown"],
                        hide_index=True,
                        **_stretch_kwargs(st.dataframe),
                    )
                    report_download(result, "tolerance-stack.json")
                except (json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
                    st.error(f"Invalid dimensions: {exc}")
        else:
            a, b = st.columns(2)
            with a:
                st.markdown("**Hole**")
                hmin = st.number_input("Hole minimum", value=10.0)
                hmax = st.number_input("Hole maximum", value=10.1)
            with b:
                st.markdown("**Shaft**")
                smin = st.number_input("Shaft minimum", value=9.95)
                smax = st.number_input("Shaft maximum", value=10.0)
            if st.button("Classify fit", type="primary"):
                try:
                    fit_result = classify_fit(hmin, hmax, smin, smax, unit=unit)
                    st.metric("Fit classification", fit_result["fit"])
                    st.write(
                        f"Clearance interval: {fit_result['minimum_clearance']:.4f} "
                        f"to {fit_result['maximum_clearance']:.4f} {unit}"
                    )
                    report_download(fit_result, "fit-analysis.json")
                except (ValueError, TypeError) as exc:
                    st.error(str(exc))
        st.caption("RSS assumes independent contributors. This simplified 1D model is not GD&T validation.")

    elif page == "STL inspection":
        st.subheader("STL mesh inspection")
        unit = st.selectbox("Coordinate unit", ["Unknown", "mm", "cm", "m", "in"])
        upload = st.file_uploader("Upload STL", type=["stl"])
        col_inspect, col_sample = st.columns(2)
        run_upload = col_inspect.button("Inspect mesh", type="primary", disabled=upload is None)
        run_sample = col_sample.button(
            "Inspect sample tetrahedron.stl",
            disabled=not _SAMPLE_STL_FILE.is_file(),
        )
        stl_bytes: bytes | None = None
        stl_name = ""
        if run_upload and upload is not None:
            stl_bytes = upload.getvalue()
            stl_name = upload.name
        elif run_sample and _SAMPLE_STL_FILE.is_file():
            stl_bytes = _SAMPLE_STL_FILE.read_bytes()
            stl_name = _SAMPLE_STL_FILE.name

        if stl_bytes is not None:
            try:
                result = parse_stl(stl_bytes)
                result["coordinate_unit"] = unit
                result["file"] = stl_name
                a, b, c, d = st.columns(4)
                a.metric("Triangles", f"{result['triangles']:,}")
                b.metric("Degenerate", result["degenerate_triangles"])
                c.metric("Encoding", result["encoding"])
                d.metric("Unit", unit)
                st.write("Bounding-box size:", result["size"], unit)
                st.json(result)
                report_download(result, "stl-inspection.json")
            except (ValueError, struct.error) as exc:
                st.error(f"STL inspection failed: {exc}")

    elif page == "KiCad BOM":
        st.subheader("KiCad bill-of-materials review")
        upload = st.file_uploader("Upload BOM CSV", type=["csv"])
        use_sample_bom = st.button(
            "Inspect sample KiCad BOM (examples/kicad/bom.csv)",
            disabled=not _SAMPLE_BOM_FILE.is_file(),
        )
        bom_bytes: bytes | None = None
        bom_name = ""
        if upload is not None:
            bom_bytes = upload.getvalue()
            bom_name = upload.name
        elif use_sample_bom and _SAMPLE_BOM_FILE.is_file():
            bom_bytes = _SAMPLE_BOM_FILE.read_bytes()
            bom_name = _SAMPLE_BOM_FILE.name

        if bom_bytes is not None:
            try:
                summary = inspect_bom_csv(bom_bytes)
                if summary["component_rows"] == 0:
                    st.warning("CSV contains no component rows.")
                else:
                    a, b, c, d = st.columns(4)
                    a.metric("Component rows", summary["component_rows"])
                    b.metric("Total refs", summary["total_references"])
                    c.metric("Duplicate refs", len(summary["duplicate_references"]))
                    d.metric("Missing values", len(summary["missing_value_rows"]))
                    if summary["reference_column"] is None:
                        st.warning("No reference/designator column was detected.")
                    if summary["duplicate_references"]:
                        st.error(
                            "Duplicate reference designators: "
                            + ", ".join(summary["duplicate_references"])
                        )
                    if summary["missing_value_rows"]:
                        st.warning(
                            "Missing values on CSV line(s): "
                            + ", ".join(str(line) for line in summary["missing_value_rows"])
                        )
                    st.dataframe(
                        summary["rows"],
                        hide_index=True,
                        **_stretch_kwargs(st.dataframe),
                    )
                    report_payload = {k: v for k, v in summary.items() if k != "rows"}
                    report_payload["source"] = bom_name
                    report_download(report_payload, "bom-review.json")
            except (ValueError, csv.Error) as exc:
                st.error(f"BOM review failed: {exc}")

    elif page == "Project integrity":
        st.subheader("Project ZIP integrity")
        upload = st.file_uploader("Upload project ZIP", type=["zip"])
        col_run, col_sample = st.columns(2)
        run_upload = col_run.button("Inspect bundle", type="primary", disabled=upload is None)
        run_sample = col_sample.button("Inspect sample safe bundle")

        zip_bytes: bytes | None = None
        if run_upload and upload is not None:
            zip_bytes = upload.getvalue()
        elif run_sample:
            zip_bytes = _build_sample_zip()

        if zip_bytes is not None:
            try:
                result = inspect_zip(zip_bytes)
                result["archive_sha256"] = hashlib.sha256(zip_bytes).hexdigest()
                if result["valid_zip"]:
                    st.success("ZIP passed path-safety, symlink, and duplicate-entry checks.")
                else:
                    st.error("Unsafe archive entries detected.")
                    if result["unsafe_paths"]:
                        st.write("Unsafe paths:", result["unsafe_paths"])
                    if result["symlink_paths"]:
                        st.write("Symlink entries:", result["symlink_paths"])
                    if result["duplicate_paths"]:
                        st.write("Duplicate paths:", result["duplicate_paths"])
                a, b, c = st.columns(3)
                a.metric("Files", len(result["files"]))
                b.metric("Total bytes", f"{result['total_bytes']:,}")
                c.metric(
                    "Issues",
                    len(result["unsafe_paths"])
                    + len(result["symlink_paths"])
                    + len(result["duplicate_paths"]),
                )
                st.dataframe(
                    result["files"],
                    hide_index=True,
                    **_stretch_kwargs(st.dataframe),
                )
                report_download(result, "project-integrity.json")
            except (zipfile.BadZipFile, ValueError) as exc:
                st.error(f"Bundle inspection failed: {exc}")

    st.divider()
    st.caption("Hardware-Box · Apache-2.0 · Validate all results before design release.")


if __name__ == "__main__":
    render_app()
