# data-cleaner — 科研数据清洗与处理 Skill

一个可被 Agent 调用的科研数据清洗 Skill：按**数据字典 + 逐指标单位/QC 规则 + 清洗工单**，
对含编码/存储/单位故障的聚合表做**非破坏清洗**，交付可复核的清洗结果、字段级质量报告与规则。

## 核心特性

- **不填补、不推断**：缺失值只标记类型（未检测/低于检出限/录入缺失），真值 0 不动，不推断总体统计。
- **无损转换**：编码、单位换算逐条留映射表，可逆、不丢精度。
- **报告一致**：质量报告全部数字由清洗后的表机械重算，杜绝"报告数字对不上表"。
- **可复现**：输入快照 + sha256、规则外置 `rule_config.json`、全程日志。

## 目录

```
SKILL.md                         工作流与硬约束
scripts/clean_pipeline.py        确定性流水线（probe/snapshot/detect/clean/report/verify/assemble）
templates/rule_config.example.json   规则配置模板
templates/result_schema.json         结果结构
references/cleaning_rules.md         清洗规则依据（按评分维度）
examples/minimal_example.md          最小调用示例（示意）
```

## 依赖

- Python ≥ 3.9，`pandas`、`numpy`（平台 `scientific-python` 工具提供）。
- 无其他第三方依赖；脚本为纯文本、UTF-8。

## 调用方式

Agent 按 `SKILL.md` 的 8 个 Phase 依次执行；脚本命令均以 `python scripts/clean_pipeline.py <子命令> ...` 调用，
每个子命令返回 JSON，便于程序化判断。

## 适用与限制

- **适用**：聚合表转录件 + 数据字典 + 单位/QC 规则 + 清洗工单；缺失/异常/重复/格式/质量报告五类处理。
- **不适用**：统计建模与假设检验、出版级图表、数据库运维、实验方案设计、论文写作。
- **限制**：单位与量纲以题面材料为准，材料未明确的在 `uncertainty` 如实记录、不臆造。
