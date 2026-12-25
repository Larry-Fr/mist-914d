#!/usr/bin/env python3
"""Pure-stdlib data, SQLite, encoding, environment, and output_contract probe."""
from __future__ import annotations

import csv, hashlib, importlib.metadata, importlib.util, io, json, math, os, platform, re, sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

SCHEMA_META_KEYS = frozenset({
    "$schema", "$id", "$defs", "definitions", "properties", "required",
    "allOf", "anyOf", "oneOf", "items", "additionalProperties",
})
MISSING_SENTINELS = frozenset({
    "", "na", "n/a", "nan", "nan.", "null", "none", "nil", "missing",
    "nd", "n.d.", "bdl", "#n/a", "#na", "#value!", "-", "--", "<lod", "<loq",
    "-999", "-9999", "9999", ".", "?",
})
UNIT_VAL_RE = re.compile(r"^\s*[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*[a-zA-Z\u03bc\u00b5\u2103\u00b0/%][a-zA-Z0-9\u03bc\u00b5\u2103\u00b0/^*-]*\s*$")
SECRET_KEY_RE = re.compile(r"(api[_-]?key|token|secret|password|passwd|pwd|access[_-]?key|private[_-]?key|credential)", re.IGNORECASE)
SECRET_VAL_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{12,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{10,})\b")
TABLE_EXTS = {".csv", ".tsv", ".json", ".jsonl", ".db", ".sqlite", ".sqlite3"}
SQLITE_EXTS = {".db", ".sqlite", ".sqlite3"}
PROBE_EXTS = TABLE_EXTS | {".txt"}
DICT_HINTS = ("dict", "schema", "glossary", "metadata", "units", "codebook")
CONSTRAINT_HINTS = ("constraint", "rule", "workorder", "design", "protocol")
IGNORED_DIRS = {"output", "out", "work", ".tmp", "__pycache__", ".git"}
EXCLUDED_FILES = {"case.json", "result.json", "audit_report.json", "statistical_results.json"}
SCI_PKGS = ("numpy", "scipy", "pandas", "statsmodels", "matplotlib", "seaborn", "sklearn", "PIL", "cairosvg", "pypdf", "sqlite3")

def is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))

def try_float(val: Any) -> float | None:
    if is_finite_number(val):
        return float(val)
    if isinstance(val, str):
        s = val.strip()  # No locale supplied: never infer comma grouping or decimal scale.
        if not s or s.lower() in MISSING_SENTINELS:
            return None
        try:
            f = float(s)
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None

def is_missing_sentinel(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, float):
        return not math.isfinite(val)
    if isinstance(val, int) and not isinstance(val, bool):
        return val in (-999, -9999)
    return isinstance(val, str) and val.strip().lower() in MISSING_SENTINELS

def probe_encoding(raw: bytes) -> tuple[str, str, bool, bool]:
    if raw.startswith(b"\xef\xbb\xbf"):
        t = raw.decode("utf-8-sig", errors="replace")
        return t, "utf-8-sig", True, "\ufffd" in t
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        enc = "utf-16-le" if raw.startswith(b"\xff\xfe") else "utf-16-be"
        t = raw.decode("utf-16", errors="replace")
        return t, enc, True, "\ufffd" in t
    for enc in (("utf-16-le", "utf-16-be") if b"\x00" in raw else ("utf-8", "gb18030")):
        try:
            t = raw.decode(enc)
            return t, enc, False, "\ufffd" in t
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8-replace", False, True

def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def load_json_sig(path: Path | str) -> Any:
    return json.loads(probe_encoding(Path(path).read_bytes())[0].lstrip("\ufeff"))

def find_schema_pollution(obj: Any) -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k) in SCHEMA_META_KEYS:
                hits.append(str(k))
            hits.extend(find_schema_pollution(v))
    elif isinstance(obj, list):
        for item in obj:
            hits.extend(find_schema_pollution(item))
    return sorted(set(hits))

