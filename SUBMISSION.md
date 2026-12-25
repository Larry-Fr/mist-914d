# 科研多步骤数据分析 Skill

## 一、好任务

科研人员交给 Agent 的常是一批原始 CSV/TSV/JSON/SQLite 表加自然语言需求，真实流程涵盖**导入对齐 → 清洗去重 → 统计推断 → 可视化 → 报告数字回填**五段编排。常见隐蔽失误包括：
- **等量换 ID**：分析步骤读入的行数正确，却把样本 B 误换成样本 A 的重复行；
- **组别/数值错位**：报告交换了两组均值或填错有效样本量 `n`，所有数字在原结果里都能找到，但结论相反；
- **多源不同步**：输入或筛选规则更新后，统计 JSON 已刷新，正文句子或图例标签仍残留旧值与旧排除对象。

本 Skill 作为基础 Agent 的**零私有 DSL 轻量外骨骼**，不替代模型编写原生分析代码，而是通过纯标准库探针、单源渲染约束、成员核对、阶段检查点回退与只读审计，确保交付结果算得对、能复跑、可核验。

## 二、好作品

- **运行环境**：Python 3.11+ 纯标准库零强依赖（存在 SciPy/matplotlib 时自动协同加速），入口为根目录 `SKILL.md`。
- **核心四步流**：
  1. `pipeline_kit.py inspect`：纯标准库探查编码、引号换行、哨兵值、多表 SQLite 亲和性、非主键重复行与四态 `output_contract`；
  2. **单源原生分析脚本**：将可脱离 Skill 复跑的脚本写入输出目录，全部正文、表格、图表图例与 `result.json` 由同一未舍入 `stats` 字典动态生成；
  3. **按需成员核对与阶段回退**：`check_membership` 保留重复次数校验观测键；`checkpoint`（`stage_ledger.py`）记录产物 SHA-256，并在失败回退时使目标及下游失效、返回 `resume_stage`；
  4. `pipeline_kit.py audit`：严格只读 10 项分级校验（契约防 Schema 泄漏、路径存在性、分组表对齐、脚本 AST 与媒体探针），最多定向修复两轮，无法完成时诚实标 `partial`/`needs_review`/`failed`。

### 开箱自测与可复算基准命令

在 Skill 根目录两条命令即可分别跑通一键自测，以及基于独立公开数据集 `ToothGrowth`（60 行，非官方案例）的完整五段流水线与故障注入对照复算（完整目录与用法见根目录 `README.md`）：

```bash
python3 -B scripts/selftest.py
python3 -B scripts/benchmark_demo.py
```

### 最小调用示例（示例数据，不冒充官方案例）

在 Skill 根目录执行以下示例：故意向分析步骤传入重复样本 `01`，验证成员核对拦截、阶段回退与恢复重算：

```python
import csv, json, subprocess, sys, tempfile
from pathlib import Path
from statistics import mean

scripts = Path("scripts").resolve()
sys.path.insert(0, str(scripts))
from pipeline_kit import checkpoint, check_membership

with tempfile.TemporaryDirectory() as tmp:
    src, work, out = [Path(tmp) / f for f in ("input", "work", "output")]
    for folder in (src, work, out):
        folder.mkdir()
    (src / "case.json").write_text(json.dumps({"case_id": "demo"}))
    raw = src / "readings.csv"
    raw.write_text("id,mg\n01,2\n02,NA\n03,4\n")
    cmd = [sys.executable, "-B", str(scripts / "pipeline_kit.py")]
    common = ["--input", str(src), "--work", str(work)]
    subprocess.run(cmd + ["inspect", *common], check=True)
    with raw.open(newline="") as f:
        rows = list(csv.DictReader(f))
    checkpoint(work, 1, "read", artifacts=[raw], n_out=len(rows))
    eligible = [r["id"] for r in rows if r["mg"] != "NA"]
    clean = work / "clean.json"
    clean.write_text(json.dumps([r for r in rows if r["mg"] != "NA"]))
    checkpoint(work, 2, "filter", artifacts=[clean], n_in=len(rows),
               n_out=len(eligible), note="filter: exclude NA")
    used = [rows[0], rows[0]]  # deliberate equal-count substitution
    try:
        check_membership(eligible, [r["id"] for r in used], label="mg")
    except ValueError as exc:
        print(exc)
        redo = checkpoint(work, 3, "mean", status="rolled_back",
                          rollback_to=3, note=str(exc))
        assert redo["resume_stage"] == 3
        used = json.loads(clean.read_text())
    check_membership(eligible, [r["id"] for r in used], label="mg")
    stats = {"n": len(used), "mean_mg": mean(float(r["mg"]) for r in used)}
    table = out / "stats.json"
    table.write_text(json.dumps(stats))
    checkpoint(work, 3, "mean", artifacts=[table], n_in=len(used), n_out=len(used))
    report = out / "report.md"
    report.write_text("n={n}, mean={mean_mg} mg".format(**stats))
    checkpoint(work, 5, "report", artifacts=[report])
    result = dict(case_id="demo", status="success", sources=[raw.name],
                  change_records=[{"line": 3, "reason": "NA"}],
                  uncertainty=["Descriptive only"], stats_path=table.name,
                  report_path=report.name, **stats)
    (out / "result.json").write_text(json.dumps(result))
    subprocess.run(cmd + ["audit", *common, "--output", str(out)], check=True)
    print(report.read_text())
```

预期输出包含 `stage 3 mg: missing 1 ['03'], extra 1 ['01']`、审计 `"errors": []`，末行输出恢复后的真实均值 `n=2, mean=3.0 mg`。

## 三、好效果

以下均为本地可复算验证数据（不替代或冒充平台官方评测）：

| 本地验证维度 | 对比基线 | 本版本实测 | 说明 |
|---|---:|---:|---|
| 公开数据集可复算基准 (`scripts/benchmark_demo.py`) | 无核对基线 `0/5` 拦截 | **`5/5` 拦截 · 0 误报** | `ToothGrowth` 60 行五段流水线产物见 `examples/`，独立复跑一致 |
| 端到端 4 案例脚本回归 (`eval_compare.py`) | 4 类注入故障未拦截 | **4/4 全通过 · 4/4 故障检出** | 全部 `audit rc=0`（0 ERROR/0 WARN），可执行案例复跑 `3/3` 一致 |
| 故障注入：等量换 ID / 均值交换 / 样本量错位 | 旧版审计 0/27 | **27/27 · 25/27 · 20/27** | 27 份合法重排对照均为 **0 误报** |
| 数值精度修复（对照 SciPy 1.15.3） | 极端尺度 Welch `p=0.99999` | **`p=3.747e-17` 精确对齐** | 同步修复 Bonferroni 派发与 Wine 秩效应量 `H/(N-1)` |
| 开箱自测 (`scripts/selftest.py`) & 规范体检 | — | **`SELFTEST_OK` · 0 FAIL / 0 WARN** | 完整 `README.md` + 可复算基准，脱离开发目录可复跑 |

**适用边界与限制**：本 Skill 不自动替 Agent 决定业务口径，也不支持视觉看图检查（依赖纯标准库媒体探针与源数据回查）；遇损坏输入、`n<3` 或零方差列时诚实降级并披露 `uncertainty` 与 `limits`。
