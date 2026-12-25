#!/usr/bin/env python3
"""Pure-stdlib single CLI (inspect / checkpoint / audit) for multistep scientific data analysis."""
from __future__ import annotations

import argparse, ast, json, math, re, sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import data_probe  # noqa: E402
from stage_ledger import checkpoint, replay, problems, validate
import media_probe  # noqa: E402
from claim_checks import check_membership, check_report

VALID_STATUSES = {"success", "partial", "needs_review", "failed"}
SCHEMA_META_KEYS = {"$schema", "properties", "required", "$defs", "allOf"}
ARTIFACT_EXTS = {".csv", ".tsv", ".json", ".jsonl", ".md", ".txt", ".py", ".png", ".pdf", ".svg", ".html", ".xlsx", ".parquet"}
MEDIA_EXTS = {".png", ".pdf", ".svg"}
OWN_SCRIPTS = {"pipeline_kit.py", "data_probe.py", "media_probe.py", "stat_methods.py"}
EXCLUDED_KEYS = {"case_id", "status", "summary", "results", "limits", "uncertainty", "warnings", "errors", "notes", "logs", "sources", "change_records", "change_log", "unit", "units", "x_unit", "y_unit", "title", "caption", "description", "conclusion", "reproducible_command", "command", "sql_queries", "method", "methods", "key_findings", "recommendations", "pipeline_checkpoints", "output_contract"}
EXCLUDED_PREFIXES = ("source", "input", "missing", "reference", "expected")
PATH_KEY_HINTS = ("file", "path", "script", "figure", "plot", "chart", "image", "report", "table", "artifact", "output", "csv", "json", "png", "pdf", "svg")
URL_RE = re.compile(r"^(?:https?|ftp|file|doi):", re.IGNORECASE)
UNIT_RATIO_RE = re.compile(r"^[A-Za-z\u03bc\u00b5%\u00b0]{1,8}/[A-Za-z0-9\u03bc\u00b5^\u00b2\u00b3\-]{1,12}$")
NUM_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?%?")
INFLATE_HINTS = ("join", "merge", "concat", "expand", "resample", "bootstrap")
DROP_HINTS = ("filter", "dedup", "clean", "drop", "trim", "subset", "merge", "join", "split", "qc", "outlier", "na", "missing")
STOCHASTIC_HINTS = ("train_test_split", "KMeans", "RandomForest", "GradientBoosting", "permutation", "bootstrap", "shuffle", "randint", "normal", "uniform")
SEED_HINTS = ("seed", "random_state", "default_rng")
STAT_KEY_SKIP = {"stage", "seq", "schema_version", "exit_code", "size_bytes", "port", "year", "timestamp", "rollback_to", "dpi", "width", "height", "line"}

def _number(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"Nonfinite JSON number {token}")
    return value

def _non_empty(val: Any) -> bool:
    return val is not None and (True if isinstance(val, (bool, int, float)) else (bool(val.strip()) if isinstance(val, str) else bool(val)))

def _read_text(path: Path, max_chars: int = 0) -> str:
    txt = data_probe.probe_encoding(path.read_bytes())[0]
    return txt[:max_chars] if max_chars > 0 else txt

def _load_json_safe(path: Path) -> tuple[Any, str | None]:
    if not path.is_file():
        return None, f"File not found: {path}"
    try:
        return json.loads(_read_text(path).lstrip("\ufeff"), parse_constant=_number, parse_float=_number), None
    except Exception as exc:
        return None, f"Invalid JSON in {path.name}: {exc}"

def _write_json_out(payload: dict[str, Any], out_path: str) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if out_path:
        p = Path(out_path); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text + "\n", encoding="utf-8")
    print(text)

def _resolve_target(raw: str, default_name: str) -> tuple[Path, Path]:
    p = Path(raw).resolve()
    return (p.parent, p) if p.is_file() else (p, p / default_name)

def _find_schema_leaks(obj: Any, prefix: str = "") -> list[str]:
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for loc in [f"{prefix}.{k}" if prefix else str(k)] for x in (([loc] if str(k) in SCHEMA_META_KEYS else []) + _find_schema_leaks(v, loc))]
    return [x for i, it in enumerate(obj) for x in _find_schema_leaks(it, f"{prefix}[{i}]")] if isinstance(obj, list) else []