def _redact_yaml_text(text: str) -> tuple[str, list[str]]:
    out_lines, redacted = [], []
    for line in text.splitlines():
        m = re.match(r"^(\s*-?\s*)([^:#=\s]+)(\s*[:=]\s*)(.*)$", line)
        if m and SECRET_KEY_RE.search(m.group(2)) and m.group(4).strip():
            out_lines.append(f"{m.group(1)}{m.group(2)}{m.group(3)}[REDACTED]")
            redacted.append(m.group(2))
        elif SECRET_VAL_RE.search(line):
            out_lines.append(SECRET_VAL_RE.sub("[REDACTED]", line))
            redacted.append("inline_secret")
        else:
            out_lines.append(line)
    return "\n".join(out_lines), list(dict.fromkeys(redacted))

def _pkg_version(pkg: str) -> str | None:
    if pkg == "sqlite3":
        return sqlite3.sqlite_version
    if importlib.util.find_spec(pkg) is None:
        return None
    try:
        return importlib.metadata.version({"PIL": "Pillow", "sklearn": "scikit-learn"}.get(pkg, pkg))
    except Exception:
        return "installed"

def probe_environment(input_dir: Path | str, work_dir: Path | str) -> dict[str, Any]:
    """Scan resources.yaml (redacting credentials) and probe scientific package versions."""
    in_p, wk_p = Path(input_dir).resolve(), Path(work_dir).resolve()
    candidates = [Path("/app/environment/resources.yaml"), wk_p.parent / "environment" / "resources.yaml", Path("/environment/resources.yaml")]
    seen_c, resources = set(), []
    for cand in candidates:
        key = str(cand)
        if key in seen_c:
            continue
        seen_c.add(key)
        try:
            if cand.is_file():
                clean_text, red_keys = _redact_yaml_text(probe_encoding(cand.read_bytes())[0])
                resources.append({"path": str(cand), "redacted_fields": red_keys, "content": clean_text[:4000], "truncated": len(clean_text) > 4000})
        except OSError as exc:
            resources.append({"path": str(cand), "error": str(exc)})
    versions = {p: _pkg_version(p) for p in SCI_PKGS}
    return {"python_version": platform.python_version(), "input_dir": str(in_p), "work_dir": str(wk_p), "packages": versions, "available_packages": {k: (v is not None) for k, v in versions.items()}, "resources_found": [r["path"] for r in resources if "error" not in r], "resources": resources}

def _is_art_key(key: str) -> bool:
    kl = key.lower()
    exact = {"statistical_results", "analysis_results", "analysis_report", "reproducible_script", "plot_script", "reports", "charts", "plots", "figures"}
    return kl in exact or any(w in kl for w in ("file", "path", "script", "plot", "chart", "figure", "preview", "report"))

