#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""data-cleaner 的确定性流水线脚本（依赖 scientific-python：pandas/numpy）。

设计原则（对应题面"组织方 concrete cleaning revision2"）：
  1. 不推断总体统计、不填补缺失/无效源值 —— 缺失值只标记类型（未检测/低于检出限/录入缺失），绝不填充。
  2. 单位/编码转换无损，逐条留映射表（转换记录），可逆。
  3. 数据质量报告的全部数字由清洗后的表机械重算，保证"报告数字与结果表一致"。
  4. 规则外置为 rule_config.json，输入留快照+哈希，全流程可复跑。

子命令：
  probe     探查输入目录：文件、编码、分隔符、表格形状
  snapshot  快照原始文件并记录 sha256（可复现）
  detect    扫描表格：编码乱码/哨兵缺失值/单位不一致/精度问题/潜在重复
  clean     按 rule_config 清洗：标记缺失类型/单位换算/去重/异常标记/格式规范化（不填补）
  report    由清洗表机械重算字段级质量报告
  verify    核验报告数字与清洗表一致 + 确认未发生填补
  assemble  组装 result.json 与全部产物
"""
import argparse
import hashlib
import io
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULT_SENTINELS = ["-999", "-9999", "-99", "NA", "N/A", "n/a", "null", "NULL", "NaN", "nan", "None", "", " ", "-", "--", "."]
MOJIBAKE = [
    ("Ã©", "é"), ("Ã¨", "è"), ("Ã¼", "ü"), ("Ã¶", "ö"), ("Ã¤", "ä"),
    ("ÃŸ", "ß"), ("â€™", "'"), ("â€œ", '"'), ("â€", "—"), ("Â", ""),
    ("ã€", "€"), ("ï¼", "（"),
]
MISSING_TYPE_TEXT = {
    "未检测": ["未检测", "未检出", "not detected", "n.d.", "nd", "not_detected"],
    "低于检出限": ["低于检出限", "lod", "<lod", "<检测限", "检出限以下", "below detection"],
    "录入缺失": ["", " ", "-", "--", ".", "na", "n/a", "null", "none", "nan", "-999", "-9999", "-99"],
}


def _emit(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _detect_encoding(raw: bytes) -> str:
    for enc in ("utf-8", "gb18030", "gbk", "big5", "cp1252", "latin-1"):
        try:
            raw.decode(enc)
            return enc
        except (UnicodeDecodeError, LookupError):
            continue
    return "latin-1"


def _detect_delimiter(text: str) -> str:
    head = text[:2000]
    for sep in (",", "\t", ";", "|"):
        if sep in head:
            return sep
    return ","


def _read_table(path: str, encoding: str = "auto", delimiter: str = "auto"):
    p = Path(path)
    raw = p.read_bytes()
    enc = _detect_encoding(raw) if encoding == "auto" else encoding
    text = raw.decode(enc, errors="replace")
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        df = pd.read_excel(p)
        return df, {"encoding": None, "delimiter": None, "shape": list(df.shape)}
    sep = _detect_delimiter(text) if delimiter == "auto" else delimiter
    df = pd.read_csv(io.StringIO(text), sep=sep, engine="python", dtype=str, keep_default_na=False)
    return df, {"encoding": enc, "delimiter": sep, "shape": list(df.shape)}


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _missing_type(value: str) -> str:
    v = _norm(value)
    for mtype, pats in MISSING_TYPE_TEXT.items():
        for pat in pats:
            if v == pat or (pat and v.startswith(pat)):
                return mtype
    if v.startswith("<") and re.search(r"\d", v):
        return "低于检出限"
    if v in ("0", "0.0", "0.00"):
        return "真值0"
    return ""


# --------------------------------------------------------------------------- #
# probe
# --------------------------------------------------------------------------- #
def cmd_probe(args):
    d = Path(args.dir)
    files = []
    for p in sorted(d.iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        rec = {"file": p.name, "size": p.stat().st_size}
        if p.suffix.lower() in (".csv", ".tsv", ".txt", ".xlsx", ".xlsm"):
            raw = p.read_bytes()
            enc = _detect_encoding(raw)
            text = raw.decode(enc, errors="replace")
            sep = _detect_delimiter(text) if p.suffix.lower() != ".xlsx" else None
            rec.update({"encoding": enc, "delimiter": sep, "lines": len(text.splitlines())})
            if p.suffix.lower() != ".xlsx" and sep:
                try:
                    df = pd.read_csv(io.StringIO(text), sep=sep, engine="python", dtype=str, keep_default_na=False, nrows=5)
                    rec["header"] = list(df.columns)
                    rec["ncols"] = len(df.columns)
                except Exception as exc:  # noqa: BLE001
                    rec["parse_error"] = f"{type(exc).__name__}"
        elif p.suffix.lower() in (".json", ".yaml", ".yml", ".md"):
            rec["kind"] = "document"
        files.append(rec)
    _emit({"status": "ok", "files": files})
    return 0


# --------------------------------------------------------------------------- #
# snapshot
# --------------------------------------------------------------------------- #
def cmd_snapshot(args):
    d = Path(args.dir)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    records = []
    for p in sorted(d.iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        raw = p.read_bytes()
        h = hashlib.sha256(raw).hexdigest()
        (out / (p.name + ".sha256")).write_text(h + "  " + p.name, encoding="utf-8")
        records.append({"file": p.name, "sha256": h, "size": len(raw)})
    (out / "snapshot_manifest.json").write_text(
        json.dumps({"files": records}, ensure_ascii=False, indent=2), encoding="utf-8")
    _emit({"status": "ok", "files": records,
           "manifest": str(out / "snapshot_manifest.json"),
           "note": "原始文件哈希已记录，用于复现与增量更新；清洗绝不覆盖原始文件。"})
    return 0


# --------------------------------------------------------------------------- #
# detect（扫描故障，只报告不改动）
# --------------------------------------------------------------------------- #
def cmd_detect(args):
    df, meta = _read_table(args.table)
    text = df.to_string() if hasattr(df, "to_string") else str(df)
    mojibake_hits = []
    for bad, good in MOJIBAKE:
        cnt = text.count(bad)
        if cnt:
            mojibake_hits.append({"pattern": bad, "suggested": good, "count": cnt})

    sentinel_hits = []
    for col in df.columns:
        for val in df[col].astype(str):
            v = val.strip()
            if v in DEFAULT_SENTINELS or _norm(v) in DEFAULT_SENTINELS:
                sentinel_hits.append({"column": col, "value": v})
    sentinel_summary = {}
    for h in sentinel_hits:
        sentinel_summary.setdefault((h["column"], h["value"]), 0)
        sentinel_summary[(h["column"], h["value"])] += 1

    # 单位不一致：数值列里若混有"数值+单位"文本（如 "1.2 mg/L"）
    unit_mixed = []
    for col in df.columns:
        has_unit = df[col].astype(str).str.contains(r"[a-zA-Z/\u00b5]+$", regex=True, na=False).any()
        has_num = df[col].astype(str).str.match(r"^-?\d", na=False).any()
        if has_unit and has_num:
            unit_mixed.append(col)

    _emit({
        "status": "ok",
        "shape": meta["shape"],
        "encoding": meta["encoding"],
        "mojibake": mojibake_hits,
        "sentinel_values": [{"column": k[0], "value": k[1], "count": v} for k, v in sentinel_summary.items()],
        "unit_mixed_columns": unit_mixed,
        "hint": "mojibake=编码故障；sentinel=存储故障；unit_mixed=单位与数值混排。据此填写 rule_config 后 clean。"})
    return 0


# --------------------------------------------------------------------------- #
# clean（按规则清洗，非破坏，不填补）
# --------------------------------------------------------------------------- #
def _apply_missing(df, missing_types, sentinels):
    """把哨兵/缺失文本转 NaN，并返回逐格缺失类型日志。不填充。"""
    missing_log = []
    for col in df.columns:
        for idx, val in df[col].items():
            v = "" if pd.isna(val) else str(val)
            mt = _missing_type(v)
            if mt == "真值0":
                continue  # 0 是真值，不动
            if mt:
                df.at[idx, col] = np.nan
                missing_log.append({"row": int(idx), "column": col, "original": v, "missing_type": mt})
            elif _norm(v) in sentinels or v.strip() in sentinels:
                df.at[idx, col] = np.nan
                missing_log.append({"row": int(idx), "column": col, "original": v, "missing_type": "录入缺失"})
    return df, missing_log


def _decimals(s):
    return len(s.split(".")[1]) if "." in s else 0


def _fmt(num, dec):
    if dec == 0:
        return str(int(round(num)))
    return f"{num:.{dec}f}"


def _apply_units(df, conversions, trail):
    """按规则做单位换算，输出纯数值；逐条留可逆映射，单位写进 unit_map。"""
    unit_map = {}
    for conv in conversions:
        col = conv.get("field")
        factor = float(conv.get("factor", 1.0))
        from_u = _norm(conv.get("from_unit", ""))
        to_u = _norm(conv.get("to_unit", ""))
        implicit = _norm(conv.get("implicit_unit", ""))
        if col not in df.columns:
            continue
        unit_map[col] = conv.get("to_unit", "")
        for idx, val in df[col].items():
            if pd.isna(val) or str(val).strip() == "":
                continue
            s = str(val).strip()
            m = re.match(r"^(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(.*)$", s)
            if not m:
                trail.append({"row": int(idx), "column": col, "action": "non_numeric_kept",
                              "from": s, "note": "非数值单元格，保留原值"})
                continue
            num = float(m.group(1))
            unit_part = _norm((m.group(2) or "").strip())
            dec = _decimals(m.group(1))
            if unit_part and unit_part == from_u:
                df.at[idx, col] = _fmt(num * factor, dec)
                trail.append({"row": int(idx), "column": col, "action": "unit_convert",
                              "from": s, "to": df.at[idx, col], "factor": factor,
                              "from_unit": conv.get("from_unit"), "to_unit": conv.get("to_unit")})
            elif unit_part and unit_part == to_u:
                df.at[idx, col] = _fmt(num, dec)
                trail.append({"row": int(idx), "column": col, "action": "unit_strip",
                              "from": s, "to": df.at[idx, col], "unit": conv.get("to_unit")})
            elif unit_part:
                trail.append({"row": int(idx), "column": col, "action": "unit_unknown",
                              "from": s, "note": f"单位 '{m.group(2).strip()}' 无法与规则匹配，保留原值"})
            elif implicit == from_u:
                df.at[idx, col] = _fmt(num * factor, dec)
                trail.append({"row": int(idx), "column": col, "action": "unit_convert",
                              "from": s, "to": df.at[idx, col], "factor": factor,
                              "from_unit": conv.get("from_unit"), "to_unit": conv.get("to_unit"),
                              "note": "纯数值按列头隐式单位换算"})
            else:
                df.at[idx, col] = _fmt(num, dec)
    return df, trail, unit_map


def cmd_clean(args):
    rules = _load_json(args.rules)
    table_cfg = rules.get("table", {})
    df, meta = _read_table(args.table,
                           encoding=table_cfg.get("encoding", "auto"),
                           delimiter=table_cfg.get("delimiter", "auto"))
    df["_src_row"] = [str(i) for i in range(len(df))]
    missing_cfg = rules.get("missing", {})
    sentinels = missing_cfg.get("sentinels", DEFAULT_SENTINELS)
    df, missing_log = _apply_missing(df, missing_cfg.get("types", {}), sentinels)

    trail = []
    df, trail, unit_map = _apply_units(df, rules.get("unit_conversions", []), trail)

    # 去重（按主键；近似重复先规范化再比较）
    dedup_cfg = rules.get("dedup", {})
    dup_groups = []
    if dedup_cfg.get("keys"):
        keys = dedup_cfg["keys"]
        sub = df[keys].astype(str).copy()
        if dedup_cfg.get("fuzzy_normalize", True):
            sub = sub.apply(lambda c: c.str.strip().str.lower().str.replace(r"\s+", "", regex=True))
        dup_mask = sub.duplicated(keep=dedup_cfg.get("keep", "first"))
        dup_groups = [[int(i) for i in g.index] for _, g in sub[dup_mask].groupby(list(sub.columns))] if dup_mask.any() else []
        # 记录被删行的原始内容到 trail
        for idx in df.index[dup_mask]:
            trail.append({"row": int(idx), "action": "dedup_drop", "keys": {k: df.at[idx, k] for k in keys}})
        df = df[~dup_mask].reset_index(drop=True)

    # 异常值标记（只标记 flag 列，不剔除、不填补）
    outlier_flag = np.zeros(len(df), dtype=bool)
    outlier_log = []
    for fc in rules.get("fields", []):
        col = fc.get("name")
        if col not in df.columns:
            continue
        lo = fc.get("valid_min")
        hi = fc.get("valid_max")
        if lo is None and hi is None:
            continue
        numeric = pd.to_numeric(df[col], errors="coerce")
        for pos, idx in enumerate(df.index):
            v = numeric.at[idx]
            if pd.isna(v):
                continue
            if (lo is not None and v < lo) or (hi is not None and v > hi):
                outlier_flag[pos] = True
                outlier_log.append({"src_row": str(df.at[idx, "_src_row"]), "column": col, "value": float(v),
                                    "rule": f"超出物理界限 [{lo}, {hi}]", "action": "标记异常，保留原值"})

    df["_outlier_flag"] = outlier_flag.astype(int)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "cleaned.csv", index=False, encoding="utf-8-sig")
    (out / "missing_log.json").write_text(json.dumps(missing_log, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "audit_trail.json").write_text(json.dumps(trail, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "outlier_log.json").write_text(json.dumps(outlier_log, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "units.json").write_text(json.dumps(unit_map, ensure_ascii=False, indent=2), encoding="utf-8")

    _emit({
        "status": "ok",
        "shape": list(df.shape),
        "missing_marked": len(missing_log),
        "unit_conversions": sum(1 for t in trail if t["action"] == "unit_convert"),
        "duplicates_dropped": sum(1 for t in trail if t["action"] == "dedup_drop"),
        "outliers_flagged": len(outlier_log),
        "imputed": 0,
        "outputs": {"cleaned": str(out / "cleaned.csv"), "missing_log": str(out / "missing_log.json"),
                    "audit_trail": str(out / "audit_trail.json"), "outlier_log": str(out / "outlier_log.json"),
                    "units": str(out / "units.json")},
    })
    return 0


# --------------------------------------------------------------------------- #
# report（由清洗表机械重算，保证报告与结果一致）
# --------------------------------------------------------------------------- #
def cmd_report(args):
    df = pd.read_csv(args.cleaned, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    fields = []
    for col in df.columns:
        if col.startswith("_"):
            continue
        vals = df[col]
        total = len(vals)
        missing = int((vals == "").sum())
        numeric = pd.to_numeric(vals, errors="coerce")
        fields.append({
            "field": col,
            "total": total,
            "missing": missing,
            "missing_rate": round(missing / total, 4) if total else 0,
            "non_missing": total - missing,
            "unique": int(vals.nunique()),
            "dtype": "numeric" if numeric.notna().sum() > 0.5 * (total - missing) and (total - missing) > 0 else "text",
            "min": float(numeric.min()) if numeric.notna().any() else None,
            "max": float(numeric.max()) if numeric.notna().any() else None,
        })

    outlier_count = int(df["_outlier_flag"].astype(int).sum()) if "_outlier_flag" in df.columns else 0
    report = {
        "generated_from": args.cleaned,
        "rows_after_cleaning": len(df),
        "columns": len(fields),
        "fields": fields,
        "outliers_flagged": outlier_count,
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "quality_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _emit({"status": "ok", "report": report})
    return 0


# --------------------------------------------------------------------------- #
# verify（报告数字与清洗表一致 + 未填补）
# --------------------------------------------------------------------------- #
def cmd_verify(args):
    df = pd.read_csv(args.cleaned, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    report = _load_json(args.report).get("report", _load_json(args.report))
    mismatches = []
    for f in report.get("fields", []):
        col = f["field"]
        total = len(df)
        missing = int((df[col] == "").sum())
        if f.get("total") != total:
            mismatches.append({"field": col, "metric": "total", "report": f.get("total"), "actual": total})
        if f.get("missing") != missing:
            mismatches.append({"field": col, "metric": "missing", "report": f.get("missing"), "actual": missing})

    # 未填补检查：missing_log 里的行（按 _src_row 对齐）在清洗表里应为空
    missing_log = _load_json(Path(args.cleaned).parent / "missing_log.json") if (Path(args.cleaned).parent / "missing_log.json").exists() else []
    imputed_found = []
    for m in missing_log:
        col = m["column"]
        src_row = str(m.get("row", m.get("src_row")))
        if "_src_row" in df.columns:
            match = df[df["_src_row"].astype(str) == src_row]
            if match.empty:
                continue  # 该行已在去重中被删除，无需核对
            v = str(match.iloc[0].get(col, ""))
        else:
            v = str(df.at[int(m["row"]), col]) if int(m["row"]) < len(df) else ""
        if v not in ("", "nan"):
            imputed_found.append({"src_row": src_row, "column": col, "value": v})

    _emit({
        "status": "ok",
        "report_table_mismatches": mismatches,
        "imputed_cells": imputed_found,
        "clean": not mismatches and not imputed_found,
    })
    return 0


# --------------------------------------------------------------------------- #
# assemble
# --------------------------------------------------------------------------- #
def cmd_assemble(args):
    rules = _load_json(args.rules)
    missing_log = _load_json(args.missing_log) if Path(args.missing_log).exists() else []
    trail = _load_json(args.audit_trail) if Path(args.audit_trail).exists() else []
    outlier_log = _load_json(args.outlier_log) if Path(args.outlier_log).exists() else []
    report = _load_json(args.report) if Path(args.report).exists() else {}
    verify = _load_json(args.verify) if Path(args.verify).exists() else {}
    snapshot = _load_json(args.snapshot) if Path(args.snapshot).exists() else {}

    result = {
        "case_id": args.case_id or "unknown",
        "status": "success" if verify.get("clean") else "partial",
        "task_type": "scientific_data_cleaning",
        "main_result": {
            "cleaned_table": "cleaned.csv",
            "quality_report": "quality_report.json",
            "final_status": "清洗完成且报告一致" if verify.get("clean") else "部分通过",
        },
        "sources": json.loads(args.sources) if args.sources else [],
        "cleaning_summary": {
            "missing_marked": len(missing_log),
            "unit_conversions": sum(1 for t in trail if t.get("action") == "unit_convert"),
            "duplicates_dropped": sum(1 for t in trail if t.get("action") == "dedup_drop"),
            "outliers_flagged": len(outlier_log),
            "imputed": 0,
        },
        "quality_report": report,
        "rule_config": rules,
        "reproducibility": {"snapshot": snapshot, "rules_file": args.rules},
        "verify": verify,
        "uncertainty": [],
        "change_records": trail,
    }

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    _emit({"status": "ok", "result_path": str(out / "result.json"),
           "missing": len(missing_log), "conversions": result["cleaning_summary"]["unit_conversions"],
           "duplicates": result["cleaning_summary"]["duplicates_dropped"], "imputed": 0})
    return 0


def main():
    p = argparse.ArgumentParser(description="data-cleaner 确定性流水线")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("probe"); pr.add_argument("--dir", required=True); pr.set_defaults(func=cmd_probe)
    sn = sub.add_parser("snapshot"); sn.add_argument("--dir", required=True); sn.add_argument("--out", required=True); sn.set_defaults(func=cmd_snapshot)
    dt = sub.add_parser("detect"); dt.add_argument("--table", required=True); dt.set_defaults(func=cmd_detect)
    cl = sub.add_parser("clean")
    cl.add_argument("--table", required=True); cl.add_argument("--rules", required=True); cl.add_argument("--out", required=True); cl.set_defaults(func=cmd_clean)
    rp = sub.add_parser("report"); rp.add_argument("--cleaned", required=True); rp.add_argument("--out", required=True); rp.set_defaults(func=cmd_report)
    vf = sub.add_parser("verify"); vf.add_argument("--cleaned", required=True); vf.add_argument("--report", required=True); vf.set_defaults(func=cmd_verify)
    asm = sub.add_parser("assemble")
    for a in ("case-id", "rules", "missing-log", "audit-trail", "outlier-log", "report", "verify", "snapshot", "sources", "out"):
        asm.add_argument(f"--{a}", required=(a in ("case-id", "rules", "out")))
    asm.set_defaults(func=cmd_assemble)

    args = p.parse_args()
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001
        _emit({"status": "error", "error": f"{type(exc).__name__}: {exc}"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
