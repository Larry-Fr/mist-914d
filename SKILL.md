---
name: scientific-multistep-analysis
description: 科研多步骤数据分析。处理 CSV、TSV、JSON、SQLite 的字段单位对齐、清洗、配对或分组统计、可视化和报告数字回填。支持 Python 复跑、阶段检查点、失败恢复与开箱自测。Multistep scientific data analysis, reproducible reporting and recovery.
---

# 从原始数据到可复算报告

## 1. 先探底并锁定契约
读取 `/input/task.md`、`case.json`、数据字典与实际文件（本地按挂载路径替换）。Python 3.11+，脚本纯标准库。
```bash
KIT=/skills/weekly-skill/scripts/pipeline_kit.py
python3 -B "$KIT" inspect --input /input --work /app/work --out /app/work/inspect.json
```
- 先看 `output_contract`、`contract_skeleton`（可直接照填的零 Schema 元键骨架）、`risk_alerts` 与表头抽样再定读法；`inspect` 会自动登记阶段 1 输入指纹。探针是线索，不替代全量核对；输入只读，禁用内置数据或预制答案。
- 尽早按 `contract_skeleton` 保存可用中间 `result.json` 并标 `partial`，完成后更新。输出放 `/app/output`，过程放 `/app/work`。
- 未指定状态枚举时，完成用 `success`（勿用 `ok`/`complete`），未完成用 `partial`、`needs_review` 或 `failed`。
- `result.json` 保留 `case_id`、原契约必填键与层级、`status`、`sources`、`uncertainty`、`change_records`；禁止复制 Schema 元键；产物路径相对 `result.json` 所在目录。缺格式时查 `FORMAT.md`。

## 2. 单源原生 Python 脚本串联分析
将独立可重跑脚本写入 `/app/output`（脱离 Skill 仍可复跑，参数或相对路径定位输入），只做题目要求的阶段：
1. **导入对齐**：按字典确认观测粒度、版本优先级、单位与前导零文本 ID；核对连接基数、未匹配键与重复测量（等行数不等于等价）。
2. **清洗守恒**：逐条记录来源行/键、原值、改值与原因；禁把 `NA`/`ND`/`<LOD` 填 0；记录过滤前后行数，区分观测数与独立样本数。
3. **成员与统计**：合并/配对/筛选后，独立核对应纳入键与实际计算键（可选 `check_membership` 或 `collections.Counter`）；先按 ID 配对再算差值，注明方向、有效 `n` 与排除原因；检验路由与 `stat_methods.py` 见 `references/pipeline_rules.md`。
4. **单源出图与报告（严禁硬编码）**：把全部未舍入统计量、有效 `n`、单位与排除名单存入同一 `stats` 对象，**报告正文、Markdown 表格、图表与图例标签、`result.json` 全部由此对象动态生成**；输入或筛选变更后重跑同一脚本同步刷新全部产物。容器含 `matplotlib` 时优先用 `Agg` 后端导出 300 DPI `PNG` 预览（附同源绘图数据表），无绘图库降级标准库数据驱动 `SVG`；禁声称目视检查未看的图。

## 3. 阶段检查点与失败回退
在清洗/分析/出图/报告落盘后调用 `checkpoint` 登记产物（用法见 `references/pipeline_rules.md` 与 `FORMAT.md`）：
```bash
python3 -B "$KIT" checkpoint --work /app/work --stage 2 --name clean --status completed --artifacts /app/output/clean.csv --n-in 100 --n-out 96 --note "filter: failed QC"
```
仅在真实失败时登记 `--status rolled_back --rollback-to <stage>`，按返回的 `resume_stage` 从最早出错阶段重算并刷新下游，不覆盖未回退上游。

## 4. 只读审计与独立复跑后交付
```bash
python3 -B "$KIT" audit --input /input --output /app/output --work /app/work --report /app/work/audit_report.json
```
- 退出码 1 按 `errors` 修根因后再审（最多 2 轮）；`warnings` 用于人工复核。审计核对契约、路径、检查点、分组表与媒体，正文方向与图例仍须按 `stats` 回读确认。
- 用仅含原始输入和交付脚本的干净目录复跑确认数值一致；无法完成时保留有效产物，标 `partial`/`needs_review`/`failed` 并写明 `limits` 与 `uncertainty`。
- 工具链开箱自检：`python3 -B /skills/weekly-skill/scripts/selftest.py`。