def parse_output_contract(case_obj: Any) -> dict[str, Any]:
    """Parse output_contract in 4 modes: json_schema ($defs/allOf), field_list, kv_dict, default_fallback."""
    _TYPE_WORDS = {"string", "str", "number", "float", "integer", "int", "boolean", "bool", "object", "dict", "array", "list", "any", "null"}
    if isinstance(case_obj, dict) and "output_contract" in case_obj:
        raw = case_obj["output_contract"]
    elif isinstance(case_obj, dict) and ("case_id" in case_obj and str(case_obj["case_id"]).lower() not in _TYPE_WORDS and not any(k in case_obj for k in ("$schema", "properties", "required", "allOf", "$defs"))):
        raw = None
    else:
        raw = case_obj
    meta_found = sorted({str(k) for k in raw if str(k) in SCHEMA_META_KEYS}) if isinstance(raw, dict) else []
    if raw is None:
        return {"mode": "default_fallback", "required_keys": ["case_id", "status"], "optional_keys": [], "schema_meta_keys": [], "raw_summary": "default_fallback: [case_id, status]", "field_types": {}, "explicit_artifact_keys": []}
    if isinstance(raw, list):
        keys = list(dict.fromkeys(str(k).strip() for k in raw if str(k).strip() and str(k).strip() not in SCHEMA_META_KEYS))
        req, mode = (keys or ["case_id", "status"]), ("field_list" if keys else "default_fallback")
        return {"mode": mode, "required_keys": req, "optional_keys": [], "schema_meta_keys": [], "raw_summary": f"{mode}: {len(req)} keys", "field_types": {}, "explicit_artifact_keys": [k for k in req if _is_art_key(k)]}
    if isinstance(raw, dict):
        is_schema = any(k in raw for k in ("$schema", "properties", "required", "allOf", "$defs", "definitions")) or raw == {"type": "object"}
        if is_schema:
            props, req_list = {}, []
            defs = raw.get("$defs") if isinstance(raw.get("$defs"), dict) else (raw.get("definitions") if isinstance(raw.get("definitions"), dict) else {})
            for blk in [raw] + (raw.get("allOf") if isinstance(raw.get("allOf"), list) else []):
                if not isinstance(blk, dict):
                    continue
                if isinstance(blk.get("$ref"), str) and blk["$ref"].startswith(("#/$defs/", "#/definitions/")):
                    ref_blk = defs.get(blk["$ref"].split("/")[-1])
                    if isinstance(ref_blk, dict):
                        blk = ref_blk
                if isinstance(blk.get("properties"), dict):
                    props.update(blk["properties"])
                if isinstance(blk.get("required"), list):
                    req_list.extend(str(x) for x in blk["required"] if str(x) not in {"$schema", "properties", "required", "$defs", "definitions", "allOf"})
            _struct_meta = {"$schema", "properties", "required", "$defs", "definitions", "allOf"}
            req = list(dict.fromkeys(req_list))
            opt = [str(k) for k in props if str(k) not in _struct_meta and str(k) not in req]
            ftypes = {str(k): str(v.get("type") or "") for k, v in props.items() if isinstance(v, dict) and str(k) not in _struct_meta}
            return {"mode": "json_schema", "required_keys": req, "optional_keys": opt, "schema_meta_keys": meta_found, "raw_summary": f"json_schema: {len(req)} required, {len(opt)} optional", "field_types": ftypes, "explicit_artifact_keys": [k for k in (req + opt) if _is_art_key(k)]}
        keys = [str(k) for k in raw if str(k) not in SCHEMA_META_KEYS]
        ftypes = {str(k): (v if isinstance(v, str) else "") for k, v in raw.items() if str(k) not in SCHEMA_META_KEYS}
        req, mode = (keys or ["case_id", "status"]), ("kv_dict" if keys else "default_fallback")
        return {"mode": mode, "required_keys": req, "optional_keys": [], "schema_meta_keys": meta_found, "raw_summary": f"{mode}: {len(req)} keys", "field_types": ftypes, "explicit_artifact_keys": [k for k in req if _is_art_key(k)]}
    return {"mode": "default_fallback", "required_keys": ["case_id", "status"], "optional_keys": [], "schema_meta_keys": [], "raw_summary": "default_fallback: [case_id, status]", "field_types": {}, "explicit_artifact_keys": []}

def _iqr_outliers(nums: list[float]) -> int:
    if len(nums) < 4:
        return 0
    s = sorted(nums)
    def quantile(q: float) -> float:
        pos = q * (len(s) - 1)
        lo = int(pos)
        return s[lo] + (pos - lo) * (s[lo + 1] - s[lo])
    q1, q3 = quantile(0.25), quantile(0.75)
    iqr = q3 - q1
    return sum(1 for x in s if x < q1 - 1.5 * iqr or x > q3 + 1.5 * iqr)

def _empty_prof(row_count: int = 0) -> dict[str, Any]:
    return {"row_count": row_count, "col_count": 0, "exact_duplicate_rows": 0, "non_id_duplicate_rows": None, "duplicate_column_names": [], "sentinel_counts": {}, "zero_variance_columns": [], "small_sample_warning": row_count < 3, "numeric_scale_span_ratio": None, "columns": [], "candidate_grouping_columns": []}