def _collect_inspect_risks(data_files: list[dict[str, Any]]) -> list[str]:
    risks: list[str] = []
    for item in data_files:
        name = Path(str(item.get("path") or item.get("name") or "unknown")).name
        if item.get("corrupted") or item.get("error"):
            risks.append(f"CORRUPTED_DATA:{name}:{item.get('error', 'corrupted')}")
            continue
        for st in (item.get("tables") if item.get("kind") == "sqlite" else [item]):
            tl = f"{name}.{st['table_name']}" if st.get("table_name") else name
            for k, tag in (("non_id_duplicate_rows", "NON_ID_DUPS"), ("ragged_row_count", "RAGGED_ROWS")):
                if (v := st.get(k)) and v > 0:
                    risks.append(f"{tag}:{tl}:{v}")
            if st.get("zero_variance_columns"):
                risks.append(f"ZERO_VAR:{tl}:{','.join(st['zero_variance_columns'])}")
            if st.get("small_sample_warning"):
                risks.append(f"SMALL_SAMPLE_N<3:{tl}")
            risks.extend(f"TYPE_AFFINITY:{tl}.{m['column']}:{m['issue']}" for m in st.get("type_affinity_mismatches", []))
            risks.extend(f"UNIT_MIXED:{tl}.{c['name']}:{c['unit_mixed_count']}" for c in st.get("columns", []) if c.get("unit_mixed_count", 0) > 0)
    return risks

def cmd_inspect(args: argparse.Namespace) -> int:
    """Inspect case.json (fault-tolerant), task.md, environment, contract, and data files."""
    input_dir, case_path = _resolve_target(args.input, "case.json")
    work_dir, warnings = Path(args.work).resolve(), []
    case_obj, case_err = _load_json_safe(case_path)
    if case_err is None and not isinstance(case_obj, dict):
        case_err, case_obj = f"case.json root must be object, got {type(case_obj).__name__}", None
    if case_err:
        warnings.append(case_err)
    task_file = next((p for p in (input_dir / "task.md", input_dir.parent / "task.md", work_dir / "task.md") if p.is_file()), None)
    data_files = data_probe.probe_data_files(input_dir) if input_dir.is_dir() else []
    contract = data_probe.parse_output_contract(case_obj or {})
    stage1_ok = False
    if not (work_dir / "checkpoints.json").exists():
        in_paths = [Path(d["path"]) for d in data_files if d.get("path") and not d.get("corrupted") and Path(d["path"]).is_file() and Path(d["path"]).stat().st_size > 0]
        if in_paths:
            try:
                checkpoint(work_dir, 1, "inspect_ingest", artifacts=in_paths, note="auto-recorded input digests by inspect")
                stage1_ok = True
            except (OSError, ValueError):
                pass
    payload = {
        "case_id": str((case_obj or {}).get("case_id", "")), "input_dir": str(input_dir), "work_dir": str(work_dir),
        "case_path": str(case_path), "case_parse_error": case_err, "task_md_path": str(task_file) if task_file else None,
        "task_md_summary": _read_text(task_file, max_chars=800).strip() if task_file else "",
        "output_contract": contract, "contract_skeleton": data_probe.build_contract_skeleton(case_obj or {}, contract),
        "stage1_checkpoint_recorded": stage1_ok, "environment": data_probe.probe_environment(input_dir, work_dir),
        "data_files": data_files, "risk_alerts": _collect_inspect_risks(data_files), "warnings": warnings,
    }
    _write_json_out(payload, args.out)
    return 0

def cmd_checkpoint(args: argparse.Namespace) -> int:
    paths = [x.strip() for x in (args.artifacts or "").split(",") if x.strip()]
    try:
        result = checkpoint(args.work, args.stage, args.name, status=args.status,
                            artifacts=paths, n_in=args.n_in, n_out=args.n_out,
                            rollback_to=args.rollback_to, note=args.note)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0

