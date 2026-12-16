#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

"""
其他入库日志 vs IMC 入库数据核对工具

核对流程：
1. 按 入库仓库 + 商品编码 汇总比对数量
2. 仅对汇总有差异的组合，继续下钻到 单号 + 商品编码
3. 支持命令行输入开始/结束时间
4. 输出汇总对比与单据差异 CSV
"""

import argparse
import csv
import os
import sys
from datetime import datetime
from decimal import Decimal
from typing import Dict, Iterable, List, Sequence, Tuple

from fms_source_reconcile import close_fms_dataset, get_fms_dataset, run_reconciliation
from reconcile_scope import factory_business, group_transfer, group_warehouse

try:
    import pymysql
    from pymysql.cursors import DictCursor
except ImportError as exc:  # pragma: no cover
    raise SystemExit("缺少依赖 pymysql，请先安装后再运行。") from exc


PSI_GROUP_TYPES: List[str] = [
    "305",
    "306",
    "313",
    "315",
    "317",
    "318",
    "319",
    "337",
    "338",
    "711",
    "712",
    "713",
    "714",
    "715",
    "716",
    "717",
    "718",
    "719",
    "720",
    "721",
    "722",
    "723",
    "725",
    "737",
    "738",
    "740",
    "741",
]
ORDER_TYPES: List[str] = ["1", "2", "3", "7", "8", "9", "10", "11"]
SUMMARY_KEY = Tuple[str, str]
DETAIL_KEY = Tuple[str, str]
DESKTOP_DIR = os.path.join(os.path.expanduser("~"), "Desktop")


def parse_datetime(value: str) -> str:
    try:
        datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"非法时间格式: {value}，请使用 YYYY-MM-DD HH:MM:SS") from exc
    return value


def env_required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"缺少环境变量: {name}")
    return value


