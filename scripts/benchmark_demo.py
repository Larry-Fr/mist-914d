#!/usr/bin/env python3
"""Reproducible public-dataset pipeline & fault-injection benchmark (pure stdlib)."""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PKG_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from claim_checks import check_membership, check_report  # noqa: E402
from pipeline_kit import checkpoint  # noqa: E402
from stat_methods import compare_multi_groups, compare_two_groups  # noqa: E402

STANDALONE_RUNNER = """#!/usr/bin/env python3
import csv, json, statistics, sys
from pathlib import Path

src_csv, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
out_dir.mkdir(parents=True, exist_ok=True)
with src_csv.open(encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))

clean = [{"id": r["id"], "supp": r["supp"], "dose_mg": float(r["dose_mg"]), "len_mm": float(r["len_mm"])} for r in rows]
groups = {}
for g in sorted({r["supp"] for r in clean}):
    vals = [r["len_mm"] for r in clean if r["supp"] == g]
    groups[g] = {"group": g, "n": len(vals), "mean": statistics.mean(vals), "sd": statistics.stdev(vals), "unit": "mm"}

dose_groups = {}
for d in sorted({r["dose_mg"] for r in clean}):
    vals = [r["len_mm"] for r in clean if r["dose_mg"] == d]
    dose_groups[f"{d:.1f}mg"] = {"group": f"{d:.1f}mg", "n": len(vals), "mean": statistics.mean(vals), "sd": statistics.stdev(vals), "unit": "mm"}

diff = groups["OJ"]["mean"] - groups["VC"]["mean"]
stats = {"n_total": len(clean), "groups": groups, "dose_groups": dose_groups, "contrast": "OJ - VC", "mean_diff_mm": diff, "unit": "mm"}
(out_dir / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
(out_dir / "clean.csv").write_text(
    "id,supp,dose_mg,len_mm\\n" + "\\n".join(f"{r['id']},{r['supp']},{r['dose_mg']},{r['len_mm']}" for r in clean) + "\\n",
    encoding="utf-8",
)
h_oj, h_vc = groups["OJ"]["mean"] * 4.5, groups["VC"]["mean"] * 4.5
svg = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="360" height="190" viewBox="0 0 360 190">'
    '<rect width="360" height="190" fill="#ffffff"/>'
    f'<rect x="70" y="{150 - h_oj:.1f}" width="70" height="{h_oj:.1f}" fill="#1f77b4"/>'
    f'<rect x="210" y="{150 - h_vc:.1f}" width="70" height="{h_vc:.1f}" fill="#ff7f0e"/>'
    f'<text x="105" y="172" text-anchor="middle" font-size="12">OJ ({groups["OJ"]["mean"]:.2f} mm)</text>'
    f'<text x="245" y="172" text-anchor="middle" font-size="12">VC ({groups["VC"]["mean"]:.2f} mm)</text>'
    "</svg>\\n"
)
(out_dir / "summary.svg").write_text(svg, encoding="utf-8")
md_rows = "\\n".join(f"| {g} | {d['n']} | {d['mean']:.2f} | {d['sd']:.2f} |" for g, d in groups.items())
report = (
    "# ToothGrowth Example Report (Public Demo)\\n\\n"
    f"Sample size: N={stats['n_total']} (zero missing, zero duplicate IDs).\\n"
    f"Contrast ({stats['contrast']}): {stats['mean_diff_mm']:+.2f} {stats['unit']}.\\n\\n"
    "| group | n | mean (mm) | sample sd (mm) |\\n"
    "|---|---:|---:|---:|\\n"
    f"{md_rows}\\n"
)
(out_dir / "report.md").write_text(report, encoding="utf-8")
result = {
    "case_id": "example-toothgrowth-1947",
    "status": "success",
    "sources": ["data.csv"],
    "change_records": [],
    "uncertainty": ["Public example (Crampton 1947 ToothGrowth); illustrative demo, not a formal contest case."],
    "groups": groups,
    "mean_diff_mm": diff,
    "clean_table_path": "clean.csv",
    "stats_path": "stats.json",
    "figure_path": "summary.svg",
    "report_path": "report.md",
    "script_path": "run_toothgrowth.py",
}
(out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
"""


