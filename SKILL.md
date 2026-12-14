---
name: data-cleaner
description: >-
  科研数据清洗与处理：按数据字典、逐指标单位/QC规则与清洗工单，对含编码/存储/单位故障的
  聚合表做非破坏清洗（标记缺失类型、识别重复、无损单位与编码转换、标记异常），并生成字段级
  质量报告与可复跑规则。绝不推断总体统计、绝不填补缺失/无效源值。
---

# 科研数据清洗与处理

把一段"脏"的科研聚合表，按**数据字典 + 逐指标单位/QC 规则 + 显式清洗工单**清洗成可复核、
可直接支撑下游统计的结果，并留下"每处改动都有规则和依据、报告数字与结果表一致、他人能复跑"的证据。

## 何时使用

- 输入是科研聚合表（已发表汇总表的转录件），含有**注入的存储/编码故障**（乱码、-999 哨兵、空格当缺失、单位混用、精度丢失、近似重复）。
- 题目/材料里提供了**数据字典**（字段名、语义、量纲）和**逐指标单位/QC 规则**、**清洗工单**。
- 需要交付：清洗后的表 + 字段级质量报告 + 规则表 + 日志 + 转换记录，且全程可复核。

## 不做什么（硬约束）

1. **绝不填补缺失/无效源值**：缺失只标记类型（`未检测` / `低于检出限` / `录入缺失`），保留原值记录，不按均值/中位数/众数填充。
2. **绝不推断总体统计**：不计算总体均值、置信区间、回归、显著性检验；只描述"这份表里有什么、改了什么、依据是什么"。
3. **不把"0"当缺失**：真值 0 与"未测到"是两回事，`0` 保持原样。
4. **不静默改数据**：每处改动（编码、单位、去重、标记）都写进 `audit_trail`，附规则与理由。
5. **不覆盖原文件**：清洗前先快照，输出到独立目录，原始文件原样保留。

## 工作流程（按顺序执行）

### Phase 0 — 读题与定位资源

读 `/input/case.json` 与 `task.md`，确认本案例要求。定位三类输入文件（可能在 `/input/` 或材料目录）：

- **数据表**：CSV / TSV / Excel（聚合表转录件）。
- **数据字典**：字段名、语义、类型、单位、约束。
- **单位/QC 规则 + 清洗工单**：逐指标应使用的单位、有效范围、缺失哨兵、去重主键、处理步骤。

用 `python scripts/clean_pipeline.py probe --dir <输入目录>` 列出文件、编码、分隔符、表头。

### Phase 1 — 快照（可复现）

```bash
python scripts/clean_pipeline.py snapshot --dir <输入目录> --out /app/work/snapshot
```

记录每个输入文件的 sha256 与大小。清洗**只读原文件**，绝不改写。

### Phase 2 — 把字典/规则/工单固化为 rule_config.json

通读数据字典、单位/QC 规则、清洗工单，写出机器可读的规则配置（字段语义、单位换算、缺失哨兵、去重主键、异常判据）。模板见 `templates/rule_config.example.json`。关键字段：

- `table.file / encoding / delimiter`：数据表定位与读取参数。
- `missing.sentinels`：哪些字符串是"录入缺失"哨兵（如 `-999`、空格、`NA`）。
- `missing.types`：缺失文本与缺失类型的映射（未检测/低于检出限/录入缺失）。
- `unit_conversions`：单位换算（`from_unit`/`to_unit`/`factor`），必须**无损、可逆**。
- `dedup.keys`：真实主键（样品编号、时间戳、受试者标识等），`fuzzy_normalize=true` 处理大小写/空格近似重复。
- `fields[].valid_min / valid_max`：物理上下限，用于异常标记（只标记、不剔除）。

若题面没有显式字典/规则，按字段本身的语义**如实写出假设**，并在 `rule_config` 里注明"该条规则为推断，依据为……"，不臆造单位或量纲。

### Phase 3 — 扫描故障（只报告，不改动）