def load_dotenv(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as file_obj:
        for raw_line in file_obj:
            line = raw_line.strip().lstrip("\ufeff")
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if key and key not in os.environ:
                os.environ[key] = value


def load_known_dotenvs(script_dir: str) -> None:
    """按固定顺序尝试加载 .env，兼容 skill 目录和项目目录"""
    candidate_paths = [
        os.path.join(script_dir, ".env"),
        os.path.join(os.path.dirname(script_dir), ".env"),
        r"D:\codex\codex-file-organizer\.env",
    ]
    for path in candidate_paths:
        load_dotenv(path)

    load_dotenv(os.path.join(os.path.expanduser("~"), ".config", "db-profiles", "erp-mysql.env"))


def to_decimal(value) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def chunked(items: Sequence, size: int) -> Iterable[Sequence]:
    for index in range(0, len(items), size):
        yield items[index:index + size]


def build_pair_filter(alias_warehouse: str, alias_goods: str, pairs: Sequence[Tuple[str, str]]) -> Tuple[str, List[str]]:
    clauses: List[str] = []
    params: List[str] = []
    for warehouse_code, goods_code in pairs:
        clauses.append(f"({alias_warehouse} = %s AND {alias_goods} = %s)")
        params.extend([warehouse_code, goods_code])
    return " OR ".join(clauses), params


def fetch_left_summary(conn, start_time: str, end_time: str) -> Dict[SUMMARY_KEY, Decimal]:
    return get_fms_dataset(conn, sys.modules[__name__], "other_in", start_time, end_time).summary()

def fetch_right_summary(conn, start_time: str, end_time: str, pairs: Sequence[Tuple[str, str]] | None = None, batch_size: int = 100) -> Dict[SUMMARY_KEY, Decimal]:
    order_placeholders = ", ".join(["%s"] * len(ORDER_TYPES))
    base_sql = (
        "SELECT "
        "COALESCE(bb.warehouse_code, '') AS warehouse_code, "
        "aa.goods_code AS goods_code, "
        "SUM(aa.actual_num + aa.defective_actual_num) AS total_num "
        "FROM erp_iom.stock_order_detail aa "
        "LEFT JOIN erp_iom.stock_order bb ON aa.stock_order_code = bb.stock_order_code "
        "LEFT JOIN erp_iom.allocation cc ON bb.source_order_id = cc.allocation_order_id "
        "LEFT JOIN oms_product.warehouse w ON bb.warehouse_code = w.warehouse_code "
        "WHERE bb.order_type IN ({order_types}) "
        "AND bb.billing_time BETWEEN %s AND %s "
        "AND bb.in_out_type = '1' "
        "AND (cc.allot_type IS NULL OR cc.allot_type <> 1) "
        "AND (w.warehouse_use_type IS NULL OR w.warehouse_use_type <> 2 OR bb.warehouse_code IN ('WH0882','WH0388','WH0390','WH0237','WH0494','WH0979')) "
        f"AND ({group_warehouse('w')}) "
        f"AND ({group_transfer('bb', 'cc')}) "
        f"AND NOT (bb.order_type = '1' AND (bb.reason IN ('2','9') OR (bb.reason = '6' AND NOT {factory_business('bb.warehouse_code', 'bb.owner_code')}))) "
    ).format(order_types=order_placeholders)

    result: Dict[SUMMARY_KEY, Decimal] = {}
    with conn.cursor() as cursor:
        if not pairs:
            sql = base_sql + "GROUP BY COALESCE(bb.warehouse_code, ''), aa.goods_code"
            cursor.execute(sql, ORDER_TYPES + [start_time, end_time])
            for row in cursor.fetchall():
                key = (str(row["warehouse_code"]), str(row["goods_code"]))
                result[key] = to_decimal(row["total_num"])
            return result

        for batch in chunked(list(pairs), batch_size):
            pair_filter, pair_params = build_pair_filter("COALESCE(bb.warehouse_code, '')", "aa.goods_code", batch)
            sql = base_sql + f"AND ({pair_filter}) GROUP BY COALESCE(bb.warehouse_code, ''), aa.goods_code"
            params: List[str] = ORDER_TYPES + [start_time, end_time] + pair_params
            cursor.execute(sql, params)
            for row in cursor.fetchall():
                key = (str(row["warehouse_code"]), str(row["goods_code"]))
                result[key] = to_decimal(row["total_num"])
    return result


def build_summary_rows(left_summary: Dict[SUMMARY_KEY, Decimal], right_summary: Dict[SUMMARY_KEY, Decimal]) -> Tuple[List[Dict[str, str]], List[Tuple[str, str]]]:
    rows: List[Dict[str, str]] = []
    diff_pairs: List[Tuple[str, str]] = []
    all_keys = sorted(set(left_summary.keys()) | set(right_summary.keys()))
    for warehouse_code, goods_code in all_keys:
        left_value = left_summary.get((warehouse_code, goods_code), Decimal("0"))
        right_value = right_summary.get((warehouse_code, goods_code), Decimal("0"))
        diff = left_value - right_value
        rows.append(
            {
                "warehouse_code": warehouse_code,
                "goods_code": goods_code,
                "fms_cost_num": str(left_value),
                "erp_iom_num": str(right_value),
                "diff_num": str(diff),
                "message": "一致" if diff == 0 else "数量不一致",
            }
        )
        if diff != 0:
            diff_pairs.append((warehouse_code, goods_code))
    return rows, diff_pairs


def fetch_left_detail(conn, start_time: str, end_time: str, pairs: Sequence[Tuple[str, str]], batch_size: int) -> Dict[DETAIL_KEY, Decimal]:
    return get_fms_dataset(conn, sys.modules[__name__], "other_in", start_time, end_time).detail(pairs)

def iom_detail_sql(by_warehouse=False):
    """两种核对模式共用单据范围。逐仓模式保留空数量。"""
    expr = (
        "aa.actual_num + aa.defective_actual_num"
    )
    dimensions = ""
    quantity = f"SUM({expr})"
    if by_warehouse:
        dimensions = "COALESCE(bb.warehouse_code,'') AS warehouse_code, 'in' AS direction, "
        quantity = f"CASE WHEN COUNT({expr})<COUNT(*) THEN NULL ELSE SUM({expr}) END"
    order_placeholders = ", ".join(["%s"] * len(ORDER_TYPES))
    base_sql = (
        "SELECT "
        "aa.stock_order_code AS business_code, "
        "aa.goods_code AS goods_code, "
        + dimensions
        + f"{quantity} AS total_num "
        "FROM erp_iom.stock_order_detail aa "
        "LEFT JOIN erp_iom.stock_order bb ON aa.stock_order_code = bb.stock_order_code "
        "LEFT JOIN erp_iom.allocation cc ON bb.source_order_id = cc.allocation_order_id "
        "LEFT JOIN oms_product.warehouse w ON bb.warehouse_code = w.warehouse_code "
        "WHERE bb.order_type IN ({order_types}) "
        "AND bb.billing_time BETWEEN %s AND %s "
        "AND bb.in_out_type = '1' "
        "AND (cc.allot_type IS NULL OR cc.allot_type <> 1) "
        "AND (w.warehouse_use_type IS NULL OR w.warehouse_use_type <> 2 OR bb.warehouse_code IN ('WH0882','WH0388','WH0390','WH0237','WH0494','WH0979')) "
        f"AND ({group_warehouse('w')}) "
        f"AND ({group_transfer('bb', 'cc')}) "
        f"AND NOT (bb.order_type = '1' AND (bb.reason IN ('2','9') OR (bb.reason = '6' AND NOT {factory_business('bb.warehouse_code', 'bb.owner_code')}))) "
    ).format(order_types=order_placeholders)
    return base_sql


def fetch_right_detail(conn, start_time: str, end_time: str, pairs: Sequence[Tuple[str, str]], batch_size: int) -> Dict[DETAIL_KEY, Decimal]:
    base_sql = iom_detail_sql()
    result: Dict[DETAIL_KEY, Decimal] = {}
    with conn.cursor() as cursor:
        for batch in chunked(list(pairs), batch_size):
            pair_filter, pair_params = build_pair_filter("COALESCE(bb.warehouse_code, '')", "aa.goods_code", batch)
            sql = base_sql + f"AND ({pair_filter}) GROUP BY aa.stock_order_code, aa.goods_code"
            params: List[str] = ORDER_TYPES + [start_time, end_time] + pair_params
            cursor.execute(sql, params)
            for row in cursor.fetchall():
                key = (str(row["business_code"]), str(row["goods_code"]))
                result[key] = to_decimal(row["total_num"])
    return result


def fetch_iom_order_meta(conn, business_codes: Sequence[str]) -> Dict[str, Dict[str, str]]:
    """查询 IOM 单据主信息，用于补充失败原因"""
    if not business_codes:
        return {}

    result: Dict[str, Dict[str, str]] = {}
    with conn.cursor() as cursor:
        for batch in chunked(list(business_codes), 200):
            placeholders = ", ".join(["%s"] * len(batch))
            sql = (
                "SELECT "
                "bb.stock_order_code, "
                "bb.in_out_type, "
                "bb.order_type, "
                "bb.reason, "
                "bb.owner_code, "
                "bb.warehouse_code, "
                "bb.billing_time, "
                "COALESCE(cc.allot_type, '') AS allot_type, "
                "COALESCE(w.warehouse_use_type, '') AS warehouse_use_type, "
                "COALESCE(w.warehouse_name, '') AS warehouse_name, "
                "CASE WHEN EXISTS ("
                "  SELECT 1 FROM oms_product.produce_factory_warehouse pfw"
                "  WHERE pfw.warehouse_code = bb.warehouse_code"
                ") THEN 1 ELSE 0 END AS factory_bound, "
                "CASE WHEN bb.owner_code IN ("
                "  SELECT fo.code FROM oms_business.owner fo WHERE fo.name = '耗材'"
                ") THEN 1 ELSE 0 END AS consumable_owner "
                "FROM erp_iom.stock_order bb "
                "LEFT JOIN erp_iom.allocation cc ON bb.source_order_id = cc.allocation_order_id "
                "LEFT JOIN oms_product.warehouse w ON bb.warehouse_code = w.warehouse_code "
                f"WHERE bb.stock_order_code IN ({placeholders})"
            )
            cursor.execute(sql, list(batch))
            for row in cursor.fetchall():
                use_type = str(row["warehouse_use_type"] or "")
                is_factory = (
                    (row["factory_bound"] == 1 and (use_type == "5" or row["consumable_owner"] == 1))
                    or "生产委外仓" in str(row["warehouse_name"] or "")
                )
                result[str(row["stock_order_code"])] = {
                    "in_out_type": str(row["in_out_type"] if row["in_out_type"] is not None else ""),
                    "order_type": str(row["order_type"] if row["order_type"] is not None else ""),
                    "reason": str(row["reason"] if row["reason"] is not None else ""),
                    "owner_code": str(row["owner_code"] or ""),
                    "warehouse_code": str(row["warehouse_code"] or ""),
                    "billing_time": str(row["billing_time"] or ""),
                    "allot_type": str(row["allot_type"] or ""),
                    "warehouse_use_type": use_type,
                    "is_factory": is_factory,
                }
    return result


def describe_other_in_failure(
    business_code: str,
    left_value: Decimal,
    right_value: Decimal,
    iom_order_meta: Dict[str, Dict[str, str]],
    start_time: str,
    end_time: str,
) -> str:
    """生成其他入库核对的业务化失败原因"""
    if left_value != 0 and right_value == 0:
        meta = iom_order_meta.get(business_code)
        if not meta:
            return "FMS有，IOM无此单号"

        reasons: List[str] = []
        billing_time = meta.get("billing_time", "")
        warehouse_code = meta.get("warehouse_code", "")
        warehouse_use_type = meta.get("warehouse_use_type", "")
        allot_type = meta.get("allot_type", "")
        in_out_type = meta.get("in_out_type", "")
        order_type = meta.get("order_type", "")
        reason = meta.get("reason", "")

        if billing_time and not (start_time <= billing_time <= end_time):
            reasons.append(f"billing_time={billing_time} 未命中当前时间范围")
        if allot_type == "1":
            reasons.append("命中仓内调拨过滤")
        if warehouse_use_type == "2" and warehouse_code not in {"WH0882", "WH0388", "WH0390", "WH0237", "WH0494", "WH0979"}:
            reasons.append(f"warehouse_code={warehouse_code} 命中代发仓过滤")
        if order_type == "1" and reason in {"2", "9"}:
            reasons.append(f"order_type={order_type}, reason={reason} 属于采购入库核对范围")
        if order_type == "1" and reason == "6" and not meta.get("is_factory"):
            reasons.append(f"order_type={order_type}, reason={reason} 且仓库非工厂业务，归采购入库核对")
        if not (in_out_type == "1" and order_type in ORDER_TYPES):
            reasons.append(f"in_out_type={in_out_type}, order_type={order_type} 未命中其他入库核对范围")

        if reasons:
            return "；".join(reasons)
        return "FMS有，IOM无"

    if left_value == 0 and right_value != 0:
        return "IOM有，FMS无"

    return "FMS与IOM数量不一致"


def build_detail_rows(
    left_detail: Dict[DETAIL_KEY, Decimal],
    right_detail: Dict[DETAIL_KEY, Decimal],
    iom_order_meta: Dict[str, Dict[str, str]],
    start_time: str,
    end_time: str,
) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    all_keys = sorted(set(left_detail.keys()) | set(right_detail.keys()))
    for business_code, goods_code in all_keys:
        left_value = left_detail.get((business_code, goods_code), Decimal("0"))
        right_value = right_detail.get((business_code, goods_code), Decimal("0"))
        diff = left_value - right_value
        if diff == 0:
            continue
        failure_reason = describe_other_in_failure(
            business_code=business_code,
            left_value=left_value,
            right_value=right_value,
            iom_order_meta=iom_order_meta,
            start_time=start_time,
            end_time=end_time,
        )
        rows.append(
            {
                "business_code": business_code,
                "goods_code": goods_code,
                "fms_cost_num": str(left_value),
                "erp_iom_num": str(right_value),
                "diff_num": str(diff),
                "message": "单据数量不一致",
                "failure_reason": failure_reason,
            }
        )
    return rows


def write_csv(path: str, rows: List[Dict[str, str]], fieldnames: List[str]) -> None:
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as file_obj:
        writer = csv.DictWriter(file_obj, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="其他入库 vs IMC 核对工具")
    parser.add_argument("--start-time", required=True, type=parse_datetime, help="开始时间，格式 YYYY-MM-DD HH:MM:SS")
    parser.add_argument("--end-time", required=True, type=parse_datetime, help="结束时间，格式 YYYY-MM-DD HH:MM:SS")
    parser.add_argument("--summary-output", default=os.path.join(DESKTOP_DIR, "other_in_stock_summary.csv"), help="汇总对比输出文件")
    parser.add_argument("--detail-output", default=os.path.join(DESKTOP_DIR, "other_in_stock_detail.csv"), help="单据差异输出文件")
    parser.add_argument("--source-audit-output", help="跨来源重复与冲突明细文件")
    parser.add_argument("--batch-size", type=int, default=100, help="差异组合分批查询大小")
    return parser.parse_args()


def main() -> None:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    load_known_dotenvs(script_dir)
    args = parse_args()

    host = env_required("DB_HOST")
    port = int(os.getenv("DB_PORT", "3306"))
    user = env_required("DB_USER")
    password = env_required("DB_PASSWORD")
    database = os.getenv("DB_NAME", "").strip()

    conn_kwargs = {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "read_timeout": 600,
        "write_timeout": 600,
    }
    if database:
        conn_kwargs["database"] = database

    conn = pymysql.connect(**conn_kwargs)
    try:
        run_reconciliation(sys.modules[__name__], conn, args, "other_in")
    finally:
        close_fms_dataset(conn)
        conn.close()


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    main()













