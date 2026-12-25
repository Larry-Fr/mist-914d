#!/usr/bin/env python3
"""Zero-dependency end-to-end self-test for the scientific-multistep-analysis Skill."""
from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pipeline_kit import check_membership, checkpoint  # noqa: E402
from stat_methods import compare_two_groups  # noqa: E402

STANDALONE_SCRIPT = """#!/usr/bin/env python3
import csv, json, statistics, sys
from pathlib import Path

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
with (src / "readings.csv").open(encoding="utf-8", newline="") as f:
    raw = list(csv.DictReader(f))

clean, changes = [], []
for idx, r in enumerate(raw, start=2):
    if r["mg"].strip().upper() in {"", "NA", "ND"}:
        changes.append({"line": idx, "id": r["id"], "old": r["mg"], "new": None, "reason": "missing_sentinel"})
        continue
    clean.append({"id": r["id"], "group": r["group"], "mg": float(r["mg"])})

groups = {}
for g in sorted({r["group"] for r in clean}):
    vals = [r["mg"] for r in clean if r["group"] == g]
    groups[g] = {
        "group": g,
        "n": len(vals),
        "mean": statistics.mean(vals),
        "sd": statistics.stdev(vals) if len(vals) > 1 else 0.0,
        "unit": "mg",
    }

diff = groups["Treatment"]["mean"] - groups["Control"]["mean"]
stats = {
    "groups": groups,
    "contrast": "Treatment - Control",
    "mean_diff": diff,
    "unit": "mg",
    "excluded_ids": [c["id"] for c in changes],
}
(out / "clean.csv").write_text(
    "id,group,mg\\n" + "\\n".join(f"{r['id']},{r['group']},{r['mg']}" for r in clean) + "\\n",
    encoding="utf-8",
)
(out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")

c_y = 140 - groups["Control"]["mean"] * 10
t_y = 140 - groups["Treatment"]["mean"] * 10
svg = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180">'
    '<rect width="320" height="180" fill="#ffffff"/>'
    f'<rect x="60" y="{c_y:.1f}" width="60" height="{140 - c_y:.1f}" fill="#1f77b4"/>'
    f'<rect x="180" y="{t_y:.1f}" width="60" height="{140 - t_y:.1f}" fill="#d62728"/>'
    f'<text x="90" y="162" text-anchor="middle" font-size="12">Control ({groups["Control"]["mean"]:.2f} mg)</text>'
    f'<text x="210" y="162" text-anchor="middle" font-size="12">Treatment ({groups["Treatment"]["mean"]:.2f} mg)</text>'
    "</svg>\\n"
)
(out / "summary.svg").write_text(svg, encoding="utf-8")

rows_md = "\\n".join(
    f"| {g} | {d['n']} | {d['mean']:.2f} | {d['sd']:.2f} |"
    for g, d in groups.items()
)
report = (
    "# Self-test Report\\n\\n"
    f"Contrast ({stats['contrast']}): {stats['mean_diff']:+.2f} {stats['unit']} "
    f"(excluded: {', '.join(stats['excluded_ids'])}).\\n\\n"
    "| group | n | mean (mg) | sample sd (mg) |\\n"
    "|---|---:|---:|---:|\\n"
    f"{rows_md}\\n"
)
(out / "report.md").write_text(report, encoding="utf-8")

result = {
    "case_id": "selftest-demo",
    "status": "success",
    "sources": ["readings.csv"],
    "change_records": changes,
    "uncertainty": ["Synthetic 7-row self-test fixture; descriptive + Welch check only."],
    "groups": groups,
    "mean_diff_mg": diff,
    "clean_table_path": "clean.csv",
    "stats_path": "stats.json",
    "figure_path": "summary.svg",
    "report_path": "report.md",
    "script_path": "run_analysis.py",
}
(out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
"""