def _collect_declared_artifacts(res_data: dict[str, Any], base_dirs: list[Path]) -> list[tuple[str, str, Path]]:
    items, seen = [], set()
    def _walk(node: Any, key_name: str) -> None:
        low = key_name.lower()
        if low in EXCLUDED_KEYS or any(low.startswith(p) for p in EXCLUDED_PREFIXES):
            return
        if isinstance(node, dict):
            for k, v in node.items():
                _walk(v, str(k))
        elif isinstance(node, list):
            for x in node:
                _walk(x, key_name)
        elif isinstance(node, str):
            s = node.strip()
            if not s or len(s) >= 260 or URL_RE.match(s) or (" " in s and ("--" in s or s.lower().startswith(("python ", "python3 ", "bash ", "sh ", "rscript ")))):
                return
            suf = Path(s).suffix.lower()
            if (not suf and UNIT_RATIO_RE.match(s)) or any(c in s for c in ("\u3002", "\uff0c", ";", "\n")):
                return
            if suf in ARTIFACT_EXTS or (any(h in low for h in PATH_KEY_HINTS) and " " not in s and any(c in s for c in ("/", "\\", "."))):
                ap = (base_dirs[0] / s).resolve()
                if (key_name, ap) not in seen:
                    seen.add((key_name, ap))
                    items.append((key_name, s, ap))
    _walk(res_data, "")
    return items

def _audit_checkpoints(res_data: dict[str, Any], status: str, work_dir: Path | None, output_dir: Path, errors: list[str], warnings: list[str]) -> None:
    records: list[dict[str, Any]] = []
    cands = ([work_dir / "checkpoints.json"] if work_dir else []) + [output_dir / "checkpoints.json", output_dir.parent / "work" / "checkpoints.json"]
    if ledger_file := next((p for p in cands if p.is_file()), None):
        obj, err = _load_json_safe(ledger_file)
        if err:
            errors.append(f"[Check 7] Corrupted checkpoints.json: {err}")
            return
        if isinstance(obj, dict) and isinstance(obj.get("records"), list):
            records = obj["records"]
        else:
            errors.append("[Check 7] Invalid ledger structure")
            return
    elif isinstance(res_data.get("pipeline_checkpoints"), list):
        records = [r for r in res_data["pipeline_checkpoints"] if isinstance(r, dict)]
    if not records:
        warnings.append("[Check 7] No checkpoints.json or pipeline_checkpoints found.")
        return
    try:
        live, pending = replay(records)
        records = list(live.values())
        findings = list(problems(live, work_dir or output_dir))
        if pending:
            findings.append(f"resume at stage {pending[0]}; invalid stages: {pending}")
        (errors if status == "success" else warnings).extend(f"[Check 7] {x}" for x in findings)
    except (ValueError, OSError) as exc:
        errors.append(f"[Check 7] {exc}")
        return
    stages = {r.get("stage") for r in records if isinstance(r.get("stage"), int)}
    if status == "success" and len(stages) < 3:
        warnings.append(f"[Check 7] Only {len(stages)} stage(s) covered in checkpoints: {sorted(stages)}")
    clean, analysis = live.get(2,{}).get("n_out"), live.get(3,{})
    count = analysis.get("n_in")
    if type(clean) is int and type(count) is int and clean != count and not analysis.get("note"):
        warnings.append(f"[Check 7] stage 3 used {count} rows after cleaning retained {clean}. Verify keys, pairing and exclusions.")
    for idx, rec in enumerate(records):
        n_in, n_out = rec.get("n_in"), rec.get("n_out")
        desc = f"{rec.get('name', '')} {rec.get('note', '')}".lower()
        if (isinstance(n_in, int) and n_in < 0) or (isinstance(n_out, int) and n_out < 0):
            errors.append(f"[Check 7] Negative sample count in checkpoint[{idx}]: n_in={n_in}, n_out={n_out}")
        elif isinstance(n_in, int) and isinstance(n_out, int):
            if n_out > n_in and not any(h in desc for h in INFLATE_HINTS):
                errors.append(f"[Check 7] Unexplained row inflation ({n_in}->{n_out}) at stage {rec.get('stage')} ({rec.get('name')})")
            elif n_out < n_in and not any(h in desc if h!="na" else re.search(r"\bna\b", desc) for h in DROP_HINTS):
                warnings.append(f"[Check 7] Unexplained row drop ({n_in}->{n_out}) at stage {rec.get('stage')} ({rec.get('name')})")

