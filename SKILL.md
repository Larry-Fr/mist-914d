---
name: scientific-multistep-analysis
description: 科研多步骤数据分析。处理 CSV、TSV、JSON、SQLite 的字段单位对齐、清洗、配对或分组统计、可视化和报告数字回填。支持 Python 复跑、阶段检查点和失败恢复。Multistep scientific data analysis, reproducible reporting and recovery.
---

# 从原始数据到可复算报告

## 先锁定交付要求
读取 /input/task.md、case.json、字典和实际文件。容器中使用以下路径，本地按挂载位置替换。Python 3.11+，脚本仅依赖标准库。
```bash
KIT=/skills/weekly-skill/scripts/pipeline_kit.py
python3 -B "$KIT" inspect --input /input --work /app/work --out /app/work/inspect.json
```
先看 output_contract、risk_alerts、表头及抽样，再决定读法。探针结果是线索，不能替代全量核对。输入不写入，禁止用内置数据或预制答案。
列出所需结果、单位和证据。先保存可用的部分结果并标记 partial，完成后更新。输出在 /app/output，过程在 /app/work。
任务未指定状态枚举时，完成用 `success`，不要用 `ok` 或 `complete`。未完成用 `partial`、`needs_review` 或 `failed`。
result.json 保留 case_id、契约要求的键名与层级、status、sources、uncertainty 和 change_records。若契约禁止附加字段，把额外说明放在允许的报告或过程文件。不要复制 Schema 定义。产物路径从 result.json 所在目录算起。无明确格式才查 FORMAT.md。

## 用一个可重跑 Python 脚本完成任务
脚本放到输出目录，说明从哪里运行，使用相对位置或参数定位输入。只执行题目需要的阶段。分析本身须可脱离 Skill 复跑，检查点可在外层调用。
1. 先确认一行代表什么、版本替换规则和单位。按字典保留文本 ID 的前导零，核对连接基数、双方未匹配键和重复测量。等行数不能证明两表等价。
2. 逐条记录来源行或键、原值、修改值及原因。不要把 ND 或缺失填 0。记录每次过滤前后行数，区分观测数和独立样本数。
3. 先按 ID 配对再计算差值，记录方向、有效 n 和排除原因。按题意选择描述或推断统计。需要检验时查 references/pipeline_rules.md，可选用 stat_methods.py。
4. 如需图，用同一份计算表绘制，保留源数据及单位、误差定义。无绘图库时可用标准库生成数据驱动 SVG。不得声称已目视检查未看的图。
5. 报告和图从同一份未舍入结果生成，最后再格式化。按指标、组名、比较方向、单位和有效 n 读回核对主结论。极小的非零 p 用科学计数法或合适的上界。再从原始数据独立复算主结果。

## 分析前核对实际样本
有合并、配对或筛选时，按每个指标的纳入规则独立列出应纳入的键，再与真正参加计算的行比较。以下示例适用于每组每人一行，重复测量可再加访视键。不要从同一份分析表生成两边。
```python
from pipeline_kit import check_membership
check_membership(eligible_keys, ((r["group"], r["id"]) for r in used_rows), label=metric)
```
只比同一粒度。函数忽略顺序、保留重复次数，差异给出缺少和多出的键。无法确认对应关系就写明限制。独立交付脚本可用标准库 collections.Counter 做相同比较。

## 在脚本内登记实际产物
在外层将 Skill 的 scripts 目录加入 sys.path，按需调用。下面示意在已写出 clean.csv 后登记。
```python
from pipeline_kit import checkpoint
checkpoint(work, 2, "clean", artifacts=[clean_path.resolve()],
           n_in=len(raw_rows), n_out=len(clean_rows), note="filter: failed QC")
```
每个阶段一次调用，使用同一任务专用 work。相对产物路径以 work 为根。登记后不要覆盖上游文件。仅在确实失败时记录回退，例如
```python
checkpoint(work, 3, "analysis", status="rolled_back", rollback_to=2, note="QC filter omitted")
```
按返回的 resume_stage 从阶段 2 重算并重新登记下游。若清洗结果正确却取错分析行，从 3 重算；仅报告贴错组时从 5 重写。回退保留历史，不会替你执行分析。输入改变或换任务请使用新工作目录。命令行等价调用见 FORMAT.md。

## 只读审计后交付
```bash
python3 -B "$KIT" audit --input /input --output /app/output --work /app/work --report /app/work/audit_report.json
```
若无法运行 Python，仍用可用工具核实关键数值，保留可复跑脚本，在 uncertainty 列明未执行的检查，不得虚报通过。
退出码 1 时按 errors 修复根因后再检查，最多两轮。warnings 只用于复核。审计可核对部分分组表，正文、图上标记和方向仍须另查。用仅含原始输入和交付脚本的干净目录复跑。
不能完成时保留有效文件，使用 partial、needs_review 或 failed 并写明 limits 和 uncertainty。审计通过不能代替科学判断。
