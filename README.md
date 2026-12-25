# 科研多步骤数据分析 Skill (`scientific-multistep-analysis`)

面向 AI Agent 的**零私有 DSL 轻量外骨骼**，覆盖 CSV / TSV / JSON / SQLite 的「导入对齐 → 清洗守恒 → 成员核对与统计推断 → 无视觉发表级可视化 → 单源报告回填与只读审计」完整科研分析链，全部脚本基于 **Python 3.11+ 标准库**零强依赖（存在 `scipy` / `matplotlib` 时自动协同）。

## 目录结构

| 路径 | 职责 |
|---|---|
| `SKILL.md` | Agent 入口指引（YAML frontmatter + 4 步低摩擦流水线 + 单源渲染硬约束） |
| `FORMAT.md` | 四态 `output_contract` 优先级、默认回退 Schema、状态枚举与语义复核表 |
| `SUBMISSION.md` | 参赛说明（好任务 / 好作品 / 好效果）与最小可运行示例 |
| `references/pipeline_rules.md` | 统计方法路由、成员核对、进程内检查点回退与单源渲染细则 |
| `scripts/pipeline_kit.py` | 唯一主 CLI：`inspect`（探底）/ `checkpoint`（阶段登记与回退）/ `audit`（只读 10 项审计） |
| `scripts/data_probe.py` / `media_probe.py` / `stat_methods.py` | 纯标准库数据探针、无视觉媒体探针（PNG/PDF/SVG）与可选统计原语 |
| `scripts/stage_ledger.py` / `claim_checks.py` | 追加式阶段账本（回退失效与 `resume_stage`）、重复敏感成员核对与分组表核对 |
| `scripts/selftest.py` / `scripts/benchmark_demo.py` | 开箱一键自测脚本 & 真实公开数据集（`ToothGrowth`）可复算对照基准脚本 |
| `examples/` | 公开示例输入字典（`toothgrowth_demo/data.csv`）与可复算基准摘要（`benchmark_summary.json`） |

## 快速开始与调用方式

1. **安装与加载**：无需 `pip install`，将本目录直接作为 Skill 挂载（如 `/skills/weekly-skill`），Agent 读取根目录 `SKILL.md` 即可触发。
2. **标准 3 步 CLI 工作流**：
   ```bash
   # 1. 输入与契约探底
   python3 -B scripts/pipeline_kit.py inspect --input /input --work /app/work --out /app/work/inspect.json
   # 2. 按需登记阶段检查点或失败回退（返回 resume_stage）
   python3 -B scripts/pipeline_kit.py checkpoint --work /app/work --stage 2 --name clean --status completed --artifacts /app/output/clean.csv
   # 3. 交付前只读 10 项分级审计（不修改 result.json）
   python3 -B scripts/pipeline_kit.py audit --input /input --output /app/output --work /app/work --report /app/work/audit_report.json
   ```

## 开箱自测与可复算基准

在 Skill 根目录执行以下两条命令，无需外部测试目录即可完整复现工具链闭环与对照数据：

```bash
# 一键开箱自测（等量换 ID 拦截 + 阶段回退重算 + 审计 + 独立复跑）
python3 -B scripts/selftest.py

# 真实公开数据集（ToothGrowth 60行）五段端到端运行 + 故障注入对照基准复算
python3 -B scripts/benchmark_demo.py
```

## 适用边界与限制

- **不替代科学判断**：探针与审计提供确定性线索，业务口径与实验设计以数据字典和任务要求为准。
- **纯文本无视觉约束**：不依赖视觉看图模型，通过 `media_probe.py` 校验 PNG/PDF/SVG 结构完整并要求图文与 `result.json` 单源同步。
- **诚实降级**：遇损坏输入、样本量 `n<3`、零方差或分母为零时保留已有合法产物，诚实标注 `partial`/`needs_review`/`failed` 并写明 `limits` 与 `uncertainty`。