def _audit_py_script(path: Path, errors: list[str], warnings: list[str]) -> None:
    txt = _read_text(path)
    try:
        tree = ast.parse(txt, filename=path.name)
    except SyntaxError as exc:
        errors.append(f"[Check 8] Python syntax error in {path.name}: {exc.msg} (line {exc.lineno})")
        return
    non_print, has_struct = 0, False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.For, ast.While, ast.With)):
            has_struct = True
        elif isinstance(node, ast.Call):
            fn = node.func.id if isinstance(node.func, ast.Name) else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            if fn and fn != "print":
                non_print += 1
    if non_print == 0 and not has_struct:
        errors.append(f"[Check 8] Stub Python script (print-only or empty): {path.name}")
    if any(h in txt for h in STOCHASTIC_HINTS) and not any(s in txt for s in SEED_HINTS):
        warnings.append(f"[Check 8] Stochastic operation in {path.name} without explicit random seed.")

def _collect_stat_numbers(obj: Any, out: list[tuple[str, float]], key: str = "") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() not in STAT_KEY_SKIP:
                _collect_stat_numbers(v, out, str(k))
    elif isinstance(obj, list):
        for item in obj[:20]:
            _collect_stat_numbers(item, out, key)
    elif type(obj) in (int, float) and abs(obj) <= sys.float_info.max:
        fv = float(obj)
        if not (fv == int(fv) and abs(fv) <= 5):
            out.append((key, fv))

def _audit_report_consistency(report_files: list[Path], stats_objs: list[dict[str, Any]], warnings: list[str]) -> None:
    if not report_files or not stats_objs:
        return
    report_txt = "\n".join(_read_text(p) for p in report_files if p.is_file())
    rnums: list[float] = []
    for tok in NUM_RE.findall(report_txt):
        try:
            v = float(tok[:-1] if tok.endswith("%") else tok)
            rnums.extend((v, v / 100.0) if tok.endswith("%") else (v,))
        except ValueError:
            continue
    if not rnums:
        warnings.append("[Check 10] Report text contains no numeric values for stats JSON cross-check.")
        return
    raw_stats: list[tuple[str, float]] = []
    for so in stats_objs:
        _collect_stat_numbers(so, raw_stats)
    dedup, seen_v = [], set()
    for k, v in raw_stats:
        if round(v, 4) not in seen_v:
            seen_v.add(round(v, 4)); dedup.append((k, v))
            if len(dedup) >= 20:
                break
    if len(dedup) < 2:
        return
    has_small_p = bool(re.search(r"<\s*0?\.0+1|1e-\d+", report_txt, re.IGNORECASE))
    unmatched = [f"{k}={sv:.4g}" for k, sv in dedup if not (any(abs(sv - rn) <= max(1e-3, 0.02 * abs(sv)) for rn in rnums) or (abs(sv) < 1e-3 and has_small_p and "p" in k.lower()))]
    matched = len(dedup) - len(unmatched)
    if matched == 0 or (len(dedup) >= 4 and matched / len(dedup) < 0.25):
        warnings.append(f"[Check 10] Low numeric overlap between report and stats JSON ({matched}/{len(dedup)}); unmatched: {', '.join(unmatched[:5])}")