def profile_table(headers: list[str], rows: list[list[Any]], pk_cols: set[str] | None = None) -> dict[str, Any]:
    n_rows, n_cols = len(rows), len(headers)
    exact_dups = n_rows - len({tuple(str(c) for c in r) for r in rows})
    dup_cols = [name for name, cnt in Counter(headers).items() if cnt > 1]
    pk_low = {c.lower() for c in (pk_cols or set())}
    non_id_idx = [i for i, h in enumerate(headers) if h.lower() not in pk_low and h.lower() != "id" and not h.lower().endswith("_id")]
    non_id_dups = None if not non_id_idx else (n_rows - len({tuple(str(r[i]) if i < len(r) else "" for i in non_id_idx) for r in rows}))
    columns, grouping, num_spans, zero_var, sentinels = [], [], [], [], Counter()
    for idx, name in enumerate(headers):
        col_vals = [r[idx] if idx < len(r) else "" for r in rows]
        missing, nums, unit_mixed, non_miss = 0, [], 0, []
        for v in col_vals:
            if is_missing_sentinel(v):
                missing += 1
                sentinels["<empty>" if (v is None or str(v).strip() == "") else str(v).strip()] += 1
            else:
                sv = str(v).strip()
                non_miss.append(sv)
                if (fv := try_float(v)) is not None:
                    nums.append(fv)
                elif UNIT_VAL_RE.match(sv):
                    unit_mixed += 1
        valid_n, uniq_n = len(nums), len(set(non_miss))
        ctype = "empty" if missing == n_rows else ("numeric_with_units" if unit_mixed > 0 else ("numeric" if valid_n >= max(1, (n_rows - missing) // 2) and valid_n > 0 else "categorical"))
        is_zv = valid_n >= 2 and min(nums) == max(nums)
        if is_zv:
            zero_var.append(name)
        ci: dict[str, Any] = {"name": name, "inferred_type": ctype, "missing_count": missing, "missing_rate": round(missing / n_rows, 4) if n_rows else 0.0, "valid_numeric_count": valid_n, "unique_count": uniq_n, "unit_mixed_count": unit_mixed, "is_zero_variance": is_zv, "low_sample": valid_n < 3 if ctype == "numeric" else (len(non_miss) < 3), "iqr_outlier_count": _iqr_outliers(nums)}
        ci["ambiguous_comma_count"] = sum(1 for v in non_miss if "," in v and re.fullmatch(r"[+-]?[\d.,]+(?:[eE][+-]?\d+)?", v) and any(c.isdigit() for c in v))
        if nums:
            lo, hi = min(nums), max(nums)
            ci["min"], ci["max"] = lo, hi
            if (hi - lo) > 0 and name.lower() not in pk_low and name.lower() != "id" and not name.lower().endswith("_id"):
                num_spans.append(hi - lo)
        columns.append(ci)
        if ctype == "categorical" or (ctype == "numeric" and len(set(nums)) <= 12):
            counts = Counter(non_miss)
            if 2 <= len(counts) <= 12 and len(counts) < n_rows:
                grouping.append({"column": name, "group_counts": dict(counts), "min_group_n": min(counts.values())})
    scale_ratio = round(max(num_spans) / min(num_spans), 2) if len(num_spans) >= 2 and min(num_spans) > 0 else None
    return {"row_count": n_rows, "col_count": n_cols, "exact_duplicate_rows": exact_dups, "non_id_duplicate_rows": non_id_dups, "duplicate_column_names": dup_cols, "sentinel_counts": dict(sentinels.most_common(15)), "zero_variance_columns": zero_var, "small_sample_warning": n_rows < 3 or any(g["min_group_n"] < 3 for g in grouping), "numeric_scale_span_ratio": scale_ratio, "columns": columns, "candidate_grouping_columns": grouping}

def _detect_delimiter(body: list[str], default: str) -> str:
    sample_lines = body[:10]
    if not sample_lines:
        return default
    best: tuple[tuple[float, int, float], str] | None = None
    for cand in (",", ";", "\t", "|"):
        counts = [len(row) for row in csv.reader(sample_lines, delimiter=cand) if row]
        if not counts or max(counts) <= 1:
            continue
        mean_c = sum(counts) / len(counts)
        score = (sum((c - mean_c) ** 2 for c in counts) / len(counts), -min(counts), -mean_c)
        if best is None or score < best[0]:
            best = (score, cand)
    if best is not None:
        return best[1]
    try:
        return csv.Sniffer().sniff("".join(sample_lines), delimiters=",;\t|").delimiter
    except csv.Error:
        return default

def probe_delimited_table(path: Path) -> dict[str, Any]:
    text, enc, has_bom, has_rep = probe_encoding(path.read_bytes())
    lines = list(io.StringIO(text, newline=""))
    preamble = 0
    while preamble < len(lines) and (not lines[preamble].strip() or lines[preamble].lstrip().startswith("#")):
        preamble += 1
    body = lines[preamble:]
    delim = "\t" if path.suffix.lower() == ".tsv" else (_detect_delimiter(body, ",") if body else ",")
    reader = csv.reader(body, delimiter=delim)
    headers = [h.strip() for h in next(reader, [])]
    data_rows, ragged = [], []
    line = preamble + reader.line_num + 1
    for row in reader:
        if len(row) != len(headers):
            ragged.append(line)
        data_rows.append(row)
        line = preamble + reader.line_num + 1
    prof = profile_table(headers, data_rows) if headers else _empty_prof()
    return {"kind": "delimited", "sha256": sha256_file(path), "size_bytes": path.stat().st_size, "encoding": enc, "has_bom": has_bom, "has_replacement_char": has_rep, "delimiter": delim, "preamble_line_count": preamble, "ragged_row_count": len(ragged), "ragged_row_numbers": ragged[:10], "corrupted": False, **prof}

def probe_json_table(path: Path, is_jsonl: bool) -> dict[str, Any]:
    text, enc, has_bom, has_rep = probe_encoding(path.read_bytes())
    base = {"kind": "jsonl" if is_jsonl else "json", "sha256": sha256_file(path), "size_bytes": path.stat().st_size, "encoding": enc, "has_bom": has_bom, "has_replacement_char": has_rep}
    try:
        if is_jsonl:
            records = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
        else:
            obj = json.loads(text)
            records = obj if isinstance(obj, list) else (obj.get("records") or obj.get("data") or obj.get("rows") or [] if isinstance(obj, dict) else [])
    except Exception as exc:
        return {**base, "corrupted": True, "error": str(exc), **_empty_prof()}
    dict_recs = [r for r in records if isinstance(r, dict)]
    headers = list(dict.fromkeys(str(k) for r in dict_recs for k in r))
    rows = [[r.get(h, "") for h in headers] for r in dict_recs]
    return {**base, "corrupted": False, **(profile_table(headers, rows) if headers else _empty_prof())}

def _sqlite_affinity_mismatches(schema: list[dict[str, Any]], rows: list[list[Any]]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for idx, col in enumerate(schema):
        decl = col["type"].strip().upper()
        non_miss = [r[idx] for r in rows if idx < len(r) and not is_missing_sentinel(r[idx])] if decl else []
        if not non_miss:
            continue
        if any(k in decl for k in ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC")):
            if (bad := sum(1 for v in non_miss if try_float(v) is None)) > 0:
                issues.append({"column": col["name"], "declared_type": col["type"], "issue": "text_in_numeric_column", "count": bad})
        elif any(k in decl for k in ("CHAR", "CLOB", "TEXT", "STR")):
            num_or_unit = sum(1 for v in non_miss if try_float(v) is not None or (isinstance(v, str) and bool(UNIT_VAL_RE.match(v.strip()))))
            if num_or_unit * 2 >= len(non_miss):
                issues.append({"column": col["name"], "declared_type": col["type"], "issue": "numeric_or_unit_in_text_column", "count": num_or_unit})
    return issues

def probe_sqlite_db(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"kind": "sqlite", "sha256": sha256_file(path), "size_bytes": path.stat().st_size, "corrupted": False, "tables": []}
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        cur = conn.cursor()
        for tname, obj_type in cur.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
            qname = '"' + tname.replace('"', '""') + '"'
            schema = [{"name": r[1], "type": r[2], "notnull": bool(r[3]), "pk": bool(r[5])} for r in cur.execute(f"PRAGMA table_info({qname})").fetchall()]
            total_rows = int(cur.execute(f"SELECT COUNT(*) FROM {qname}").fetchone()[0])
            headers = [c["name"] for c in schema]
            rows = [list(r) for r in cur.execute(f"SELECT * FROM {qname} LIMIT 5000").fetchall()]
            prof = profile_table(headers, rows, pk_cols={c["name"] for c in schema if c["pk"]}) if headers else _empty_prof(total_rows)
            prof["row_count"] = total_rows
            mismatches = _sqlite_affinity_mismatches(schema, rows) if obj_type == "table" else []
            info["tables"].append({"table_name": tname, "object_type": obj_type, "schema": schema, "profiled_rows": len(rows), "truncated_at_5000": total_rows > 5000, "type_affinity_mismatches": mismatches, **prof})
        info["row_count"] = sum(t["row_count"] for t in info["tables"])
    except sqlite3.Error as exc:
        info["corrupted"], info["error"] = True, str(exc)
    finally:
        if conn is not None:
            conn.close()
    return info

def probe_any_table(path: Path | str) -> dict[str, Any]:
    p, suf = Path(path), Path(path).suffix.lower()
    if suf in SQLITE_EXTS:
        return probe_sqlite_db(p)
    if suf in (".json", ".jsonl"):
        return probe_json_table(p, is_jsonl=(suf == ".jsonl"))
    if suf == ".txt":
        text, enc, has_bom, has_rep = probe_encoding(p.read_bytes())
        lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        if len(lines) >= 2 and any(len(next(csv.reader([lines[0]], delimiter=d))) >= 2 for d in ("\t", ",", ";", "|")):
            return probe_delimited_table(p)
        return {"kind": "text", "sha256": sha256_file(p), "size_bytes": p.stat().st_size, "encoding": enc, "has_bom": has_bom, "has_replacement_char": has_rep, "line_count": len(text.splitlines()), "corrupted": False}
    return probe_delimited_table(p)

def classify_role(hint: str, path: Path) -> str:
    low_h, suf = hint.lower(), path.suffix.lower()
    if suf in SQLITE_EXTS:
        return "tables"
    if any(w in low_h for w in DICT_HINTS) or any(w in path.stem.lower() for w in DICT_HINTS):
        return "dictionaries"
    if any(w in low_h for w in CONSTRAINT_HINTS) or any(w in path.stem.lower() for w in CONSTRAINT_HINTS):
        return "constraints"
    return "tables" if suf in TABLE_EXTS else "docs"

def probe_data_files(input_dir: Path | str) -> list[dict[str, Any]]:
    """Recursively scan CSV/TSV/TXT/JSON/JSONL/SQLite/DB files in input_dir."""
    root = Path(input_dir).resolve()
    if not root.is_dir():
        return []
    results: list[dict[str, Any]] = []
    for r, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.lower() not in IGNORED_DIRS and not d.startswith("."))
        for fname in sorted(files):
            fp = (Path(r) / fname).resolve()
            if fp.name.lower() in EXCLUDED_FILES or fp.name.lower() == "task.md" or fp.suffix.lower() not in PROBE_EXTS:
                continue
            try:
                probed = probe_any_table(fp)
            except Exception as exc:
                probed = {"kind": fp.suffix.lstrip(".").lower() or "unknown", "corrupted": True, "error": str(exc)}
            results.append({"path": str(fp), "name": fp.name, "role": classify_role(fp.name, fp), **probed})
    return results

def build_contract_skeleton(case_obj: dict[str, Any], contract: dict[str, Any]) -> dict[str, Any]:
    """Build a clean result.json starter skeleton with zero JSON-Schema meta keys."""
    meta = {"$schema", "properties", "required", "$defs", "definitions", "allOf", "anyOf", "oneOf", "additionalProperties"}
    ftypes = contract.get("field_types") or {}
    defaults = {"string": "", "array": [], "object": {}, "number": None, "integer": None, "boolean": False}
    skel: dict[str, Any] = {"case_id": case_obj.get("case_id", ""), "status": "partial"}
    for key in contract.get("required_keys") or []:
        if key in meta or key in skel:
            continue
        t = ftypes.get(key)
        skel[key] = defaults.get(t[0] if isinstance(t, list) and t else t, None)
    oc = case_obj.get("output_contract")
    strict_closed = isinstance(oc, dict) and oc.get("additionalProperties") is False
    for k, v in (("sources", []), ("change_records", []), ("uncertainty", [])):
        if k not in skel and (not strict_closed or k in ftypes):
            skel[k] = v
    return skel
