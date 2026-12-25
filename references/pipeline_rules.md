# 按问题选择核对方法

## 有多表、版本或重复测量时

- 先按字典确定观测单位和版本优先级。整批替换与逐条更新会留下不同的行。记录旧表、采用的版本、连接前后计数和两侧未匹配键。不要把同一来源的派生表再并回去。
- 在单侧唯一的连接中先检查唯一性。真正的一对多要保留重复的观测键，并说明重复来自何处。相同测量值本身不能证明重复录入。对等价数据源，先统一单位再逐键比较数值。
- 先看编码和起始行，分隔符与换行可能在引号内。保留原值，查清小数逗号和千位分隔。NA、ND、低于检测限和真零的含义由字典决定。没有换算依据时分开报告。
- 每个终点独立构建应纳入的样本。只比较行数会漏掉等量替换。两次测量同一人的行不能当成两个独立的人。外层核对可用：
  `from pipeline_kit import check_membership; check_membership(eligible_keys, used_keys, label=metric)`（保留重复次数与复合键，独立脚本可用 `collections.Counter` 等价实现）。

## 需要推断时

先确定目标量和设计，再看分布、独立性、离群和缺失。仅要求描述时，给出统计量、分母和局限即可。以下函数从 `stat_methods` 导入，返回值应核对 `method`、`estimate_metric` 或 `effect_metric`，以及实际区间和方法说明。自动路由有假设，不能代替任务指定的分析。

| 问题 | 方法与边界 |
|---|---|
| 两组或配对 | `compare_two_groups(a, b, paired=True)` 按已对齐位置计算 a−b。先按 ID 和访视配对。关注差值分布。符号秩法需要合理的对称性。独立组的 Welch 检验允许方差不齐，秩检验通常不等于检验均值差。 |
| 多组 | `compare_multi_groups(groups)` 按条件选择 ANOVA、Welch 或 Kruskal–Wallis。可用时参数法默认 Tukey 或 Games–Howell，否则配对比较用 Holm 校正，秩法用 Dunn。查看每项 `correction_method`。秩 ε² 使用经并列校正的 H/(N−1)。 |
| 明确指定校正 | `compare_multi_groups(groups, posthoc_correction="bonferroni")` 对指定的一组两两检验校正。`adjust_pvalues(ps, method)` 接受 holm、bonferroni、bh 或 fdr_bh，按原顺序返回。先定义比较族。不要重复校正已调整的概率。 |
| 相关及回归 | `correlation_test(xs, ys, method="pearson")` 用于线性相关，spearman 关注单调关系。`ols_with_vif(X, y, feature_names)` 用于线性模型。检查量纲、残差、影响点、共线性和可估性。奇异设计下不能解释不可辨识的系数。 |

核对小样本、零方差、分母为零和缺项。无可靠推断时保留描述结果，说明限制，避免将未定义量写成 0。记录方法、校正范围、区间算法和随机种子。可用 SciPy 会改变部分检验路径，随脚本注明运行环境。

## 单源渲染与阶段回退

- **单源渲染**：正文句子、Markdown 分组表、图例标签、误差定义与 `result.json` 必须从同一份未舍入 `stats` 字典渲染，最后再按显示精度格式化；极小非零 `p` 用科学计数法或上界（如 `<1e-4`），严禁将非零值写成 `0`。
- **进程内检查点与回退**：将 `scripts/` 加入 `sys.path` 后调用 `checkpoint(work, stage, name, artifacts=[...], n_in=..., n_out=..., note=...)`；失败时调用 `checkpoint(work, 3, "analysis", status="rolled_back", rollback_to=2, note="...")` 使目标及下游失效，按返回的 `resume_stage` 重算并重新登记。

## 图与结论的最后核对

1. 复算一个关键估计值。按组名或指标键索引，避免依赖排序位置。把比较双方及先后顺序写在结果旁。表内均值保留原始单位，百分率与百分点分开。
2. 从图的源表回查两个数据点和极值，核对轴方向、单位、图例、误差棒和刻度。柱长表达大小时保留零基线。无界面可使用 Agg，缺少绘图库可生成有刻度、文字和实际数据标记的 SVG。确认文件可读并检查标签是否被裁切。
3. 检查正文里的限定词。样本内关联不能推出因果，未达显著不能证明等效。报告有效 n 和排除原因，区分标准差、标准误和置信区间。若正文或图与结果矛盾，先定位最早出错阶段，再重建受影响的文件。