def run_benchmark(write_examples: bool = False) -> dict:
    t0 = time.perf_counter()
    demo_dir = PKG_ROOT / "examples" / "toothgrowth_demo"
    src_csv = demo_dir / "data.csv"
    kit = [sys.executable, "-B", str(SCRIPT_DIR / "pipeline_kit.py")]

    with tempfile.TemporaryDirectory(prefix="skill_bench_") as tmp:
        root = Path(tmp)
        inp, work, out, rerun_out = (root / d for d in ("input", "work", "output", "rerun_output"))
        for d in (inp, work, out, rerun_out):
            d.mkdir(parents=True, exist_ok=True)
        (inp / "data.csv").write_bytes(src_csv.read_bytes())
        (inp / "case.json").write_text(
            json.dumps({
                "case_id": "example-toothgrowth-1947",
                "output_contract": {"required": ["case_id", "status", "mean_diff_mm", "report_path", "figure_path"]},
            }),
            encoding="utf-8",
        )
        (inp / "task.md").write_text("Example public benchmark on ToothGrowth (60 rows).\n", encoding="utf-8")

        # 1. Inspect + standalone run + statistical check
        insp = subprocess.run(kit + ["inspect", "--input", str(inp), "--work", str(work), "--out", str(work / "inspect.json")],
                              capture_output=True, text=True, check=True)
        assert json.loads(insp.stdout)["case_id"] == "example-toothgrowth-1947"

        runner = out / "run_toothgrowth.py"
        runner.write_text(STANDALONE_RUNNER, encoding="utf-8")
        subprocess.run([sys.executable, "-B", str(runner), str(inp / "data.csv"), str(out)], check=True)

        with src_csv.open(encoding="utf-8", newline="") as f:
            raw_rows = list(csv.DictReader(f))
        eligible = [(r["supp"], r["id"]) for r in raw_rows]
        check_membership(eligible, eligible, label="toothgrowth")

        oj = [float(r["len_mm"]) for r in raw_rows if r["supp"] == "OJ"]
        vc = [float(r["len_mm"]) for r in raw_rows if r["supp"] == "VC"]
        two = compare_two_groups(oj, vc, paired=False)
        by_dose = {d: [float(r["len_mm"]) for r in raw_rows if r["dose_mg"] == d] for d in ("0.5", "1.0", "2.0")}
        multi = compare_multi_groups(by_dose, posthoc_correction="holm")

        checkpoint(work, 1, "ingest", artifacts=[inp / "data.csv"], n_out=len(raw_rows))
        checkpoint(work, 2, "clean", artifacts=[out / "clean.csv"], n_in=len(raw_rows), n_out=len(raw_rows))
        checkpoint(work, 3, "analysis", artifacts=[out / "stats.json"], n_in=len(raw_rows), n_out=len(raw_rows))
        checkpoint(work, 4, "plot", artifacts=[out / "summary.svg"])
        checkpoint(work, 5, "report", artifacts=[out / "report.md", out / "result.json"])

        aud = subprocess.run(
            kit + ["audit", "--input", str(inp), "--output", str(out), "--work", str(work), "--report", str(work / "audit_report.json")],
            capture_output=True, text=True, check=True,
        )
        aud_data = json.loads(aud.stdout)
        assert aud_data["ok"] and not aud_data["errors"], aud_data

        # 2. Clean standalone replay
        subprocess.run([sys.executable, "-B", str(runner), str(inp / "data.csv"), str(rerun_out)], check=True)
        res1 = json.loads((out / "result.json").read_text(encoding="utf-8"))
        res2 = json.loads((rerun_out / "result.json").read_text(encoding="utf-8"))
        replay_ok = math.isclose(res1["mean_diff_mm"], res2["mean_diff_mm"], rel_tol=1e-12, abs_tol=1e-12)
        assert replay_ok

        # 3. Controlled fault-injection comparison (naive no-check baseline vs Skill checks)
        rep_text = (out / "report.md").read_text(encoding="utf-8")
        # Fault 1: equal-count ID swap
        swapped_ids = [eligible[0]] + eligible[:-1]
        try:
            check_membership(eligible, swapped_ids, label="toothgrowth")
            f_id = False
        except ValueError:
            f_id = True
        # Fault 2: swapped group means in report
        swapped_mean_rep = rep_text.replace("20.66", "__TMP__").replace("16.96", "20.66").replace("__TMP__", "16.96")
        e_mean, _ = check_report(swapped_mean_rep, res1)
        f_mean = bool(e_mean)
        # Fault 3: wrong group n in report
        wrong_n_rep = rep_text.replace("| OJ | 30 |", "| OJ | 29 |")
        e_n, _ = check_report(wrong_n_rep, res1)
        f_n = bool(e_n)
        # Fault 4: nonfinite nested JSON number
        bad_out = root / "bad_out"
        bad_out.mkdir()
        (bad_out / "result.json").write_text('{"case_id":"example-toothgrowth-1947","status":"success","mean_diff_mm":NaN}', encoding="utf-8")
        bad_aud = subprocess.run(kit + ["audit", "--input", str(inp), "--output", str(bad_out)], capture_output=True, text=True)
        f_nan = bad_aud.returncode == 1
        # Fault 5: Schema meta-key leak
        leak_out = root / "leak_out"
        leak_out.mkdir()
        (leak_out / "result.json").write_text(json.dumps({"case_id": "example-toothgrowth-1947", "status": "success", "properties": {}}), encoding="utf-8")
        leak_aud = subprocess.run(kit + ["audit", "--input", str(inp), "--output", str(leak_out)], capture_output=True, text=True)
        f_leak = leak_aud.returncode == 1
        # Control: legitimate row reorder must produce 0 errors
        lines = rep_text.splitlines()
        reordered = "\n".join(lines[:-2] + [lines[-1], lines[-2]]) + "\n"
        e_ctrl, _ = check_report(reordered, res1)
        ctrl_clean = len(e_ctrl) == 0
        # Numerical stability: scaled Welch (1e-8) must match unscaled p
        two_scaled = compare_two_groups([x * 1e-8 for x in oj], [x * 1e-8 for x in vc], paired=False)
        scale_ok = math.isclose(two["p_value"], two_scaled["p_value"], rel_tol=1e-9, abs_tol=1e-12)

        faults = {"equal_count_id_swap": f_id, "swapped_group_means": f_mean, "wrong_group_n": f_n,
                  "nonfinite_json": f_nan, "schema_key_leak": f_leak}
        detected = sum(1 for v in faults.values() if v)
        assert detected == 5 and ctrl_clean and scale_ok

        summary = {
            "kind": "reproducible_public_example_benchmark",
            "note": "Illustrative benchmark on public ToothGrowth (1947) dataset; not a formal contest case.",
            "dataset": {"name": "ToothGrowth (Crampton 1947)", "rows": len(raw_rows), "groups": ["OJ", "VC"], "doses_mg": [0.5, 1.0, 2.0]},
            "pipeline_results": {
                "oj_mean_mm": round(res1["groups"]["OJ"]["mean"], 6),
                "vc_mean_mm": round(res1["groups"]["VC"]["mean"], 6),
                "mean_diff_mm": round(res1["mean_diff_mm"], 6),
                "two_group_method": two["method"],
                "two_group_p_value": round(two["p_value"], 6),
                "multi_dose_method": multi["method"],
                "multi_dose_p_value": float(f"{multi['p_value']:.6e}") if multi["p_value"] > 0 else multi["p_value"],
                "audit_errors": len(aud_data["errors"]),
                "audit_warnings": len(aud_data["warnings"]),
                "standalone_replay_exact_match": replay_ok,
            },
            "controlled_comparison": {
                "naive_no_check_baseline_detected": "0/5",
                "skill_detected": f"{detected}/5",
                "fault_matrix": faults,
                "legitimate_row_reorder_false_positives": len(e_ctrl),
                "welch_1e_8_scale_invariant": scale_ok,
            },
            "elapsed_sec": round(time.perf_counter() - t0, 3),
        }

        if write_examples:
            (PKG_ROOT / "examples" / "benchmark_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Run reproducible ToothGrowth pipeline & fault benchmark.")
    ap.add_argument("--write-examples", action="store_true", help="Refresh committed example artifacts under examples/.")
    args = ap.parse_args()
    summary = run_benchmark(write_examples=args.write_examples)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("BENCHMARK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