```bash
python scripts/clean_pipeline.py detect --table <数据表>
```

输出三类故障线索：**编码乱码**（mojibake）、**哨兵缺失值**、**数值与单位混排**。据此核对/补全 rule_config。

### Phase 4 — 清洗（非破坏）

```bash
python scripts/clean_pipeline.py clean --table <数据表> --rules rule_config.json --out /app/output/cleaning
```

脚本会：标记缺失类型（不填充）→ 按规则做单位换算（逐条留映射）→ 按主键去重（近似重复先规范化）→ 标记异常（保留原值、加 `_outlier_flag`）。产出 `cleaned.csv`、`missing_log.json`、`audit_trail.json`、`outlier_log.json`。

### Phase 5 — 生成字段级质量报告（由清洗表机械重算）

```bash
python scripts/clean_pipeline.py report --cleaned /app/output/cleaning/cleaned.csv --out /app/output/cleaning
```

产出 `quality_report.json`：每字段的总数、缺失数、缺失率、唯一值数、类型、min/max，以及异常标记数。**所有数字直接由 `cleaned.csv` 计算**，保证报告与结果表一致。

### Phase 6 — 自检

```bash
python scripts/clean_pipeline.py verify --cleaned /app/output/cleaning/cleaned.csv --report /app/output/cleaning/quality_report.json
```

检查两件事：(1) 报告数字与清洗表是否一致；(2) `missing_log` 里的缺失格在清洗表里仍为空（确认未发生填补）。若出现不一致或填补，定位并修正规则，重跑。

### Phase 7 — 组装 result.json

```bash
python scripts/clean_pipeline.py assemble \
  --case-id <case_id> --rules rule_config.json \
  --missing-log /app/output/cleaning/missing_log.json \
  --audit-trail /app/output/cleaning/audit_trail.json \
  --outlier-log /app/output/cleaning/outlier_log.json \
  --report /app/output/cleaning/quality_report.json \
  --verify /app/output/cleaning/verify.json \
  --snapshot /app/work/snapshot/*.json \
  --out /app/output
```

把 `verify` 的输出先落盘为 `verify.json`。`result.json` 含 `case_id`、`status`、`main_result`、`cleaning_summary`、`quality_report`、`rule_config`、`reproducibility`、`change_records`、`uncertainty`。

## 输出结构（/app/output 下）

- `result.json`：结构化结果（含 case_id、状态、主结果、清洗摘要、质量报告、规则、复现信息、变更记录、不确定性）。
- `cleaning/cleaned.csv`：清洗后的表。
- `cleaning/quality_report.json`：字段级质量报告（与清洗表一致）。
- `cleaning/missing_log.json` / `audit_trail.json` / `outlier_log.json`：缺失标记、每处改动、异常标记。
- `snapshot/`：原始文件哈希（复现证据）。

## 异常与边界

- **空表 / 全列缺失**：如实报告，不填充；`status=partial`，在 `uncertainty` 说明。
- **编码乱码**：`detect` 报告 mojibake 模式；确认后按 `table.encoding` 指定正确编码重读，转换记录进 `audit_trail`。
- **单位不明**：不猜单位；在 `uncertainty` 记录"该字段单位无法从材料确认"，不换算。
- **主键冲突 / 无主键**：无可靠主键时不强行去重，记录"去重键不可得，保留全部行并说明"。
- **文件损坏 / 权限不足**：报错并停止该步骤，`status=failed`，不伪造结果。
- **无法解释的结果**：在 `uncertainty` 逐条列出，不掩盖。

## 自查清单（提交前）

- [ ] 缺失值只标记类型、未填充任何数值。
- [ ] 真值 0 未被当成缺失。
- [ ] 每处改动在 `audit_trail` 有规则与理由。
- [ ] 单位换算无损、有映射表。
- [ ] 质量报告数字与 `cleaned.csv` 逐字段一致（`verify` 通过）。
- [ ] 原始文件有快照哈希，可复跑。
