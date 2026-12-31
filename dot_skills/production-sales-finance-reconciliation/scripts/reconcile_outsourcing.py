"""Unified CG03/CG04/CG05 outsourcing comparison and fee deliverables."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import deliverables
from reporting import NUMBER, Report, VERSION, decimal, display, status as report_status
from trade_extract import validate_month

from purchase_log.common import (
    CENT, COUNT_FIELDS, SIX, ZERO, add_sheet, dec, extract_timestamp,
    fixed_datetime, grouped, in_month, joined, max_timestamp, month_bounds,
    read_csv, read_gz, save_workbook, total, write_csv, write_json,
)

SOURCES = ("finance", "iom", "fms")
TIMESTAMP_FIELDS = (
    "date", "arrive_time", "finish_time", "calc_success_time",
    "head_created", "detail_created", "detail_updated",
    "bridge_created", "bridge_updated",
)


def _data_timestamp(result):
    rows = []
    raw = result.get("raw") or {}
    for name in ("finance", "iom", "fms", "bridge"):
        rows.extend(raw.get(name) or [])
    return max_timestamp(rows, TIMESTAMP_FIELDS)

DETAIL_COLUMNS = (
    "doc", "supplier", "party", "factory", "wh", "material", "unit",
    "cg03", "cg04", "cg05", "qty_status", "fee_808_status", "fee_807_status",
    "finance_rows", "iom_rows", "fms_rows", "unpriced_rows",
    "finance_qty", "iom_actual_qty", "iom_arrive_qty", "fms_qty", "unpriced_qty",
    "iom_minus_finance_qty", "fms_minus_finance_qty",
    "finance_unit_prices_808", "finance_unit_prices_807",
    "finance_808", "finance_808_recomputed", "fms_808", "fms_minus_finance_808",
    "finance_807", "finance_807_recomputed", "fms_807", "fms_minus_finance_807",
    "finance_calc_status", "finance_calc_failure", "pricing_failure_rows",
    "finance_zero_rows", "fms_zero_rows", "out_of_month_rows",
    "outsourcing_doc", "finance_id", "iom_id", "fms_id", "fms_doc", "flow",
    "finance_billing_time", "iom_billing_time", "fms_business_time",
    "finance_calc_success_time", "finance_cost_updated", "fms_created_time",
    "identical_fms_signatures",
    "fms_810", "fms_811", "company_dimension_applicable",
    "company_807_diff", "company_808_diff",
)

SUMMARY_COLUMNS = (
    "rule", "name", "status", "finance_rows", "iom_rows", "fms_rows",
    "finance_value", "counterpart", "iom_value", "fms_value", "difference",
    "iom_minus_finance", "fms_minus_finance", "difference_groups", "note", "notes",
)

FEE_SUMMARY_COLUMNS = (
    "rule", "name", "status", "finance_rows", "iom_rows", "fms_rows",
    "finance_value", "counterpart", "fms_value", "difference",
    "difference_groups", "note",
)

PURCHASE_SUMMARY_COLUMNS = (
    "rule", "name", "status", "finance_rows", "iom_rows", "fms_rows",
    "finance_value", "iom_value", "fms_value", "iom_minus_finance",
    "fms_minus_finance", "difference_groups", "notes",
)

ROLLUP_COLUMNS = (
    "supplier", "party", "unit", "docs", "groups", "units",
    "finance_rows", "iom_rows", "fms_rows", "unpriced_rows", "unpriced_qty",
    "finance_qty", "iom_actual_qty", "fms_qty", "iom_minus_finance_qty",
    "fms_minus_finance_qty", "finance_808", "finance_808_recomputed", "fms_808",
    "fms_minus_finance_808", "finance_807", "finance_807_recomputed", "fms_807",
    "fms_minus_finance_807", "pricing_failure_rows", "finance_zero_rows",
    "fms_zero_rows", "qty_difference_groups", "fee_808_difference_groups",
    "fee_807_difference_groups", "cg03_difference_groups",
    "cg04_difference_groups", "cg05_difference_groups",
)

EVIDENCE_COLUMNS = (
    "doc", "material", "unit", "supplier", "iom_line", "qty", "finance_line",
    "erp_external_detail", "erp_failed_order", "erp_failed_type",
    "erp_fail_reason", "fms_line", "fms_808", "fms_807",
)

ISSUE_COLUMNS = ("kind", "doc", "finance_line", "detail")


def _pick(row, *keys):
    for key in keys:
        if key in row and row[key] not in (None, ""):
            return row[key]
    return ""


def _dec_field(row, *keys):
    return dec(_pick(row, *keys))


def _norm_finance(row):
    return {
        "doc": str(row.get("doc") or ""),
        "date": str(_pick(row, "date", "order_billing_time")),
        "party": str(row.get("party") or ""),
        "supplier": str(row.get("supplier") or ""),
        "outsourcing_doc": str(row.get("outsourcing_doc") or ""),
        "factory": str(row.get("factory") or ""),
        "wh": str(row.get("wh") or ""),
        "source": str(row.get("source") or ""),
        "calc_status": str(row.get("calc_status") if row.get("calc_status") is not None else ""),
        "fail_reason": str(row.get("fail_reason") or ""),
        "calc_success_time": str(row.get("calc_success_time") or ""),
        "head_created": str(row.get("head_created") or ""),
        "finance_line": str(row.get("finance_line") or row.get("detail_id") or ""),
        "row_id": str(row.get("row_id") or ""),
        "material": str(row.get("material") or ""),
        "product_type": str(row.get("product_type") or ""),
        "qty": _dec_field(row, "qty"),
        "unit_price_808": _dec_field(row, "unit_price_808", "unit_price"),
        "amount_808": _dec_field(row, "amount_808", "amount"),
        "unit_price_807": _dec_field(row, "unit_price_807", "nt_unit_price"),
        "amount_807": _dec_field(row, "amount_807", "nt_amount"),
        "detail_updated": str(row.get("detail_updated") or ""),
    }


def _norm_iom(row):
    actual_good = _dec_field(row, "actual_good", "actual_num")
    actual_defective = _dec_field(row, "actual_defective", "defective_actual_num")
    arrive_good = _dec_field(row, "arrive_good", "arrive_num")
    arrive_defective = _dec_field(row, "arrive_defective", "defective_arrive_num")
    return {
        "doc": str(row.get("doc") or row.get("stock_order_id") or ""),
        "date": str(_pick(row, "date", "billing_time")),
        "supplier": str(row.get("supplier") or row.get("supplier_code") or ""),
        "factory": str(row.get("factory") or ""),
        "wh": str(row.get("wh") or ""),
        "owner": str(row.get("owner") or row.get("owner_code") or ""),
        "source": str(row.get("source") or row.get("in_stock_source") or ""),
        "status": str(row.get("status") or row.get("order_status") or ""),
        "arrive_time": str(row.get("arrive_time") or ""),
        "finish_time": str(row.get("finish_time") or ""),
        "iom_line": str(row.get("iom_line") or row.get("detail_id") or ""),
        "material": str(row.get("material") or ""),
        "product_type": str(row.get("product_type") or ""),
        "unit": str(row.get("unit") or row.get("base_unit_code") or ""),
        "qty": actual_good + actual_defective,
        "arrive_qty": arrive_good + arrive_defective,
        "actual_good": actual_good,
        "actual_defective": actual_defective,
    }


def _norm_fms(row):
    return {
        "doc": str(row.get("doc") or row.get("business_code") or ""),
        "date": str(_pick(row, "date", "business_date")),
        "party": str(_pick(row, "party", "purchase_company_code")),
        "seller_party": str(_pick(row, "seller_party", "seller_purchase_company_code")),
        "supplier": str(row.get("supplier") or row.get("supplier_code") or ""),
        "factory": str(row.get("factory") or ""),
        "wh": str(row.get("wh") or ""),
        "owner": str(row.get("owner") or row.get("owner_code") or ""),
        "fms_doc": str(row.get("fms_doc") or row.get("record_id") or ""),
        "flow": str(row.get("flow") or row.get("flow_code") or ""),
        "head_created": str(row.get("head_created") or row.get("create_time") or ""),
        "fms_line": str(row.get("fms_line") or ""),
        "material": str(row.get("material") or ""),
        "product_type": str(row.get("product_type") or ""),
        "unit": str(row.get("unit") or row.get("unit_code") or ""),
        "line_party": str(_pick(row, "line_party", "purchase_company_code")),
        "qty": _dec_field(row, "qty", "num"),
        "amount_808": _dec_field(row, "amount_808", "amount"),
        "amount_807": _dec_field(row, "amount_807", "nt_amount"),
        "amount_810": _dec_field(row, "amount_810", "company_outsourcing_not_tax_freight_price"),
        "amount_811": _dec_field(row, "amount_811", "company_outsourcing_tax_freight_price"),
        "has_company_fields": any(
            key in row for key in (
                "amount_810", "amount_811",
                "company_outsourcing_not_tax_freight_price",
                "company_outsourcing_tax_freight_price",
            )
        ),
        "detail_updated": str(row.get("detail_updated") or ""),
    }


def _norm_bridge(row):
    return {
        "doc": str(row.get("doc") or ""),
        "main_doc": str(row.get("main_doc") or ""),
        "effective_doc": str(row.get("effective_doc") or ""),
        "finance_line": str(row.get("finance_line") or ""),
        "iom_line": str(row.get("iom_line") or ""),
        "factory": str(row.get("factory") or ""),
        "supplier": str(row.get("supplier") or ""),
        "material": str(row.get("material") or ""),
        "product_type": str(row.get("product_type") or ""),
        "unit": str(row.get("unit") or ""),
        "bridge_qty": _dec_field(row, "bridge_qty", "arrive_num"),
        "date": str(row.get("date") or row.get("billing_time") or ""),
    }


def _effective_doc(bridge_row):
    return bridge_row.get("effective_doc") or bridge_row.get("doc") or bridge_row.get("main_doc") or ""


def _issue(issues, kind, doc="", finance_line="", detail=""):
    issues.append({
        "kind": str(kind), "doc": str(doc or ""),
        "finance_line": str(finance_line or ""), "detail": str(detail),
    })


def load_extracts(directory, fee_only=False):
    directory = Path(directory)
    data = {"directory": str(directory), "fee_only": bool(fee_only)}
    for name in ("finance", "fms", "bridge"):
        rows = read_gz(directory, f"outsourcing_{name}")
        if rows is None:
            rows = read_csv(directory / f"{name}.csv")
        data[name] = rows or []
    iom = read_gz(directory, "outsourcing_iom")
    if iom is None:
        iom = read_csv(directory / "iom.csv")
    if fee_only:
        iom = None
    data["iom"] = iom or []
    data["has_iom"] = iom is not None
    data["fee_only"] = bool(fee_only or iom is None)
    return data


def prepare(data, fee_only=False):
    issues = []
    raw_iom = [] if fee_only or not data.get("has_iom", data.get("iom") is not None) else data.get("iom", [])
    raw_finance = data.get("finance", [])
    raw_fms = data.get("fms", [])
    raw_bridge = data.get("bridge", [])

    fms_rows = [_norm_fms(row) for row in raw_fms]
    for row in fms_rows:
        if row["party"] != row["line_party"]:
            _issue(issues, "FMS主单与子单购方不一致", row["doc"], "", f"{row['party']} / {row['line_party']}")

    fms_tags = defaultdict(set)
    for row in fms_rows:
        fms_tags[(row["doc"], row["material"], row["unit"])].add(row["party"])

    bridge_rows = [_norm_bridge(row) for row in raw_bridge]
    fin_key, fin_line, iom_key, iom_line_map = {}, {}, {}, {}
    for row in bridge_rows:
        finance_line = row["finance_line"]
        if finance_line:
            fin_key[(row["doc"], finance_line)] = row
            fin_key.setdefault(("", finance_line), row)
            fin_line.setdefault(finance_line, row)
        iom_line = row["iom_line"]
        if iom_line:
            docs = {row["doc"], row["effective_doc"], row["main_doc"]}
            for doc in docs:
                if doc:
                    iom_key[(doc, iom_line)] = row
            iom_line_map.setdefault(iom_line, row)

    iom_rows = []
    iom_by_key, iom_by_line = {}, {}
    if raw_iom:
        for raw in raw_iom:
            row = _norm_iom(raw)
            iom_rows.append(row)
            iom_by_key.setdefault((row["doc"], row["iom_line"]), row)
            iom_by_line.setdefault(row["iom_line"], row)

    finance_rows = []
    fin_by_iom, fin_by_line = {}, {}
    for raw in raw_finance:
        row = _norm_finance(raw)
        finance_line = row["finance_line"]
        link = fin_key.get((row["doc"], finance_line)) or fin_key.get(("", finance_line)) or fin_line.get(finance_line)
        if not link:
            _issue(issues, "财务明细缺少完工桥接", row["doc"], finance_line, "bridge 中未找到对应 finance_line")
            continue
        effective = _effective_doc(link)
        row["doc"] = row["doc"] or effective
        row["effective_doc"] = effective
        row["iom_line"] = link["iom_line"]
        row["unit"] = link["unit"]
        for field in ("factory", "supplier", "material", "product_type"):
            if row.get(field) and link.get(field) and row[field] != link[field]:
                _issue(issues, f"{field}与桥接不一致", row["doc"], finance_line,
                       f"{row[field]} / {link[field]}")
        src = None
        if raw_iom:
            src = (iom_by_key.get((effective, link["iom_line"]))
                   or iom_by_key.get((row["doc"], link["iom_line"]))
                   or iom_by_line.get(link["iom_line"]))
            if not src:
                _issue(issues, "财务明细缺少IOM完工入库行", row["doc"], finance_line,
                       f"iom_line={link['iom_line']}")
                continue
            for field in ("factory", "supplier", "material", "product_type"):
                if row.get(field) and src.get(field) and row[field] != src[field]:
                    _issue(issues, f"财务与IOM {field}不一致", row["doc"], finance_line,
                           f"{row[field]} / {src[field]}")
            if row.get("wh") and src.get("wh") and row["wh"] != src["wh"]:
                _issue(issues, "财务与IOM仓库不一致", row["doc"], finance_line,
                       f"{row['wh']} / {src['wh']}")
            if link.get("unit") and src.get("unit") and link["unit"] != src["unit"]:
                _issue(issues, "桥接与IOM单位不一致", row["doc"], finance_line,
                       f"{link['unit']} / {src['unit']}")
            if row["qty"] != link["bridge_qty"]:
                _issue(issues, "财务数量与桥接数量不一致", row["doc"], finance_line,
                       f"{display(row['qty'])} / {display(link['bridge_qty'])}")
        row["unit"] = row.get("unit") or (src.get("unit") if src else "")
        finance_rows.append(row)
        pair = (row["doc"], link["iom_line"])
        if pair in fin_by_iom:
            _issue(issues, "同一IOM明细存在重复财务行", row["doc"], finance_line,
                   f"iom_line={link['iom_line']}")
        fin_by_iom[pair] = row
        fin_by_iom.setdefault((effective, link["iom_line"]), row)
        if finance_line:
            fin_by_line[finance_line] = row

    prepared_iom = []
    for row in iom_rows:
        link = iom_key.get((row["doc"], row["iom_line"])) or iom_line_map.get(row["iom_line"])
        finance_line = link["finance_line"] if link else ""
        fin = (fin_by_iom.get((row["doc"], row["iom_line"]))
               or (fin_by_line.get(finance_line) if finance_line else None))
        if fin is None and link:
            fin = (fin_by_iom.get((_effective_doc(link), row["iom_line"]))
                   or (fin_by_line.get(link["finance_line"]) if link["finance_line"] else None))
        row["finance_line"] = finance_line
        row["priced"] = fin is not None
        if link and link.get("unit"):
            row["unit"] = link["unit"]
        if fin:
            row["party"] = fin["party"]
        else:
            parties = fms_tags.get((row["doc"], row["material"], row["unit"]), set())
            if not parties and link:
                parties = fms_tags.get((_effective_doc(link), row["material"], row["unit"]), set())
            if len(parties) == 1:
                row["party"] = next(iter(parties))
            else:
                row["party"] = "UNLINKED" if parties else ""
                if len(parties) > 1:
                    _issue(issues, "未计价行委托方不唯一", row["doc"], finance_line,
                           f"parties={','.join(sorted(parties))}")
        prepared_iom.append(row)

    groups = defaultdict(lambda: {side: [] for side in SOURCES})
    for side, rows in (("finance", finance_rows), ("iom", prepared_iom), ("fms", fms_rows)):
        for row in rows:
            key = tuple(str(row.get(field) or "") for field in
                        ("doc", "supplier", "party", "factory", "wh", "material", "unit"))
            groups[key][side].append(row)
    issues.sort(key=lambda row: (row["kind"], row["doc"], row["finance_line"], row["detail"]))
    return {
        "finance": finance_rows, "iom": prepared_iom, "fms": fms_rows,
        "bridge": bridge_rows, "groups": dict(groups), "issues": issues,
    }


def _amount_flag(fin_rows, fms_rows, recomputed, fin_field, fms_field, unpriced, failed):
    if failed:
        return "计价失败"
    if not fms_rows:
        return "缺少可比较金额"
    fin_amt = total(fin_rows, fin_field)
    fms_amt = total(fms_rows, fms_field)
    if recomputed != [row[fin_field] for row in fin_rows] or fin_amt != fms_amt:
        return "有差异"
    if unpriced:
        return f"金额一致（{unpriced}行未计价，两侧为0）"
    return "一致"


def compare_group(group, full, month, has_iom):
    a, b, c = (full[side] for side in SOURCES)
    af = [row for row in a if in_month(row["date"], month)]
    bi = [row for row in b if in_month(row["date"], month)]
    cf = [row for row in c if in_month(row["date"], month)]
    outside = [row for row in a + b + c if not in_month(row["date"], month)]
    unpriced = [row for row in bi if not row["priced"]]
    failed = [row for row in af if row["calc_status"] != "2"]
    rec_808 = [(row["unit_price_808"] * row["qty"]).quantize(SIX, rounding=ROUND_HALF_UP) for row in af]
    rec_807 = [(row["unit_price_807"] * row["qty"]).quantize(SIX, rounding=ROUND_HALF_UP) for row in af]
    expected_808 = Counter((row["date"], row["qty"], row["amount_808"]) for row in af)
    actual_808 = Counter((row["date"], row["qty"], row["amount_808"]) for row in cf)
    expected_807 = Counter((row["date"], row["qty"], row["amount_807"]) for row in af)
    actual_807 = Counter((row["date"], row["qty"], row["amount_807"]) for row in cf)
    finance_qty = Counter((row["iom_line"], row["date"], row["qty"]) for row in af)
    iom_priced_qty = Counter((row["iom_line"], row["date"], row["qty"]) for row in bi if row["priced"])
    fms_qty = Counter((row["date"], row["qty"]) for row in cf)
    expected_fms_qty = Counter((row["date"], row["qty"]) for row in af)

    if not has_iom:
        qty_status = "未执行"
    elif outside:
        qty_status = "有跨月归期记录"
    elif not bi or not cf:
        qty_status = "来源缺行或范围不一致"
    elif finance_qty != iom_priced_qty:
        qty_status = "数量明细有差异"
    elif unpriced:
        qty_status = f"数量差异仅来自{len(unpriced)}行未计价"
    elif expected_fms_qty != fms_qty:
        qty_status = "数量明细有差异"
    else:
        qty_status = "一致"

    s808 = _amount_flag(af, cf, rec_808, "amount_808", "amount_808", len(unpriced), failed)
    if s808 == "一致" and expected_808 != actual_808:
        s808 = "有差异"
    s807 = _amount_flag(af, cf, rec_807, "amount_807", "amount_807", len(unpriced), failed)
    if s807 == "一致" and expected_807 != actual_807:
        s807 = "有差异"

    doc, supplier, party, factory, wh, material, unit = group
    company_applicable = (
        bool(cf)
        and all(row.get("has_company_fields") for row in cf)
        and all(row["party"] == row["seller_party"] for row in cf)
    )
    company_807 = total(cf, "amount_810") - total(af, "amount_807") if company_applicable else ZERO
    company_808 = total(cf, "amount_811") - total(af, "amount_808") if company_applicable else ZERO
    actual_fms_sig = actual_808
    row = dict(
        doc=doc, supplier=supplier, party=party, factory=factory, wh=wh,
        material=material, unit=unit,
        cg03=qty_status, cg04=s808, cg05=s807,
        qty_status=qty_status, fee_808_status=s808, fee_807_status=s807,
        finance_rows=len(af), iom_rows=len(bi), fms_rows=len(cf),
        unpriced_rows=len(unpriced),
        finance_qty=total(af, "qty"), iom_actual_qty=total(bi, "qty"),
        iom_arrive_qty=total(bi, "arrive_qty"), fms_qty=total(cf, "qty"),
        unpriced_qty=total(unpriced, "qty"),
        iom_minus_finance_qty=total(bi, "qty") - total(af, "qty"),
        fms_minus_finance_qty=total(cf, "qty") - total(af, "qty"),
        finance_unit_prices_808=joined(af, "unit_price_808"),
        finance_unit_prices_807=joined(af, "unit_price_807"),
        finance_808=total(af, "amount_808"), finance_808_recomputed=sum(rec_808, ZERO),
        fms_808=total(cf, "amount_808"),
        fms_minus_finance_808=total(cf, "amount_808") - total(af, "amount_808"),
        finance_807=total(af, "amount_807"), finance_807_recomputed=sum(rec_807, ZERO),
        fms_807=total(cf, "amount_807"),
        fms_minus_finance_807=total(cf, "amount_807") - total(af, "amount_807"),
        finance_calc_status=joined(af, "calc_status"),
        finance_calc_failure=joined(af, "fail_reason"),
        pricing_failure_rows=len(failed),
        finance_zero_rows=sum(1 for row in af if not row["unit_price_808"] or not row["amount_808"]),
        fms_zero_rows=sum(1 for row in cf if not row["amount_808"]),
        out_of_month_rows=len(outside),
        outsourcing_doc=joined(a, "outsourcing_doc"),
        finance_id=joined(a, "finance_line"), iom_id=joined(b, "iom_line"),
        fms_id=joined(c, "fms_line"), fms_doc=joined(c, "fms_doc"), flow=joined(c, "flow"),
        finance_billing_time=joined(a, "date"), iom_billing_time=joined(b, "date"),
        fms_business_time=joined(c, "date"),
        finance_calc_success_time=joined(af, "calc_success_time"),
        finance_cost_updated=joined(af, "detail_updated"),
        fms_created_time=joined(cf, "head_created"),
        identical_fms_signatures=sum(count - 1 for count in actual_fms_sig.values() if count > 1),
        fms_810=total(cf, "amount_810"), fms_811=total(cf, "amount_811"),
        company_dimension_applicable=company_applicable,
        company_807_diff=company_807, company_808_diff=company_808,
    )
    return row


def rollup(rows, *dimensions):
    keys = defaultdict(list)
    for row in rows:
        keys[tuple(row.get(dimension, "") for dimension in dimensions)].append(row)
    fields = (
        "finance_rows", "iom_rows", "fms_rows", "unpriced_rows", "unpriced_qty",
        "finance_qty", "iom_actual_qty", "fms_qty", "iom_minus_finance_qty",
        "fms_minus_finance_qty", "finance_808", "finance_808_recomputed",
        "fms_808", "fms_minus_finance_808", "finance_807",
        "finance_807_recomputed", "fms_807", "fms_minus_finance_807",
        "pricing_failure_rows", "finance_zero_rows", "fms_zero_rows",
    )
    result = []
    for key, group_rows in sorted(keys.items(), key=lambda item: str(item[0])):
        entry = dict(zip(dimensions, key))
        entry.update(
            docs=len({row["doc"] for row in group_rows if row["doc"]}),
            groups=len(group_rows), units=joined(group_rows, "unit"),
            **{field: total(group_rows, field) for field in fields},
            qty_difference_groups=sum(row["qty_status"] != "一致" for row in group_rows),
            fee_808_difference_groups=sum(row["fee_808_status"] != "一致" for row in group_rows),
            fee_807_difference_groups=sum(row["fee_807_status"] != "一致" for row in group_rows),
            cg03_difference_groups=sum(row["qty_status"] != "一致" for row in group_rows),
            cg04_difference_groups=sum(row["fee_808_status"] != "一致" for row in group_rows),
            cg05_difference_groups=sum(row["fee_807_status"] != "一致" for row in group_rows),
        )
        result.append(entry)
    return result


def _qty_state(rows, has_iom):
    if not has_iom:
        return "未执行"
    if not rows:
        return "无可比记录"
    statuses = [row["qty_status"] for row in rows]
    real_bad = [
        value for value in statuses
        if value not in ("一致", "未执行") and not value.startswith("数量差异仅来自")
    ]
    if real_bad:
        return "待核" if all(value == "有跨月归期记录" for value in real_bad) else "有差异"
    if any(value.startswith("数量差异仅来自") for value in statuses):
        return "待核"
    if all(value == "未执行" for value in statuses):
        return "未执行"
    return "一致"


def _fee_state(rows, field):
    if not rows:
        return "无可比记录"
    statuses = [row[field] for row in rows]
    comparable = [value for value in statuses if value == "一致" or value.startswith("金额一致（")]
    diffs = [value for value in statuses if value in ("有差异", "计价失败")]
    missing = [value for value in statuses if value == "缺少可比较金额"]
    pending = [
        value for value in statuses
        if value not in ("一致", "有差异", "计价失败", "缺少可比较金额")
        and not value.startswith("金额一致（")
    ]
    if diffs:
        return "有差异"
    if missing and not comparable:
        return "缺数据"
    if missing or pending:
        return "待核"
    if not comparable:
        return "无可比记录"
    return "一致"


def _summary_rows(rows, a, b, c, has_iom, verification):
    docs = verification["docs"]
    suppliers = verification["supplier_count"]
    units = verification["unit_count"]
    out_rows = verification["out_of_month_rows"]
    unpriced_rows = verification["unpriced_rows"]
    unpriced_qty = verification["unpriced_qty"]
    qty_state = _qty_state(rows, has_iom)
    qty_note = (
        f"同一批 {docs} 张源单、{suppliers} 家受委托方、{units} 个基本单位；"
        f"跨月归期 {out_rows} 行。"
    )
    if has_iom:
        if qty_state == "一致":
            qty_note += "数量明细一致。"
        if unpriced_rows:
            qty_note += f" {unpriced_rows} 行未计价（数量 {display(unpriced_qty)}），需业务确认报价。"
    else:
        qty_note += "仅加工费取数，未提取业务完工库存单，数量核对未执行。"
    qty_difference_groups = sum(row["qty_status"] != "一致" for row in rows) if has_iom else 0

    success_rows = verification["finance_calc_success_rows"]
    finance_rows = len(a)
    price_note = (
        f"比较ERP财务加工总成本与FMS 808含税含运。计价成功 {success_rows}/{finance_rows} 行，"
        f"财务零金额 {verification['finance_zero_rows']} 行，FMS零金额 {verification['fms_zero_rows']} 行，"
        f"定价晚于FMS建单 {verification['finance_price_after_fms_creation_groups']} 组。"
    )
    note_807_base = (
        f"比较ERP财务未税含运成本与FMS 807未税含运。计价成功 {success_rows}/{finance_rows} 行，"
        f"财务零金额 {verification['finance_zero_rows']} 行，FMS零金额 {verification['fms_zero_rows']} 行，"
        f"定价晚于FMS建单 {verification['finance_price_after_fms_creation_groups']} 组。"
    )

    def _fee_note(base, field, difference_field):
        note = base
        if not unpriced_rows:
            return note
        zero_consistent = (
            verification[difference_field] == ZERO
            and all(row[field] == "一致" or row[field].startswith("金额一致（") for row in rows)
        )
        if zero_consistent:
            return note + f"另有{unpriced_rows}行未计价，两侧均为0，金额不受影响。"
        return note + f"另有{unpriced_rows}行未计价，需业务确认报价。"

    note_808 = _fee_note(price_note, "fee_808_status", "fms_minus_finance_808")
    note_807 = _fee_note(note_807_base, "fee_807_status", "fms_minus_finance_807")
    fee_808_difference_groups = sum(row["fee_808_status"] != "一致" for row in rows)
    fee_807_difference_groups = sum(row["fee_807_status"] != "一致" for row in rows)
    summary = [
        dict(
            rule="CG03", name="外部委外完工入库数量", status=qty_state,
            finance_rows=len(a), iom_rows=len(b) if has_iom else "", fms_rows=len(c),
            finance_value=verification["finance_qty"],
            counterpart=verification["iom_actual_qty"] if has_iom else "",
            iom_value=verification["iom_actual_qty"],
            fms_value=verification["fms_qty"],
            difference=verification["fms_minus_finance_qty"],
            iom_minus_finance=verification["iom_minus_finance_qty"],
            fms_minus_finance=verification["fms_minus_finance_qty"],
            difference_groups=qty_difference_groups,
            note=qty_note, notes=qty_note,
        ),
        dict(
            rule="CG04", name="含税含运委外加工费",
            status=_fee_state(rows, "fee_808_status"),
            finance_rows=len(a), iom_rows="", fms_rows=len(c),
            finance_value=verification["finance_808"], counterpart="", iom_value="",
            fms_value=verification["fms_808"],
            difference=verification["fms_minus_finance_808"],
            iom_minus_finance="", fms_minus_finance=verification["fms_minus_finance_808"],
            difference_groups=fee_808_difference_groups,
            note=note_808, notes=note_808,
        ),
        dict(
            rule="CG05", name="未税含运委外加工费",
            status=_fee_state(rows, "fee_807_status"),
            finance_rows=len(a), iom_rows="", fms_rows=len(c),
            finance_value=verification["finance_807"], counterpart="", iom_value="",
            fms_value=verification["fms_807"],
            difference=verification["fms_minus_finance_807"],
            iom_minus_finance="", fms_minus_finance=verification["fms_minus_finance_807"],
            difference_groups=fee_807_difference_groups,
            note=note_807, notes=note_807,
        ),
    ]
    if not verification.get("has_807_fields", True):
        summary = [row for row in summary if row["rule"] != "CG05"]
    return summary


def reconcile(month, extract_dir=None, *, data=None, fee_only=False):
    raw = data if data is not None else load_extracts(extract_dir, fee_only=fee_only)
    effective_fee_only = bool(fee_only or raw.get("fee_only") or not raw.get("has_iom"))
    prepared = prepare(raw, fee_only=effective_fee_only)
    has_iom = not effective_fee_only and bool(raw.get("has_iom")) and bool(raw.get("iom"))
    rows = [
        compare_group(key, group, month, has_iom)
        for key, group in sorted(prepared["groups"].items())
    ]
    a = [row for row in prepared["finance"] if in_month(row["date"], month)]
    b = [row for row in prepared["iom"] if in_month(row["date"], month)] if has_iom else []
    c = [row for row in prepared["fms"] if in_month(row["date"], month)]

    def _finance_price_after():
        count = 0
        for group in prepared["groups"].values():
            if group["finance"] and group["fms"]:
                latest = max((row.get("calc_success_time") or "") for row in group["finance"])
                earliest = min((row.get("head_created") or "9") for row in group["fms"])
                if latest > earliest:
                    count += 1
        return count

    fms_created = [row["head_created"] for row in c if row["head_created"]]
    finance_calc = [row["calc_success_time"] for row in a if row["calc_success_time"]]
    raw_finance_rows = raw.get("finance") or []
    raw_fms_rows = raw.get("fms") or []
    has_807_fields = (
        any(any(key in row for key in ("amount_807", "nt_amount", "unit_price_807", "nt_unit_price"))
            for row in raw_finance_rows)
        and any(any(key in row for key in ("amount_807", "nt_amount")) for row in raw_fms_rows)
    )
    verification = dict(
        period=month,
        fee_only=effective_fee_only,
        has_iom=has_iom,
        has_807_fields=has_807_fields,
        docs=len({row["doc"] for row in rows}),
        groups=len(rows),
        supplier_count=len({row["supplier"] for row in rows}),
        unit_count=len({row["unit"] for row in rows}),
        supplier_codes=sorted({row["supplier"] for row in rows}),
        party_codes=sorted({row["party"] for row in rows}),
        factory_codes=sorted({row["factory"] for row in rows}),
        wh_codes=sorted({row["wh"] for row in rows}),
        finance_rows=len(a), iom_rows=len(b), fms_rows=len(c),
        finance_detail_ids=len({row["finance_line"] for row in a if row["finance_line"]}),
        iom_detail_ids=len({row["iom_line"] for row in b if row["iom_line"]}) if has_iom else 0,
        fms_detail_ids=len({row["fms_line"] for row in c if row["fms_line"]}),
        finance_qty=total(rows, "finance_qty"), iom_actual_qty=total(rows, "iom_actual_qty"),
        fms_qty=total(rows, "fms_qty"),
        iom_minus_finance_qty=total(rows, "iom_minus_finance_qty"),
        fms_minus_finance_qty=total(rows, "fms_minus_finance_qty"),
        finance_808=total(rows, "finance_808"), fms_808=total(rows, "fms_808"),
        fms_minus_finance_808=total(rows, "fms_minus_finance_808"),
        finance_807=total(rows, "finance_807"), fms_807=total(rows, "fms_807"),
        fms_minus_finance_807=total(rows, "fms_minus_finance_807"),
        qty_difference_groups=sum(row["qty_status"] != "一致" for row in rows) if has_iom else 0,
        fee_808_difference_groups=sum(row["fee_808_status"] != "一致" for row in rows),
        fee_807_difference_groups=sum(row["fee_807_status"] != "一致" for row in rows),
        cg03_difference_groups=sum(row["qty_status"] != "一致" for row in rows) if has_iom else 0,
        cg04_difference_groups=sum(row["fee_808_status"] != "一致" for row in rows),
        cg05_difference_groups=sum(row["fee_807_status"] != "一致" for row in rows),
        pricing_failure_rows=int(total(rows, "pricing_failure_rows")),
        finance_zero_rows=int(total(rows, "finance_zero_rows")),
        fms_zero_rows=int(total(rows, "fms_zero_rows")),
        unpriced_rows=int(total(rows, "unpriced_rows")),
        unpriced_qty=total(rows, "unpriced_qty"),
        missing_finance_groups=sum(1 for row in rows if row["finance_rows"] == 0),
        identical_groups_no_diff=sum(
            row["qty_status"] == "一致" and row["fee_808_status"] == "一致" and row["fee_807_status"] == "一致"
            for row in rows
        ),
        amount_difference_groups=sum(
            row["fms_minus_finance_808"] != ZERO or row["fms_minus_finance_807"] != ZERO
            for row in rows
        ),
        iom_status={"40": sum(row["status"] == "40" for row in b)} if has_iom else {},
        out_of_month_rows=int(total(rows, "out_of_month_rows")),
        finance_calc_success_rows=sum(row["calc_status"] == "2" for row in a),
        identical_fms_signature_extra_rows=int(total(rows, "identical_fms_signatures")),
        fms_created_after_month_rows=sum(row["head_created"][:7] > month for row in c if row["head_created"]),
        fms_created_min=min(fms_created, default=""),
        fms_created_max=max(fms_created, default=""),
        fms_creation_min=min(fms_created, default=""),
        fms_creation_max=max(fms_created, default=""),
        finance_calc_min=min(finance_calc, default=""),
        finance_calc_max=max(finance_calc, default=""),
        finance_price_after_fms_creation_groups=_finance_price_after(),
        prepare_issues=prepared["issues"],
        issues=prepared["issues"],
    )
    summary = _summary_rows(rows, a, b, c, has_iom, verification)
    verification["results"] = summary
    verification["verification"] = {key: value for key, value in verification.items()
                                     if key not in ("results", "verification")}

    differences = [
        row for row in rows
        if (row["qty_status"] not in ("一致", "未执行"))
        or row["fee_808_status"] != "一致"
        or row["fee_807_status"] != "一致"
    ]
    unpriced_evidence = []
    fms_by_group = defaultdict(list)
    for row in prepared["fms"]:
        fms_by_group[(row["doc"], row["material"], row["unit"])].append(row)
    for row in prepared["iom"]:
        if row["priced"] or not in_month(row["date"], month):
            continue
        candidates = [
            fms for fms in fms_by_group.get((row["doc"], row["material"], row["unit"]), [])
            if fms["qty"] == row["qty"]
        ]
        if not candidates:
            candidates = fms_by_group.get((row["doc"], row["material"], row["unit"]), [])
        finish_rows = candidates or fms_by_group.get((row["doc"], row["material"], ""), [])
        unpriced_evidence.append(dict(
            doc=row["doc"], material=row["material"], unit=row["unit"],
            supplier=row["supplier"], iom_line=row["iom_line"], qty=row["qty"],
            finance_line=row.get("finance_line", ""),
            erp_external_detail="未匹配财务外部委外明细",
            erp_failed_order="", erp_failed_type="", erp_fail_reason="",
            fms_line=joined(finish_rows, "fms_line"),
            fms_808=total(finish_rows, "amount_808"),
            fms_807=total(finish_rows, "amount_807"),
        ))
    unpriced_evidence.sort(key=lambda row: (row["doc"], row["material"], row["iom_line"]))
    return {
        "month": month,
        "fee_only": effective_fee_only,
        "has_iom": has_iom,
        "prepared": prepared,
        "raw": raw,
        "rows": rows,
        "summary": summary,
        "differences": differences,
        "supplier_summary": rollup(rows, "supplier", "unit"),
        "supplier_amounts": rollup(rows, "supplier"),
        "unit_summary": rollup(rows, "unit"),
        "unpriced_evidence": unpriced_evidence,
        "verification": verification,
        "issues": prepared["issues"],
    }


def write_outputs(directory, result, *, variant="fee"):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    raw = result.get("raw") or {}
    for name in ("finance", "iom", "fms", "bridge"):
        rows = raw.get(name)
        if name == "iom" and (rows is None or not result.get("has_iom")):
            continue
        write_csv(directory, f"{name}.csv", rows or [])
    summary_columns = PURCHASE_SUMMARY_COLUMNS if variant == "purchase" else FEE_SUMMARY_COLUMNS
    write_csv(directory, "summary.csv", result["summary"], columns=summary_columns)
    write_csv(directory, "detail.csv", result["rows"], DETAIL_COLUMNS)
    write_csv(directory, "differences.csv", result["differences"], DETAIL_COLUMNS)
    write_csv(directory, "supplier_summary.csv", result["supplier_summary"], ROLLUP_COLUMNS)
    write_csv(directory, "supplier_amounts.csv", result["supplier_amounts"], ROLLUP_COLUMNS)
    write_csv(directory, "unit_summary.csv", result["unit_summary"], ROLLUP_COLUMNS)
    write_csv(directory, "unpriced_evidence.csv", result["unpriced_evidence"], EVIDENCE_COLUMNS)
    if result["issues"]:
        write_csv(directory, "link_issues.csv", result["issues"], ISSUE_COLUMNS)
    write_json(directory, "summary.json", result["verification"])
    return directory


def resolve_stamp(month, extract_dir, override=None, timestamp=None, data_time=None):
    if override:
        return deliverables.date_stamp(None, override)
    stamps = timestamp or extract_timestamp(extract_dir)
    return deliverables.date_stamp(stamps or data_time, override)


def add_report_rows(report, result, *, prefix="", detail_sheets=None):
    summary = {row["rule"]: row for row in result["summary"]}
    month = result["month"]
    rows_by_doc = result["rows"]
    sheet_names = detail_sheets or {}
    for rule, basis, detail_sheet in (
        ("CG03", "外部委外完工入库 / FMS 804", "差异与未计价明细"),
        ("CG04", "财务加工总成本 / FMS 804 808", "差异与未计价明细"),
        ("CG05", "财务未税含运成本 / FMS 804 807", "差异与未计价明细"),
    ):
        row = summary.get(rule)
        if not row:
            continue
        item = f"{prefix}{rule} {row['name']}"
        detail = sheet_names.get(detail_sheet, detail_sheet) if result["differences"] else sheet_names.get("分组明细", "分组明细")
        if rule == "CG03":
            state = row["status"]
            if state not in ("有差异", "待核", "缺数据", "未执行", "无可比记录", "一致"):
                state = {"通过": "一致", "金额一致": "一致"}.get(state, "待核")
            left = row.get("finance_value")
            right = row.get("counterpart")
            if right in (None, ""):
                right = row.get("iom_value")
            delta = (decimal(left) - decimal(right)) if left not in (None, "") and right not in (None, "") else None
            note = row.get("note", "")
            if result["fee_only"]:
                state = "未执行"
        else:
            state = row["status"]
            if state not in ("有差异", "待核", "缺数据", "未执行", "无可比记录", "一致"):
                state = {"通过": "一致", "金额一致": "一致"}.get(state, "待核")
            left = row.get("finance_value")
            right = row.get("fms_value")
            delta = (decimal(left) - decimal(right)) if left not in (None, "") and right not in (None, "") else None
            note = row.get("note", "")
        report.add(item, state, basis, left, right, delta, note, detail)
    applicable = [row for row in rows_by_doc if row.get("company_dimension_applicable")]
    if applicable:
        company_807 = total(applicable, "company_807_diff")
        company_808 = total(applicable, "company_808_diff")
        delta = company_807 + company_808
        state = "有差异" if delta != ZERO else "一致"
        report.add(
            f"{prefix}CG04/CG05 公司维度（810/811）", state,
            "FMS 810/811 / 财务 807/808",
            total(applicable, "fms_810") + total(applicable, "fms_811"),
            total(applicable, "finance_807") + total(applicable, "finance_808"),
            delta,
            f"适用公司维度分组 {len(applicable)} 个；810-807 差 {display(company_807)}，811-808 差 {display(company_808)}。",
            sheet_names.get("分组明细", "分组明细"),
        )


def narrative_sections(result):
    verification = result["verification"]
    rows = result["rows"]
    summary = result["summary"]
    section_lines = [
        f"- 源单 {verification['docs']} 张、比较分组 {verification['groups']} 个、受委托方 {verification['supplier_count']} 家、基本单位 {verification['unit_count']} 个。",
        f"- 财务外部委外明细 {verification['finance_rows']} 行；IOM 完工入库明细 {verification['iom_rows']} 行；FMS 804 明细 {verification['fms_rows']} 行。",
        f"- 数量：财务 {display(verification['finance_qty'])}，IOM 实入 {display(verification['iom_actual_qty'])}，FMS {display(verification['fms_qty'])}，FMS－财务 {display(verification['fms_minus_finance_qty'])}。",
        f"- 含税含运 808：财务 {display(verification['finance_808'])}，FMS {display(verification['fms_808'])}，FMS－财务 {display(verification['fms_minus_finance_808'])}。",
        f"- 未税含运 807：财务 {display(verification['finance_807'])}，FMS {display(verification['fms_807'])}，FMS－财务 {display(verification['fms_minus_finance_807'])}。",
    ]
    if result["fee_only"]:
        section_lines.append("- 当前为仅加工费模式：未提取 IOM 完工入库单，CG03 数量核对未执行，808/807 与财务外部委外明细核对。")
    if verification["unpriced_rows"]:
        section_lines.append(
            f"- 未计价 IOM 行 {verification['unpriced_rows']} 行、数量 {display(verification['unpriced_qty'])}，"
            "FMS 与财务两侧金额为 0；需业务确认报价并留存取证。"
        )
    if verification["pricing_failure_rows"]:
        section_lines.append(f"- 财务计价失败 {verification['pricing_failure_rows']} 行，需重跑计价后复核。")
    if verification["finance_zero_rows"] or verification["fms_zero_rows"]:
        section_lines.append(
            f"- 财务零金额 {verification['finance_zero_rows']} 行，FMS 零金额 {verification['fms_zero_rows']} 行。"
        )
    if verification["out_of_month_rows"]:
        section_lines.append(f"- 跨月归期记录 {verification['out_of_month_rows']} 行，已在分组中保留并标记。")
    if result["issues"]:
        first = result["issues"][0]
        section_lines.append(
            f"- 完工桥接校验发现 {len(result['issues'])} 项问题，首项：{first['kind']}（{first['doc']} / {first['finance_line']}）。"
        )
    rule_lines = []
    for row in summary:
        rule_lines.append(
            f"- {row['rule']} {row['name']}：{row['status']}；差异分组 {row['difference_groups']} 组。{row.get('note', '')}"
        )
    anchors = []
    for row in result["differences"][:5]:
        anchors.append(
            f"- {row['doc']} / {row['material']} / {row['unit']}：数量 {row['cg03']}；808 {row['cg04']}；807 {row['cg05']}；"
            f"数量差 {display(row['fms_minus_finance_qty'])}，808 差 {display(row['fms_minus_finance_808'])}，807 差 {display(row['fms_minus_finance_807'])}。"
        )
    if anchors:
        rule_lines.append("- 差异与未计价分组摘录：")
        rule_lines.extend(anchors)
    sections = [
        ("批次概况", section_lines),
        ("分规则结论", rule_lines),
    ]
    applicable = [row for row in rows if row.get("company_dimension_applicable")]
    if applicable:
        sections.append((
            "公司维度（810/811）",
            [
                f"- 适用分组 {len(applicable)} 个；FMS 810－财务 807 差 {display(total(applicable, 'company_807_diff'))}，"
                f"FMS 811－财务 808 差 {display(total(applicable, 'company_808_diff'))}。",
                "- 仅当 FMS 分组的委托方与销售集采公司一致时启用，用于集团内公司维度核对。",
            ],
        ))
    sections.append((
        "口径与限制",
        [
            "- 808 为含税含运委外加工费；807 为未税含运委外加工费；810/811 为公司维度未税/含税含运加工费。",
            "- 数量按委托方、工厂、仓库、物料、单位及源单分组；未计价、缺行、跨月及计价失败均单独标记。",
            "- 本结果来自只读取数文件，不连接数据库、不回写业务数据。",
        ],
    ))
    return sections


def build_workbook(result, report, stamp):
    book = deliverables.workbook()
    verification = result["verification"]
    month = result["month"]
    extra = [
        ("批次信息", [
            f"账期：{month}；源单 {verification['docs']} 张，分组 {verification['groups']} 个，"
            f"供应商 {verification['supplier_count']} 家，单位 {verification['unit_count']} 个。",
            f"财务 {verification['finance_rows']} 行；IOM {verification['iom_rows']} 行；FMS {verification['fms_rows']} 行；"
            f"未计价 {verification['unpriced_rows']} 行；跨月归期 {verification['out_of_month_rows']} 行。",
            "808 含税含运：" + f"财务 {display(verification['finance_808'])}，FMS {display(verification['fms_808'])}，"
            f"差额 {display(verification['fms_minus_finance_808'])}；807 未税含运：财务 {display(verification['finance_807'])}，"
            f"FMS {display(verification['fms_807'])}，差额 {display(verification['fms_minus_finance_807'])}。",
        ]),
        ("口径说明", [
            "差额口径：汇总表 difference/fms_minus_finance 为 FMS 减财务；核对报告为左侧减右侧。",
            "807=未税含运；808=含税含运；810/811 为公司维度加工费，仅在适用分组核对。",
            "未计价、缺行、跨月归期、计价失败均在分组明细中逐组标记。",
        ]),
    ]
    deliverables.overview(book, report, extra=extra)
    add_sheet(book, "专项汇总", result["summary"], FEE_SUMMARY_COLUMNS, status_col="status")
    add_sheet(book, "单位汇总", result["unit_summary"],
              ("unit",) + tuple(col for col in ROLLUP_COLUMNS if col != "unit"))
    add_sheet(book, "供应商汇总", result["supplier_summary"],
              ("supplier", "unit", "docs", "groups", "units",
               "finance_rows", "iom_rows", "fms_rows", "unpriced_rows",
               "finance_qty", "iom_actual_qty", "fms_qty",
               "finance_808", "fms_808", "fms_minus_finance_808",
               "finance_807", "fms_807", "fms_minus_finance_807",
               "qty_difference_groups", "fee_808_difference_groups",
               "fee_807_difference_groups"))
    add_sheet(book, "分组明细", result["rows"], DETAIL_COLUMNS)
    add_sheet(book, "差异与未计价明细", result["differences"], DETAIL_COLUMNS)
    add_sheet(book, "未计价取证", result["unpriced_evidence"], EVIDENCE_COLUMNS)
    return book


def _fee_sections_and_meta(result, timestamp):
    month = result["month"]
    start, end = month_bounds(month)
    verification = result["verification"]
    meta = [
        ("账期", f"{deliverables.month_label(month)}（{start} 至 {end}，不含结束日）"),
        ("取数时点", timestamp or result.get("stamp") or ""),
        ("来源", "ERP 财务外部委外明细、IOM 完工入库、FMS 工厂生产业务 804、财务完工桥接"),
        ("范围", f"{verification['docs']} 张源单 / {verification['groups']} 个分组 / "
                 f"{verification['supplier_count']} 家受委托方 / {verification['unit_count']} 个单位"),
    ]
    if result["fee_only"]:
        meta.append(("取数模式", "仅加工费（--fee-only），未提取业务完工库存单"))
    notes = [
        "本报告由技能内置脚本按取数文件自动生成，同数据同结果。",
        "全程只读，未连接数据库、未修改业务数据。",
        "未税金额按源单实际未税口径比较；票面税率未逐单核验。",
    ]
    return meta, narrative_sections(result), notes


def main(argv=None):
    parser = argparse.ArgumentParser(description="核对委外加工费（CG03/CG04/CG05）并生成可复现交付物")
    parser.add_argument("--month", required=True, help="核对月份 YYYY-MM")
    parser.add_argument("--extract-dir", required=True, type=Path, help="extract_outsourcing.py 输出目录")
    parser.add_argument("--out", required=True, type=Path, help="输出目录")
    parser.add_argument("--fee-only", action="store_true", help="仅核对加工费链路，跳过 IOM 完工单")
    parser.add_argument("--stamp", help="输出日期戳 YYYYMMDD，默认取 extracted_at 或数据时间")
    args = parser.parse_args(argv)
    validate_month(parser, args.month)
    if not args.extract_dir.exists():
        parser.error(f"取数目录不存在：{args.extract_dir}")
    data = load_extracts(args.extract_dir, fee_only=args.fee_only)
    if not data["finance"] and not data["fms"]:
        parser.error("取数目录缺少 finance/fms 数据")
    result = reconcile(args.month, data=data, fee_only=args.fee_only)
    timestamp = extract_timestamp(args.extract_dir)
    stamp = resolve_stamp(args.month, args.extract_dir, args.stamp,
                          timestamp=timestamp, data_time=_data_timestamp(result))
    result["stamp"] = stamp
    verification = result["verification"]
    verification["stamp"] = stamp
    verification["extracted_at"] = timestamp or ""
    write_outputs(args.out, result, variant="fee")
    report = Report(
        f"{deliverables.month_label(args.month)} 委外加工费核对（CG03–CG05）",
        f"{args.month} 委外外部完工入库与 FMS 804 加工费核对；"
        f"{verification['docs']} 张源单、{verification['groups']} 个分组；"
        f"财务 {verification['finance_rows']} 行、IOM {verification['iom_rows']} 行、FMS {verification['fms_rows']} 行。",
    )
    add_report_rows(report, result)
    meta, sections, notes = _fee_sections_and_meta(result, timestamp or stamp)
    book = build_workbook(result, report, stamp)
    path = args.out / deliverables.standard_xlsx(args.month, "委外加工费核对", stamp)
    save_workbook(book, path, stamp)
    reply_extra = (
        f"范围：源单 {verification['docs']} 张、分组 {verification['groups']} 个；"
        f"未计价 {verification['unpriced_rows']} 行、跨月归期 {verification['out_of_month_rows']} 行。"
    )
    deliverables.write_deliverables(
        args.out, args.month, "委外加工费核对", report, stamp=stamp,
        meta=meta, sections=sections, notes=notes, reply_extra=reply_extra,
    )
    print(path)
    print(report.headline())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