def run_selftest() -> dict:
    kit = [sys.executable, "-B", str(SCRIPT_DIR / "pipeline_kit.py")]
    with tempfile.TemporaryDirectory(prefix="skill_selftest_") as tmp:
        root = Path(tmp)
        src, work, out, rerun_out = (root / d for d in ("input", "work", "output", "rerun_output"))
        for d in (src, work, out, rerun_out):
            d.mkdir(parents=True, exist_ok=True)

        (src / "case.json").write_text(
            json.dumps({
                "case_id": "selftest-demo",
                "output_contract": {"required": ["case_id", "status", "mean_diff_mg", "report_path", "figure_path"]},
            }),
            encoding="utf-8",
        )
        (src / "task.md").write_text("Compare Treatment vs Control mg; exclude NA; output report & SVG.\n", encoding="utf-8")
        raw_csv = src / "readings.csv"
        raw_csv.write_text(
            "id,group,mg\n01,Control,2.0\n02,Control,4.0\n03,Control,3.0\n"
            "04,Treatment,6.0\n05,Treatment,NA\n06,Treatment,8.0\n07,Treatment,7.0\n",
            encoding="utf-8",
        )

        # 1. Inspect
        insp = subprocess.run(kit + ["inspect", "--input", str(src), "--work", str(work), "--out", str(work / "inspect.json")],
                              capture_output=True, text=True, check=True)
        insp_data = json.loads(insp.stdout)
        assert insp_data["case_id"] == "selftest-demo"

        # 2. Run standalone single-source script
        script_path = out / "run_analysis.py"
        script_path.write_text(STANDALONE_SCRIPT, encoding="utf-8")
        subprocess.run([sys.executable, "-B", str(script_path), str(src), str(out)], check=True)

        # 3. Membership trap + rollback + recovery
        with raw_csv.open(encoding="utf-8", newline="") as f:
            raw_rows = list(csv.DictReader(f))
        eligible = [(r["group"], r["id"]) for r in raw_rows if r["mg"] != "NA"]
        checkpoint(work, 1, "ingest", artifacts=[raw_csv], n_out=len(raw_rows))
        checkpoint(work, 2, "clean", artifacts=[out / "clean.csv"], n_in=len(raw_rows), n_out=len(eligible), note="filter: NA")

        bad_used = [eligible[0]] + eligible[:-1]
        caught_msg = ""
        try:
            check_membership(eligible, bad_used, label="mg")
            raise AssertionError("Expected check_membership to catch equal-count ID substitution")
        except ValueError as exc:
            caught_msg = str(exc)
            rb = checkpoint(work, 3, "analysis", status="rolled_back", rollback_to=3, note=caught_msg)
            assert rb["resume_stage"] == 3

        with (out / "clean.csv").open(encoding="utf-8", newline="") as f:
            clean_rows = list(csv.DictReader(f))
        check_membership(eligible, [(r["group"], r["id"]) for r in clean_rows], label="mg")
        g_ctrl = [float(r["mg"]) for r in clean_rows if r["group"] == "Control"]
        g_trt = [float(r["mg"]) for r in clean_rows if r["group"] == "Treatment"]
        stat_check = compare_two_groups(g_trt, g_ctrl, paired=False)
        assert math.isfinite(stat_check["p_value"])

        checkpoint(work, 3, "analysis", artifacts=[out / "stats.json"], n_in=len(clean_rows), n_out=len(clean_rows))
        checkpoint(work, 4, "plot", artifacts=[out / "summary.svg"])
        checkpoint(work, 5, "report", artifacts=[out / "report.md", out / "result.json"])

        # 4. Read-only audit
        aud = subprocess.run(
            kit + ["audit", "--input", str(src), "--output", str(out), "--work", str(work), "--report", str(work / "audit.json")],
            capture_output=True, text=True, check=True,
        )
        aud_data = json.loads(aud.stdout)
        assert aud_data["ok"] and not aud_data["errors"], aud_data

        # 5. Clean standalone replay without Skill
        subprocess.run([sys.executable, "-B", str(script_path), str(src), str(rerun_out)], check=True)
        r1 = json.loads((out / "result.json").read_text(encoding="utf-8"))
        r2 = json.loads((rerun_out / "result.json").read_text(encoding="utf-8"))
        assert math.isclose(r1["mean_diff_mg"], r2["mean_diff_mg"], rel_tol=1e-12, abs_tol=1e-12)

        return {
            "status": "SELFTEST_OK",
            "case_id": r1["case_id"],
            "membership_error_caught": caught_msg,
            "resume_stage": 3,
            "mean_diff_mg": r1["mean_diff_mg"],
            "welch_p_value": round(stat_check["p_value"], 6),
            "audit_errors": len(aud_data["errors"]),
            "replay_exact_match": True,
        }


if __name__ == "__main__":
    summary = run_selftest()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("SELFTEST_OK")