def cmd_audit(args: argparse.Namespace) -> int:
    """Strictly read-only 10-point graded audit of result.json and produced artifacts."""
    errors, warnings, passes = [], [], []
    input_dir, case_path = _resolve_target(args.input, "case.json")
    output_dir, result_path = _resolve_target(args.output, "result.json")
    work_dir = Path(args.work).resolve() if args.work else None
    base_dirs = [output_dir]
    if args.report:
        dest = Path(args.report).resolve()
        protected = [case_path, result_path] + ([work_dir / "checkpoints.json"] if work_dir else [])
        if dest.is_relative_to(input_dir) or dest.is_relative_to(output_dir) or any(dest == p.resolve() or (
                dest.exists() and p.exists() and dest.samefile(p)) for p in protected):
            _write_json_out({"ok": False, "exit_code": 1, "errors": ["Choose a separate audit report outside inputs, results and checkpoints."]}, "")
            return 1
    res_data, res_err = _load_json_safe(result_path)
    if res_err or not isinstance(res_data, dict):
        errors.append(f"[Check 1] {res_err or 'result.json must be a JSON object'}")
        _write_json_out({"ok": False, "exit_code": 1, "errors": errors, "warnings": warnings, "passes": passes}, args.report)
        return 1
    passes.append("[Check 1] result.json valid JSON object.")
    case_obj, case_err = _load_json_safe(case_path)
    if case_err or not isinstance(case_obj, dict):
        warnings.append(f"[Check 2] Input case.json unavailable/invalid: {case_err or 'non-object'}")
        case_obj = {}
    exp_cid, got_cid = str(case_obj.get("case_id", "")), str(res_data.get("case_id", ""))
    if exp_cid and got_cid != exp_cid:
        errors.append(f"[Check 2] case_id mismatch: expected '{exp_cid}', got '{got_cid}'")
    else:
        passes.append("[Check 2] case_id verified.")
    contract = data_probe.parse_output_contract(case_obj)
    if leaks := _find_schema_leaks(res_data):
        errors.append(f"[Check 3] JSON Schema meta-keywords leaked: {leaks}")
    if contract.get("mode") == "json_schema":
        errors.extend(f"[Check 3] {issue}" for issue in validate(res_data, case_obj.get("output_contract")))
    for rk in contract.get("required_keys", []):
        val = res_data.get(rk)
        if rk not in res_data or (contract.get("mode") != "json_schema" and not (rk.lower() in ("change_records", "change_log") and isinstance(val, list)) and not _non_empty(val)):
            errors.append(f"[Check 3] Missing or empty required contract key '{rk}'")
    passes.append(f"[Check 3] output_contract ({contract.get('mode')}) checked.")
    status = str(res_data.get("status") or "").strip()
    raw_contract = case_obj.get("output_contract")
    if isinstance(raw_contract, dict) and isinstance(raw_contract.get("properties"), dict):
        spec = raw_contract["properties"].get("status")
        if isinstance(spec, dict) and status in (spec.get("enum") or []) and status in {"ok", "complete", "completed"}:
            status = "success"  # internal classification only, never change the supplied result
    if status not in VALID_STATUSES:
        errors.append(f"[Check 4] Invalid status '{status}'; allowed={sorted(VALID_STATUSES)}")
    elif status != "success" and not (_non_empty(res_data.get("uncertainty")) or _non_empty(res_data.get("limits"))):
        errors.append(f"[Check 4] Non-success status '{status}' requires non-empty 'uncertainty' or 'limits'")
    else:
        passes.append(f"[Check 4] status='{status}' validated.")
    declared = _collect_declared_artifacts(res_data, base_dirs)
    inputs = case_obj.get("input_files") or []
    for k, raw_s, ap in declared:
        if k.lower().endswith(("revision", "version")) and isinstance(inputs, list) and raw_s in inputs:
            continue
        if not ap.is_relative_to(output_dir) or not ap.is_file() or ap.stat().st_size == 0:
            errors.append(f"[Check 5] Missing or empty declared file ({k}='{raw_s}'): {ap}")
    passes.append(f"[Check 5] Checked {len(declared)} declared file artifact(s).")
    if "change_records" in res_data and not isinstance(res_data["change_records"], list):
        errors.append("[Check 6] 'change_records' must be a list ([] valid when no changes).")
    elif "change_records" not in res_data and "change_log" not in res_data:
        warnings.append("[Check 6] Missing 'change_records' field.")
    if "sources" in res_data and not isinstance(res_data["sources"], (list, dict, str)):
        errors.append("[Check 6] 'sources' has invalid type.")
    elif status == "success" and not _non_empty(res_data.get("sources")):
        warnings.append("[Check 6] Missing or empty 'sources' under status='success'.")
    _audit_checkpoints(res_data, status, work_dir, output_dir, errors, warnings)
    skip_json = {"case.json", "checkpoints.json", "audit_report.json", result_path.name}
    py_files = [ap for _, _, ap in declared if ap.suffix.lower() == ".py" and ap.is_file() and ap.name not in OWN_SCRIPTS]
    media_files = [ap for _, _, ap in declared if ap.suffix.lower() in MEDIA_EXTS and ap.is_file()]
    report_files = [ap for _, _, ap in declared if ap.suffix.lower() in (".md", ".txt") and ap.is_file()]
    json_files = [ap for _, _, ap in declared if ap.suffix.lower() == ".json" and ap.is_file() and ap.name not in skip_json]
    if output_dir.is_dir():
        seen_py, seen_md, seen_rp, seen_js = {x.resolve() for x in py_files}, {x.resolve() for x in media_files}, {x.resolve() for x in report_files}, {x.resolve() for x in json_files}
        for f in output_dir.rglob("*"):
            if not f.is_file():
                continue
            rf, suf = f.resolve(), f.suffix.lower()
            if suf == ".py" and f.name not in OWN_SCRIPTS and rf not in seen_py:
                py_files.append(rf); seen_py.add(rf)
            elif suf in MEDIA_EXTS and rf not in seen_md:
                media_files.append(rf); seen_md.add(rf)
            elif suf in (".md", ".txt") and rf not in seen_rp:
                report_files.append(rf); seen_rp.add(rf)
            elif suf == ".json" and f.name not in skip_json and rf not in seen_js:
                json_files.append(rf); seen_js.add(rf)
    for pf in py_files:
        _audit_py_script(pf, errors, warnings)
    media_results: dict[str, Any] = {}
    for mf in media_files:
        mres = media_probe.inspect_media_file(mf)
        media_results[mf.name] = mres
        if not mres.get("ok", False):
            errors.extend(f"[Check 9] Media {mf.name}: {e}" for e in (mres.get("errors") or ["invalid media"]))
        warnings.extend(f"[Check 9] Media {mf.name}: {w}" for w in (mres.get("warnings") or []))
    passes.extend([f"[Check 8] Audited {len(py_files)} Python script(s).", f"[Check 9] Audited {len(media_files)} media file(s)."])
    stats_objs = [so for jf in json_files for so, se in [_load_json_safe(jf)] if se is None and isinstance(so, dict)]
    _audit_report_consistency(report_files, stats_objs or [res_data], warnings)
    for path in report_files:
        issues, notes = check_report(_read_text(path), res_data)
        strict = status == "success" and len(report_files) == 1
        (errors if strict else warnings).extend(f"[Check 10] {path.name}: {x}" for x in issues[:5])
        warnings.extend(f"[Check 10] {path.name}: {x}" for x in notes[:3])
    code = 1 if errors else 0
    _write_json_out({"ok": code == 0, "exit_code": code, "errors": errors, "warnings": warnings, "passes": passes, "media_checks": media_results}, args.report)
    return code

