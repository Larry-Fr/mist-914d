# 示例数据字典：ToothGrowth（公开经典实验数据集）

> **声明**：本目录为**独立公开教学/科研示例**（Crampton, 1947, *Journal of Nutrition*；R `datasets::ToothGrowth`，60 只豚鼠），与平台正式隐藏案例无关，仅用于演示和一键复算五段分析流水线。

| 字段 | 类型 | 单位 | 语义说明 |
|---|---|---|---|
| `id` | string | — | 独立动物编号（`G01`–`G60`，保留前导字符） |
| `supp` | string | — | 维生素 C 给药方式：`OJ`（橙汁）或 `VC`（抗坏血酸） |
| `dose_mg` | float | mg/day | 每日给药剂量（`0.5`、`1.0`、`2.0`） |
| `len_mm` | float | mm（标尺单位） | 牙母细胞长度实测值 |

## 示例任务目标
1. 核对 60 条独立记录无缺失/重复；
2. 比较 `OJ` 与 `VC` 两组牙长差异（含效应量与 95% CI），并比较三档剂量（`0.5` / `1.0` / `2.0 mg/day`）的多组差异及多重校正；
3. 从同一 `stats` 字典动态生成 `summary.svg`、`report.md`、`result.json`，并通过 `pipeline_kit.py audit` 与干净目录复跑验证。
