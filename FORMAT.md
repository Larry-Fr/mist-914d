# 输出字段与复核边界

## 先读原始契约

`inspect` 的 `output_contract` 是读题索引。按 `task.md` 和 `case.json` 原文确定键名、层级和含义。

| mode | 如何写 result.json |
|---|---|
| json_schema | 写实例。`required` 决定必填项，`properties` 中其余字段可选。按 `items`、`enum`、`additionalProperties` 约束写值。审计支持常用类型、局部引用及 allOf 子集，复杂组合要另核。 |
| field_list | 列出的字符串是顶层字段名。 |
| kv_dict | 保留业务键和约定类型。内嵌统计对象和文件路径不能互换。 |
| default_fallback | 无自定义契约时参考下例，按题目增补真实产物。 |

不要把 `$schema`、`properties`、`$defs`、`required` 等定义抄进结果。保留 case_id 原值，包括 0。产物路径从 result.json 的父目录解析，如 `reports/main.md`。来源路径另列。封闭契约下将不允许的诊断移到报告或 work。分析无改动时 `change_records: []` 合法。

## 小例子

以下为示意输入。readings.csv 的 id 为文本，mg 为质量，NA 表示未测。目标是已测样本的描述性均值。可运行的完整版本见 SUBMISSION.md。

```csv
id,mg
01,2
02,NA
03,4
```

```json
{
  "case_id": "demo",
  "status": "success",
  "sources": ["readings.csv"],
  "change_records": [{"line": 3, "reason": "NA"}],
  "uncertainty": ["Descriptive only"],
  "stats_path": "stats.json",
  "report_path": "report.md",
  "n": 2,
  "mean_mg": 3.0
}
```

按任务补充清洗表、统计结果、图、报告和可复跑脚本。保留来源行或键、原值、规则和变更后值。一个独立样本可能贡献多次观测，应注明 n 的口径。数值 0 和布尔值 false 均可有业务含义。

## 登记与恢复

`KIT` 指向 scripts/pipeline_kit.py。示例从已有的清洗表开始。只有发现主分析取错样本时才执行第二行。修复后实际重算，再登记完成的阶段。

```bash
python3 -B "$KIT" checkpoint --work /app/work --stage 2 --name clean --status completed --artifacts /app/work/clean.csv --n-in 3 --n-out 2 --note "filter: NA"
python3 -B "$KIT" checkpoint --work /app/work --stage 3 --name analysis --status rolled_back --rollback-to 3 --note "used rows before filtering"
```

- `checkpoint` 只登记已存在的非空文件，路径相对 work 或使用绝对路径。参数 `n_in`、`n_out` 按该阶段实际粒度填写，合并、筛选、配对和聚合写明口径。工作目录只用一个写入者。
- `rolled_back` 将目标阶段和下游失效，返回 `resume_stage`。重跑时检查输入和上游哈希，不能以旧文件仍在为由跳过重算。无法证实输入关系时从原始文件新建一次分析。
- 若任务需要 `pipeline_checkpoints`，按约定摘要记录 stage、name、status、n_in、n_out、artifacts、rollback_to、note。不要把有未完成阶段的结果标为成功。

## 读懂审计结果

审计默认写到标准输出。若使用 `--report`，选 work 下单独的文件，远离产物和检查点。`errors` 会使退出码为 1。`warnings` 需要有针对性地复核。

- 分组核对只适用于已有的 `groups` 或 `group_stats`。可用组名到统计对象的映射，或含 `group`、可选 `endpoint` 的对象数组。无需为审计新增字段。它核对单一可识别 Markdown 表中的 n、mean、median、sample SD、value、p 和 p_adj 等共有字段。
- 组名及指标唯一对应且口径可比时，按显示末位的半个单位容差比较，n 精确比较。不确定的标签、重复键、百分比尺度或多表只提示复核。没有可解析表时仍需核对正文。相同的错误同时写入结果和报告，只有独立复算才能发现。
- 媒体验活不能判断坐标和结论。核对图上实际标记、单位、组名、样本和误差定义，确认报告中的比较方向与效应量一致。

## 状态

优先使用任务规定的枚举。否则按下表选择，已有有效产物应保留。

| status | 何时使用 |
|---|---|
| success | 任务要求已实际完成且结果可信。客观缺失及方法局限仍应说明。 |
| partial | 仅一部分可交付，说明已完成内容和缺口。 |
| needs_review | 输入损坏、单位或样本对应有实质歧义，需要人工裁决。 |
| failed | 运行失败且没有可用分析结果，保留诊断。 |

非成功状态在 `limits` 或 `uncertainty` 中说明具体限制、受影响的结论和可行的恢复步骤。