def main() -> int:
    parser = argparse.ArgumentParser(description="Multistep scientific data analysis CLI (inspect / checkpoint / audit)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("--input", required=True); p_ins.add_argument("--work", required=True); p_ins.add_argument("--out", default="")
    p_chk = sub.add_parser("checkpoint")
    p_chk.add_argument("--work", required=True); p_chk.add_argument("--stage", required=True, type=int, choices=[1, 2, 3, 4, 5])
    p_chk.add_argument("--name", required=True); p_chk.add_argument("--status", required=True, choices=["completed", "degraded", "rolled_back"])
    p_chk.add_argument("--artifacts", default=""); p_chk.add_argument("--n-in", type=int, default=None, dest="n_in")
    p_chk.add_argument("--n-out", type=int, default=None, dest="n_out"); p_chk.add_argument("--note", default="")
    p_chk.add_argument("--rollback-to", type=int, choices=[1, 2, 3, 4, 5], default=None, dest="rollback_to")
    p_aud = sub.add_parser("audit")
    p_aud.add_argument("--input", required=True); p_aud.add_argument("--output", required=True)
    p_aud.add_argument("--work", default=""); p_aud.add_argument("--report", default="")
    ns = parser.parse_args()
    return cmd_inspect(ns) if ns.cmd == "inspect" else (cmd_checkpoint(ns) if ns.cmd == "checkpoint" else cmd_audit(ns))

if __name__ == "__main__":
    sys.exit(main())
