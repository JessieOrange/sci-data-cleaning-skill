# 最小调用示例（示意，非正式案例结果）

下面用一段**自造的示意数据**演示接口。正式案例由平台提供，此处仅说明调用方式。

## 1. 示意输入（示意表 data.csv，含注入故障）

| sample_id | metric | concentration | note |
| --- | --- | --- | --- |
| S1 | glucose | 5.2 μg/mL | 未检测 |
| S1 | glucose | 5.20 μg/mL | - |
| S2 | glucose | -999 | - |
| S3 | glucose | 0 | - |
| S4 | glucose | 125 mg/L | - |

注入的故障：`S1` 出现两次（近似重复）；`S2` 用 `-999` 哨兵表缺失；`S3` 是真值 0；`S4` 单位不一致。

## 2. 调用

```bash
# 探查
python scripts/clean_pipeline.py probe --dir ./example_input
# 快照
python scripts/clean_pipeline.py snapshot --dir ./example_input --out ./work/snapshot
# 扫描故障
python scripts/clean_pipeline.py detect --table ./example_input/data.csv
# 清洗（规则见 rule_config.json）
python scripts/clean_pipeline.py clean --table ./example_input/data.csv --rules rule_config.json --out ./output/cleaning
# 报告 + 自检 + 组装
python scripts/clean_pipeline.py report --cleaned ./output/cleaning/cleaned.csv --out ./output/cleaning
python scripts/clean_pipeline.py verify --cleaned ./output/cleaning/cleaned.csv --report ./output/cleaning/quality_report.json
```

## 3. 示意输出（摘录，标为示例）

`cleaning_summary`：missing_marked=1（S2 的 `-999`→录入缺失），duplicates_dropped=1（S1 的近似重复保留一条），imputed=0。

**注意**：以上输入与输出均为示意，用于说明接口与流程，不代表任何正式案例结果。
