# 科研多步骤数据分析 Skill · v4

## 好任务

一张表保留了两个样本，分析脚本也读入两个样本。如果脚本把第二个样本换成了第一个样本的重复行，行数仍然正确。同样，报告交换两组的均值后，所有数字仍然能在原结果里找到。这两种错误都会改变科研结论。

本 Skill 面向从 CSV、TSV、JSON 或 SQLite 生成清洗数据、统计结果、图表、报告和可复跑脚本的任务。使用者提供原始文件、数据字典和问题。Agent 编写符合任务的分析代码，工具负责检查容易遗漏的对应关系，并记录失败后应重算的阶段。

## 好作品

Python 3.11+，只需标准库，部分可选统计可利用 SciPy。将目录作为 Skill 加载，入口为 SKILL.md。无需配置专用工作流，分析脚本可以独立运行。

- `pipeline_kit.py inspect` 汇总文件、表结构、类型风险和交付要求。`data_probe.py` 处理分隔符、引号内换行和只读 SQLite 路径。抽样发现需要复查的地方，不能确定业务口径。
- `check_membership` 比较应纳入和实际参加分析的观测键，保留重复次数。调用方负责独立确定资格、粒度和配对。只给两边相同的行数没有鉴别力。
- `stat_methods.py` 提供可选方法。按 ID 对齐后再做配对。符号秩法在差值数不超过 1000 时用 Walsh 均值的中位数，更大样本明确标为差值中位数。按返回的估计量名称和单位解读结果。
- `checkpoint` 记录实际文件和哈希，`stage_ledger.py` 使回退目标及下游失效。按 `resume_stage` 重新计算并登记，需保留旧版内容时另存文件。
- `pipeline_kit.py audit` 只读核对契约、脚本、检查点、分组表和媒体文件。审计报告另存到 work。分组表存在多种解释时保留复核提示。最多修复两轮，仍有缺口则保留可用结果并说明限制。详见 FORMAT.md。

### 可运行示例

在 Skill 根目录用 Python 执行以下代码。示例中的 id 是文本，mg 是质量，NA 表示未测。任务只求已测样本的均值，不要求绘图。特意给分析步骤传入一个重复样本，验证定位和恢复。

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

错误提示中应有缺少的 03 和多出的 01。跳过核对直接取均值会得到 2.0 mg。读取阶段 2 已保存的正确记录并重算后，末行输出 `n=2, mean=3.0 mg`。阶段 1 和 2 无需重做。正式任务请使用独立持久目录和真实输入。

## 好效果

以下是本地故障注入，均使用已有的 27 份报告。在内存中只交换均值或样本量，另以原报告和完整行换序为对照。比较同一审计项新增的错误或具体提示。仅数值修复版和 v2 在两类错位上均无新增信号。

| 对照 | v2 检出 | v4 确定错误 | v4 新增复核提示 |
|---|---:|---:|---:|
| 两组均值交换 | 0/27 | 7/27 | 18/27 |
| 样本量错位 | 0/27 | 9/27 | 11/27 |

两组有效对照均无硬误报，原报告中 8 份有一般复核提示。显式传入独立资格键时，样本核对函数识别了全部 27 次等量换 ID，正确和重排各 27 次全部通过。该函数依赖调用方提供真实的两组键。没有自动核对自由文本的方向、单位和旧值，复杂表格也可能漏检。

统计回归中，三次比较的一个原始 p 约为 0.04813。旧版指定 Bonferroni 时错误沿用 BH，修复后调整值约为 0.14439。是否跨过 0.05 会改变结果解释。

### 独立 Agent 实测

本地 Codex 使用同一批合成输入完成跨表核对、修订版配对和回归作图，每组每题各三次。各次均在新目录复跑原输入和改动后的输入，再由不知道版本的评审核对报告正文和渲染图。下表将程序能检查的结果和完整交付分开。

| 条件 | 自动核验通过 | 加入正文与图表盲审后通过 | 耗时中位数 |
|---|---:|---:|---:|
| 无 Skill | 6/9 | 6/9 | 88.41 秒 |
| v2 | 7/9 | 7/9 | 82.38 秒 |
| v4 冻结候选 | 8/9 | 4/9 | 88.44 秒 |

两个 Skill 组各有 9 次读到指引，均未观察到调用 pipeline_kit 的命令。候选组有 4 份在改值后仍写旧结论或旧排除对象，另有 1 份图例无法区分组别。此次未证明交付质量提升。表中只代表该本地试验，无法换算成官方得分。试验冻结后另修复嵌套 JSON 非有限值校验，未重新开展整组对照。
