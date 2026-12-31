#!/usr/bin/env python3
"""月底 ERP 供应链状态核对。第 1–9 项查询运行时状态，第 10 项按发货月。"""
import argparse
import csv
import datetime as dt
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from deliverables import date_stamp, month_label, write_narrative, write_reply
from reconciliation_db import connect
from reporting import Report, VERSION

TZ = dt.timezone(dt.timedelta(hours=8))
WAREHOUSES = {'WH0468': '兴平佳赏物料仓', 'WH0469': '兴平佳二物料仓',
              'WH0470': '兴平佳三物料仓', 'WH0495': '兴平佳四物料仓'}
FACTORIES = {'GC0114': '兴平佳一工厂', 'GC0115': '兴平佳二工厂',
             'GC0116': '兴平佳三工厂', 'GC0117': '兴平佳四工厂'}
STOCK_STATUS = {1: '编辑中', 2: '待出/入库', 3: '已完成', 4: '已取消', 5: '已撤销',
                6: '部分完成', 7: '待推送', 8: '推送中', 10: '推送失败', 12: '已推送',
                13: '已到货', 14: '异常完成', 15: '待审核'}
ALLOCATION_STATUS = {0: '编辑中', 1: '待审核', 2: '已审核', 3: '出库单推送失败',
                     4: '待出库', 5: '出库完成', 6: '入库单推送失败', 7: '待入库',
                     8: '调拨完成', 9: '已取消', 10: '已驳回', 11: '推送中',
                     12: '调拨失败', 13: '部分入库'}
PUSH_STATUS = {10: '待推送', 20: '推送中', 30: '已推送', 40: '推送失败', 50: '锁库不足'}
TYPE_NAMES = {1: '其他', 2: '调拨入库', 3: '奇门异动出入库', 7: '盘盈入库',
              8: '残品入库', 9: '维修入库', 10: '归还入库', 11: '无单退货入库',
              12: '盘亏出库', 13: '正品报残出库', 14: '残品报损出库', 15: '维修配件出库',
              16: '调拨出库', 17: '残品维修出库', 19: '调拨拒收入库', 20: '返厂拒收入库'}


@dataclass
class Query:
    key: str
    title: str
    profile: str
    table: str
    columns: str
    scope: str
    predicate: str
    params: dict
    status_columns: tuple
    status_map: dict
    unit: str = '单'

    @property
    def sql(self):
        return (f'SELECT /*+ MAX_EXECUTION_TIME(45000) */ {self.columns}\n'
                f'FROM {self.table} t\nWHERE ({self.scope}) AND ({self.predicate})')

    @property
    def validation_sql(self):
        group = ', '.join('t.' + c for c in self.status_columns)
        nulls = ' OR '.join('t.' + c + ' IS NULL' for c in self.status_columns)
        return (f'SELECT /*+ MAX_EXECUTION_TIME(45000) */ {group}, COUNT(*) AS scope_rows, '
                f'SUM(CASE WHEN {self.predicate} THEN 1 ELSE 0 END) AS matched_rows, '
                f'SUM(CASE WHEN {nulls} THEN 1 ELSE 0 END) AS null_status_rows '
                f'FROM {self.table} t WHERE {self.scope} GROUP BY {group}')


def build_queries(month, warehouses=WAREHOUSES, factory_codes=FACTORIES):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        raise ValueError('月份必须为 YYYY-MM，例如 2026-09')
    start = dt.datetime.strptime(month, '%Y-%m')
    end = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    params = {f'w{i}': code for i, code in enumerate(warehouses)}
    params.update({f'f{i}': code for i, code in enumerate(factory_codes)})
    params.update(month_start=str(start), month_end=str(end), goods_pattern='%1000-%')
    wh = ','.join(f'%(w{i})s' for i in range(len(warehouses)))
    factories = ','.join(f'%(f{i})s' for i in range(len(factory_codes)))
    wscope = f't.warehouse_code IN ({wh})'
    fscope = f't.factory_code IN ({factories})'
    result = []

    def add(key, title, profile, table, columns, scope, predicate, status_columns,
            status_map, unit='单'):
        result.append(Query(key, title, profile, table, columns, scope, predicate,
                            params.copy(), status_columns, status_map, unit))

    common = ('t.stock_order_code AS document_no, t.warehouse_code, t.owner_code, '
              't.status AS status_code, t.in_out_type, t.order_type, t.reason, '
              't.source_order_id, t.sku_num, t.create_time, t.create_by, '
              't.audit_time, t.confirm_time, t.push_fail_msg, t.comments')
    add('01_other_in', '其他入库', 'erp-mysql', 'erp_iom.stock_order', common,
        wscope + ' AND t.in_out_type=1 AND t.order_type IN (1,2,3,7,8,9,10,11,19,20)',
        't.status <> 3', ('status',), STOCK_STATUS)
    add('02_other_out', '其他出库', 'erp-mysql', 'erp_iom.stock_order', common,
        wscope + ' AND t.in_out_type=2 AND t.order_type IN (1,3,12,13,14,15,16,17)',
        't.status <> 3', ('status',), STOCK_STATUS)

    for direction, title in [('source', '源仓库'), ('target', '目标仓库')]:
        add('03_transfer_' + direction, '调拨单据—' + title, 'erp-mysql', 'erp_iom.allocation',
            't.allocation_order_id AS document_no, t.source_warehouse_code, '
            't.target_warehouse_code, t.source_warehouse_name, t.target_warehouse_name, '
            't.source_owner_code, t.target_owner_code, '
            't.status AS status_code, t.out_stock_order_code, t.in_stock_order_code, '
            't.allocation_apply_num, t.allocation_appro_num, t.out_num, t.in_num, '
            't.create_time, t.create_by, t.push_message, t.remark',
            f't.{direction}_warehouse_code IN ({wh}) '
            'AND t.status IN (1,2,3,4,5,6,7,8,10,11,12,13)',
            't.status <> 8', ('status',), ALLOCATION_STATUS)

    add('04_purchase_in', '采购入库', 'wms-mysql', 'wms_stock.inbound_order',
        't.inbound_order_id AS document_no, t.receipt_warehouse_code AS warehouse_code, '
        't.order_status AS status_code, t.inbound_type, t.out_delivery_order_id, '
        't.arrival_order_id, t.supplier_code, t.receive_time, t.financial_audit_time, '
        't.create_time, t.create_by, t.remark',
        f't.receipt_warehouse_code IN ({wh})', 't.order_status <> 30',
        ('order_status',), {10: '编辑中', 15: '审批中', 20: '待财审', 30: '入库完成'})
    add('05_purchase_refund', '采购退货', 'erp-mysql', 'srm_ops.refund_order',
        't.refund_id AS document_no, t.warehouse_code, t.owner_code, '
        't.refund_status AS status_code, t.supplier_code, t.goods_type, t.goods_num, '
        't.stock_order_code, t.audit_time, t.create_time, t.create_by, t.remark',
        wscope, 't.refund_status IN (20,30)', ('refund_status',),
        {10: '编辑中', 11: '待采购确认', 15: '待供应商确认', 20: '待审核',
         30: '待出库', 40: '已发货', 50: '已收货', 60: '已取消'})
    # The manager page requires a matching stock_loss_report detail in status 20/30.
    add('06_loss', '报损', 'wms-mysql', 'wms_work.loss_report_order',
        't.loss_report_id AS document_no, t.warehouse_code, t.order_status AS status_code, '
        't.goods_num, t.goods_species, t.create_time, t.create_by, t.audit_time, t.remark',
        'EXISTS (SELECT 1 FROM wms_work.stock_loss_report d '
        f'WHERE d.loss_report_id=t.loss_report_id AND d.warehouse_code IN ({wh}) '
        'AND d.loss_report_status IN (20,30))',
        't.order_status = 10', ('order_status',), {10: '待审核', 20: '已完成', 30: '已驳回'})
    add('07_defective', '报残', 'wms-mysql', 'wms_work.stock_report_disability',
        't.id AS row_id, t.order_id AS document_no, t.warehouse_code, '
        't.order_status AS status_code, t.goods_code, t.goods_num, t.unit_code, '
        't.before_warehouse_location_code, t.after_warehouse_location_code, '
        't.create_time, t.create_by, t.audit_time, t.remark',
        wscope, 't.order_status <> 20', ('order_status',),
        {10: '待审核', 20: '已完成', 30: '已取消'}, '记录')
    add('08_material', '倒冲领料', 'erp-mysql', 'mes_aps.take_material_order',
        't.take_material_order_id AS document_no, t.factory_code, t.owner_code, '
        't.emit_warehouse_code AS warehouse_code, t.take_status AS status_code, '
        't.push_status AS push_status_code, t.take_order_type, t.pick_type, '
        't.task_order_id, t.finish_job_stock_order_id, t.take_time, t.create_time, '
        't.create_by, t.retry_count, t.remark',
        fscope, 't.take_status <> 20 AND t.push_status <> 30', ('take_status', 'push_status'),
        {10: '待领料', 20: '已领料', 30: '已撤销'})
    add('09_finished_stock', '物料仓成品库存', 'wms-mysql', 'wms_work.stock',
        't.id AS row_id, t.warehouse_code, t.goods_code, t.sku_name, '
        't.warehouse_area_code, t.warehouse_location_code, t.batch_no, t.goods_type, '
        't.stock_num, t.stock_lock_num, t.stock_num-t.stock_lock_num AS available_num, '
        "CASE WHEN t.stock_num>0 THEN '有库存' WHEN t.stock_num<0 THEN '负库存' "
        "WHEN t.stock_num=0 THEN '零库存' ELSE '库存数量缺失' END AS inventory_flag, "
        't.status AS status_code, t.special_mark, t.update_time',
        wscope + ' AND t.status=1', 't.goods_code LIKE %(goods_pattern)s', ('status',),
        {1: '启用', 2: '禁用'}, '库位批次记录')
    add('10_delivery', '线下销售代客收货时间', 'erp-mysql', 'mes_order.delivery_order',
        't.delivery_order_id AS document_no, t.factory_code, t.warehouse_code, '
        't.owner_code, t.order_status AS status_code, t.receive_customer_id, '
        't.delivery_time, t.receive_date AS proxy_receive_date, t.confirm_time, '
        't.inbound_time, t.create_time, t.create_by, t.remark',
        fscope + ' AND t.delivery_time >= %(month_start)s AND t.delivery_time < %(month_end)s',
        '1=1', ('order_status',), {10: '确认中', 20: '已确认', 30: '已完成', 40: '已取消'})
    return result


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def describe_status(code, mapping):
    return mapping.get(code, '空状态待核查' if code is None else '未知状态待核查')


def enrich(row, query, warehouses, factories):
    row = dict(row)
    for column in ('warehouse_code', 'source_warehouse_code', 'target_warehouse_code'):
        if column in row:
            name_column = column.replace('_code', '_name')
            row[name_column] = warehouses.get(row[column], row.get(name_column) or '')
    if 'factory_code' in row:
        row['factory_name'] = factories.get(row['factory_code'], '')
    if 'status_code' in row:
        row['status_name'] = describe_status(row['status_code'], query.status_map)
    if 'push_status_code' in row:
        row['push_status_name'] = describe_status(row['push_status_code'], PUSH_STATUS)
    if 'order_type' in row:
        row['order_type_name'] = TYPE_NAMES.get(row['order_type'], '未知类型待核查')
    return row


def write_csv(path, rows, fields):
    with path.open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            # Prevent spreadsheet programs from interpreting text as formulas.
            writer.writerow({key: ("'" + value if isinstance(value, str)
                                   and value.startswith(('=', '+', '-', '@', '\t', '\r')) else value)
                             for key, value in row.items()})


def document_display(rows):
    """Include traceable documents in summaries without truncating the detail output."""
    columns = ('document_no', 'goods_code', 'warehouse_name', 'source_warehouse_name',
               'target_warehouse_name', 'factory_name', 'status_name', 'push_status_name',
               'create_time', 'delivery_time', 'stock_num', 'inventory_flag')
    ordered = sorted(rows, key=lambda r: r.get('status_name') in ('已取消', '已撤销', '异常完成'))
    return {'status_counts': dict(Counter(r.get('status_name', '') for r in rows)),
            'document_samples': [{k: r[k] for k in columns if k in r} for r in ordered[:5]]}


def business_result(item):
    state = item["state"]
    if state == "ERROR":
        return "取数失败"
    if state == "EXPLAIN_ONLY":
        return "未执行（仅查询计划）"
    if state not in ("OK","NEEDS_REVIEW"):
        return "未执行"
    if item["key"] == "09_finished_stock":
        note = f"正库存 {item['positive_stock_rows']}，零库存 {item['zero_stock_rows']}，负库存 {item['negative_stock_rows']}"
    elif item["key"] == "10_delivery":
        note = "仅导出时间供复核"
    elif item["rows"]:
        note = "有命中，核实单据状态"
    elif not item.get("scope_rows"):
        note = "范围内无记录"
    else:
        note = "未命中条件"
    return note + ("，缺值或未知状态待核" if state == "NEEDS_REVIEW" else "")


def example(item):
    rows = item.get("document_samples", [])
    if not rows:
        return "—"
    row = rows[0]
    return str(row.get("document_no") or row.get("goods_code") or "—")


def export_excel(manifest, directory, stamp=None):
    from openpyxl import Workbook
    from reporting import jump, style_table, title_line
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    def write_row(sheet, values):
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                # Preserve identifiers and user-entered text as literal strings.
                cell.data_type = 's'

    def format_table(sheet, header):
        sheet.freeze_panes = f'A{header + 1}'
        sheet.auto_filter.ref = f'A{header}:{get_column_letter(sheet.max_column)}{sheet.max_row}'
        for cell in sheet[header]:
            cell.fill = PatternFill('solid', fgColor='253B56')
            cell.font = Font(color='FFFFFF', bold=True)
            sheet.column_dimensions[cell.column_letter].width = min(max(len(str(cell.value)) + 4, 16), 38)

    numeric_fields = {
        'status_code', 'push_status_code', 'sku_num', 'allocation_apply_num', 'allocation_appro_num',
        'out_num', 'in_num', 'goods_num', 'goods_species', 'retry_count', 'stock_num',
        'stock_lock_num', 'available_num',
    }
    workbook = Workbook()
    overview = workbook.active
    overview.title = '核对总览'
    for row in [
        [f"月底订单状态核对 {manifest['month']}"],
        [f"技能版本：{manifest['version']}"],
        [f"运行时间：{manifest['started_at']}，第 1–9 项为运行时状态"],
        ['核对项', '业务结果', '命中记录', '去重单据', '范围记录', '空状态记录', '代表单号或商品', '查询验证'],
    ]:
        write_row(overview, row)
    for item in manifest['queries']:
        write_row(overview, [
            item['title'], business_result(item), item.get('rows'), item.get('distinct_documents'),
            item.get('scope_rows'), item.get('null_status_rows'), example(item), item['state'],
        ])
        sheet = workbook.create_sheet(item['key'][:31])
        jump(overview.cell(overview.max_row, 1), sheet.title)
        write_row(sheet, [item['title'], business_result(item), item['state']])
        path = directory / (item['key'] + '.csv')
        if item['state'] not in ('OK', 'NEEDS_REVIEW'):
            continue
        with path.open(encoding='utf-8-sig', newline='') as file:
            reader = csv.DictReader(file)
            fields = reader.fieldnames
            write_row(sheet, fields)
            count = 0
            for row in reader:
                cells = []
                for field in fields:
                    value = row[field]
                    if value and field in numeric_fields:
                        value = float(value)
                    elif value.startswith(("'=", "'+", "'-", "'@", "'\t", "'\r")):
                        value = value[1:]
                    cells.append(value if value != '' else None)
                write_row(sheet, cells)
                count += 1
            if count != item['rows']:
                raise ValueError(item['key'] + ' 工作簿明细数与汇总不一致')
        format_table(sheet, 2)
    if 'transfer_distinct_documents' in manifest:
        write_row(overview, ['调拨双向去重', '', None, manifest['transfer_distinct_documents']])
    if not manifest["queries"]:
        write_row(overview, ["查询", "取数失败" if manifest["state"] == "ERROR" else "未执行"])
    for row in (1,2,3):
        title_line(overview, row, overview.cell(row,1).value, 8, row==1)
    style_table(overview, [30,47,14,14,14,14,29,19],4,1,height=38)
    filename = 'ERP供应链单据状态核查_' + manifest['month'] + '.xlsx'
    from deliverables import save as save_book
    save_book(workbook, directory / filename, date_stamp(manifest.get('started_at'), stamp))
    return filename


def export_sql(queries, directory):
    from pymysql.converters import escape_item
    for profile in ('erp-mysql', 'wms-mysql'):
        blocks = ["SET SESSION time_zone = '+08:00';", 'START TRANSACTION READ ONLY;']
        for query in queries:
            if query.profile == profile:
                parameters = {key: escape_item(value, 'utf8mb4') for key, value in query.params.items()}
                blocks.extend(['\n-- ' + query.key + ' ' + query.title, query.sql % parameters + ';'])
        blocks.append('ROLLBACK;')
        (directory / (profile + '.sql')).write_text('\n'.join(blocks) + '\n', encoding='utf-8')


def verify_masters(connection, warehouses, factories):
    with connection.cursor() as cursor:
        codes = tuple(warehouses)
        cursor.execute('SELECT warehouse_code,warehouse_name,status,deleted '
                       'FROM oms_product.warehouse WHERE warehouse_code IN %s', (codes,))
        wh_rows = cursor.fetchall()
        cursor.execute('SELECT factory_code,factory_name,enable FROM oms_product.produce_factory '
                       'WHERE factory_code IN %s', (tuple(factories),))
        factory_rows = cursor.fetchall()
    for rows, field, expected, label in (
        (wh_rows, 'warehouse', warehouses, '仓库'),
        (factory_rows, 'factory', factories, '工厂'),
    ):
        names = {row[field + '_code']: row[field + '_name'] for row in rows}
        if (len(rows) != len(expected) or names.keys() != expected.keys()
                or any(name and names[code] != name for code, name in expected.items())):
            raise ValueError(label + '编码或名称未通过主数据校验')
    return {'warehouses': wh_rows, 'factories': factory_rows}


def run_query(connection, query, directory, warehouses, factories, explain=False):
    started = dt.datetime.now(TZ).isoformat()
    with connection.cursor() as cursor:
        cursor.execute(('EXPLAIN ' if explain else '') + query.sql, query.params)
        raw = cursor.fetchall()
        fields = [column[0] for column in cursor.description]
        if explain:
            write_json(directory / (query.key + '_plan.json'), raw)
            return {'key': query.key, 'title': query.title, 'state': 'EXPLAIN_ONLY', 'plan': raw}
        rows = [enrich(row, query, warehouses, factories) for row in raw]
        enriched_fields = list(enrich(dict.fromkeys(fields), query, warehouses, factories))
        write_csv(directory / (query.key + '.csv'), rows, enriched_fields)
        cursor.execute(query.validation_sql, query.params)
        groups = list(cursor.fetchall())
    expected = sum(int(g['matched_rows'] or 0) for g in groups)
    null_count = sum(int(g['null_status_rows'] or 0) for g in groups)
    unknown = any(g[c] is not None and g[c] not in (PUSH_STATUS if c == 'push_status' else query.status_map)
                  for g in groups for c in query.status_columns)
    for group in groups:
        for column in query.status_columns:
            group[column + '_name'] = describe_status(group[column], PUSH_STATUS if column == 'push_status' else query.status_map)
    write_json(directory / (query.key + '_validation.json'), groups)
    if len(rows) != expected:
        raise ValueError(query.key + ' 明细数量与独立分组汇总不一致')
    documents = ({str(row['document_no']) for row in rows if row['document_no'] not in (None, '')}
                 if 'document_no' in fields else None)
    info = {'key': query.key, 'title': query.title, 'state': 'NEEDS_REVIEW' if null_count or unknown else 'OK',
            'rows': len(rows), 'distinct_documents': len(documents) if documents is not None else None,
            'unit': query.unit, 'started_at': started, 'ended_at': dt.datetime.now(TZ).isoformat(),
            'scope_rows': sum(int(g['scope_rows']) for g in groups), 'null_status_rows': null_count,
            'unknown_status': unknown, 'count_verified': True}
    info.update(document_display(rows))
    if query.key == '09_finished_stock':
        stock_flags = Counter(row['inventory_flag'] for row in rows)
        info.update(positive_stock_rows=stock_flags['有库存'], zero_stock_rows=stock_flags['零库存'],
                    negative_stock_rows=stock_flags['负库存'], null_stock_rows=stock_flags['库存数量缺失'])
        if info['null_stock_rows']:
            info['state'] = 'NEEDS_REVIEW'
    if query.key == '08_material':
        info['or_filter_rows_for_reference'] = sum(int(g['scope_rows']) for g in groups
                                                  if (g['take_status'] is not None and g['take_status'] != 20)
                                                  or (g['push_status'] is not None and g['push_status'] != 30))
    return info


def transfer_document_count(manifest, directory):
    keys = {'03_transfer_source', '03_transfer_target'}
    ready = {item['key'] for item in manifest['queries'] if item['state'] in ('OK', 'NEEDS_REVIEW')}
    if not keys <= ready:
        return None
    documents = set()
    for key in keys:
        with (directory / (key + '.csv')).open(encoding='utf-8-sig', newline='') as file:
            documents.update(row['document_no'] for row in csv.DictReader(file) if row['document_no'])
    return len(documents)


def report_tab(manifest):
    if manifest.get('state') == 'SQL_ONLY':
        return '只读SQL'
    return '核对总览' if manifest.get('excel_file') else '核查汇总.md'


def build_manifest_report(manifest):
    tab = report_tab(manifest)
    report = Report(f"{manifest.get('month', '')}  月底订单状态核对",
                    "第 1–9 项按查询时点状态取数，第 10 项按发货月份导出时间供复核。"
                    "状态空值、未知编码和库存数量缺失列为待核。调拨源仓与目标仓按单号去重。")
    queries = manifest.get('queries') or []
    if not queries:
        if manifest.get('state') == 'ERROR':
            report.add('ERP供应链状态查询', '取数失败', note='取数或主数据校验失败，未取得可用结果，请检查只读连接。', detail=tab)
        elif manifest.get('state') == 'SQL_ONLY':
            report.add('ERP供应链状态查询', '未执行', note='仅生成只读 SQL，未连接数据库执行查询。', detail=tab)
        else:
            report.add('ERP供应链状态查询', '未执行', note='本次未执行查询，按说明补齐后重试。', detail=tab)
        return report
    for item in queries:
        title = item.get('title') or item.get('key', '')
        state = item.get('state')
        if state == 'ERROR':
            report.add(title, '取数失败', note='取数失败，核查该查询的取数与验证记录。', detail=tab)
            continue
        if state == 'EXPLAIN_ONLY':
            report.add(title, '未执行', note='仅验证查询计划，未提取业务数据。', detail=tab)
            continue
        if state not in ('OK', 'NEEDS_REVIEW'):
            report.add(title, '未执行', note='查询未返回可用结果。', detail=tab)
            continue
        key = item.get('key', '')
        result = business_result(item)
        rows = item.get('rows') or 0
        scope_rows = item.get('scope_rows')
        counts = f"（命中 {rows} 条，范围 {scope_rows if scope_rows is not None else '—'} 条）"
        if key == '10_delivery':
            report.add(title, '仅取数', note=result + counts, detail=tab)
            continue
        if key == '09_finished_stock':
            negative = item.get('negative_stock_rows') or 0
            null = item.get('null_stock_rows') or 0
            if not scope_rows and not rows:
                report.add(title, '无可比记录', note=result + counts, detail=tab)
            elif negative:
                report.add(title, '有差异', '负库存 / 0', negative, 0, negative, result + counts, tab)
            elif null or state == 'NEEDS_REVIEW':
                report.add(title, '待核', note=result + counts, detail=tab)
            else:
                report.add(title, '一致', note=result + counts, detail=tab)
            continue
        if state == 'NEEDS_REVIEW':
            report.add(title, '待核', note=result + counts, detail=tab)
        elif not scope_rows:
            report.add(title, '无可比记录', note=result + counts, detail=tab)
        elif rows:
            report.add(title, '待核', note=result + counts, detail=tab)
        else:
            report.add(title, '一致', note=result + counts, detail=tab)
    return report


def deliverables_report(manifest, directory, stamp=None):
    directory = Path(directory)
    report = build_manifest_report(manifest)
    tab = report_tab(manifest)
    month = manifest.get('month') or ''
    effective = date_stamp(manifest.get('started_at'), stamp)
    meta = [("账期", month_label(month)),
            ("取数范围", "第 1–9 项按运行查询时点状态，第 10 项按发货月份"),
            ("运行时间", manifest.get('started_at', ''))]
    if manifest.get('ended_at'):
        meta.append(("完成时间", manifest['ended_at']))
    meta.append(("报告日期", f"{effective[:4]}-{effective[4:6]}-{effective[6:]}"))
    sections = []
    if manifest.get('transfer_distinct_documents') is not None:
        sections.append(("调拨去重", [f"调拨源仓与目标仓合计去重 {manifest['transfer_distinct_documents']} 单。"]))
    attention = [f"- {row[0]}（{row[1]}）：{row[6] or row[2]}" for row in report.ordered()
                 if row[1] not in ("一致", "暂核一致", "无可比记录")]
    if attention:
        sections.append(("需关注项", attention))
    notes = ["查询验证 OK 表示查询成功且明细与分组计数一致；业务异常按各项状态和数量判定。",
             "第 1–9 项为运行时数据库状态；第 10 项仅导出时间供复核。",
             "本报告由技能内置脚本按核对结果自动生成。", "全程只读，未修改业务数据。"]
    if manifest.get('state') == 'SQL_ONLY':
        notes.insert(0, "本次仅生成只读 SQL，未连接数据库执行查询。")
    write_narrative(report, directory / '核对报告.md', meta=meta, sections=sections or None, notes=notes)
    write_reply(report, directory / '钉钉回复.txt', month, "月底订单状态", tab=tab)


def report(manifest, directory, stamp=None):
    for item in manifest['queries']:
        item['business_result'] = business_result(item)
    write_json(directory / 'summary.json', manifest)
    lines = [f"# ERP供应链核查（{manifest['month']}）", '',
             f"运行时间：{manifest['started_at']}；查询执行状态：{manifest['state']}。", '',
             '第 1–9 项按运行时状态查询。月份仅用于第 10 项。',
             '第10项仅导出发货与代客收货时间。', '',
             '|核查项|业务结果|命中记录|去重单据|代表单号或商品|查询验证|', '|---|---|---:|---:|---|---|']
    for item in manifest['queries']:
        lines.append(f"|{item['title']}|{business_result(item)}|{item.get('rows', '—')}|{item.get('distinct_documents') if item.get('distinct_documents') is not None else '—'}|{example(item)}|{item['state']}|")
    if 'transfer_distinct_documents' in manifest:
        lines += ['', f"调拨源仓与目标仓合计去重 {manifest['transfer_distinct_documents']} 单。"]
    if manifest.get('excel_file'):
        lines += ['', 'Excel完整明细：[' + manifest['excel_file'] + '](' + manifest['excel_file'] + ')']
    lines += ['', '## 代表单据信息', '', '每项最多展示5条，完整记录见各 CSV 明细。']
    for item in manifest['queries']:
        lines += ['', '### ' + item['title'], '', '|单据号或商品编码|仓库或工厂|状态|创建或发货时间|',
                  '|---|---|---|---|']
        for row in item.get('document_samples', []):
            location = row.get('warehouse_name') or row.get('factory_name') or (
                str(row.get('source_warehouse_name', '')) + ' → ' + str(row.get('target_warehouse_name', '')))
            lines.append('|{}|{}|{}|{}|'.format(row.get('document_no') or row.get('goods_code', ''),
                         location, row.get('inventory_flag') or row.get('status_name', ''),
                         row.get('delivery_time') or row.get('create_time', '')))
        if not item.get('document_samples'):
            lines.append(f'|—|{business_result(item)}|—|—|')
    lines += ['', 'OK 表示查询成功且明细与分组计数一致。按各项状态和数量判定业务异常。',
              '调拨源仓、目标仓的整体结果按调拨单号去重。库存情况查看 stock_num。',
              '第 1、2、7、8 项的非完成条件可命中取消或撤销等状态。',
              '状态空值、未知编码和库存数量缺失列为待复核。',
              'ERP 与 WMS 各自取得只读快照，查询时间以汇总文件为准。',
              '', f"技能版本：{manifest['version']}"]
    (directory / '核查汇总.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    deliverables_report(manifest, directory, stamp=stamp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--month', required=True, help='第10项发货月份 YYYY-MM')
    parser.add_argument('--output', required=True, type=Path, help='新输出目录，必须尚不存在')
    parser.add_argument('--warehouse', action='append', help='仓库编码，可重复，默认使用参考文档四仓')
    parser.add_argument('--factory', action='append', help='工厂编码，可重复，默认使用参考文档四厂')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--sql-only', action='store_true', help='仅生成SQL，不连接数据库')
    modes.add_argument('--explain', action='store_true', help='仅验证查询计划，不提取业务数据')
    parser.add_argument('--no-excel', action='store_true', help='跳过Excel，保留CSV和汇总')
    parser.add_argument('--stamp', help='报告日期 YYYYMMDD，默认取运行时间')
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error('--stamp 需为 YYYYMMDD')
    warehouses = dict.fromkeys(args.warehouse) if args.warehouse else WAREHOUSES
    factories = dict.fromkeys(args.factory) if args.factory else FACTORIES
    if any(not re.fullmatch(r'[A-Za-z0-9_-]+', code) for code in (*warehouses, *factories)):
        parser.error('工厂或仓库编码仅允许字母、数字、下划线和连字符')
    queries = build_queries(args.month, warehouses, factories)
    directory = args.output
    directory.mkdir(parents=True, exist_ok=False)
    export_sql(queries, directory)
    if args.sql_only:
        manifest = {'month': args.month, 'started_at': dt.datetime.now(TZ).isoformat(),
                    'state': 'SQL_ONLY', 'queries': [], 'profiles': {}, 'version': VERSION}
        deliverables_report(manifest, directory, stamp=args.stamp)
        print('已生成只读SQL：' + str(directory))
        return 0
    manifest = {'month': args.month, 'started_at': dt.datetime.now(TZ).isoformat(),
                'state': 'RUNNING', 'queries': [], 'profiles': {}, 'version': VERSION}
    connections = {}
    try:
        for profile in ('erp-mysql', 'wms-mysql'):
            try:
                connections[profile] = connect(profile, read_timeout=60)
                manifest['profiles'][profile] = {'state': 'OK', 'snapshot_started_at': dt.datetime.now(TZ).isoformat()}
            except Exception as exc:
                manifest['profiles'][profile] = safe_error(exc)
        if 'erp-mysql' not in connections:
            raise ValueError('ERP连接不可用，无法校验主数据')
        masters = verify_masters(connections['erp-mysql'], warehouses, factories)
        write_json(directory / 'master_data.json', masters)
        warehouse_names = {row['warehouse_code']: row['warehouse_name'] for row in masters['warehouses']}
        factory_names = {row['factory_code']: row['factory_name'] for row in masters['factories']}
        for query in queries:
            try:
                if query.profile not in connections:
                    raise ValueError('对应只读数据库连接不可用')
                info = run_query(connections[query.profile], query, directory, warehouse_names, factory_names, args.explain)
            except Exception as exc:
                info = {'key': query.key, 'title': query.title, **safe_error(exc)}
            manifest['queries'].append(info)
            print(query.key + ': ' + info['state'] + ' rows=' + str(info.get('rows', '—')), flush=True)
            report(manifest, directory, stamp=args.stamp)
        transfer_count = transfer_document_count(manifest, directory)
        if transfer_count is not None:
            manifest['transfer_distinct_documents'] = transfer_count
        states = {q['state'] for q in manifest['queries']}
        manifest['state'] = ('ERROR' if 'ERROR' in states else 'NEEDS_REVIEW' if 'NEEDS_REVIEW' in states
                             else 'EXPLAIN_ONLY' if args.explain else 'OK')
    except Exception as exc:
        manifest.update(safe_error(exc))
    finally:
        for connection in connections.values():
            try:
                connection.rollback()
            finally:
                connection.close()
        manifest['ended_at'] = dt.datetime.now(TZ).isoformat()
        report(manifest, directory, stamp=args.stamp)
    if not args.explain and not args.no_excel:
        try:
            manifest['excel_file'] = export_excel(manifest, directory, stamp=args.stamp)
        except Exception as exc:
            manifest['excel_error'] = safe_error(exc)
            manifest['state'] = 'ERROR'
        report(manifest, directory, stamp=args.stamp)
    print('输出目录：' + str(directory))
    return 0 if manifest['state'] in ('OK', 'EXPLAIN_ONLY') else 1


def safe_error(exc):
    # Do not log exception text: database drivers may include endpoints or SQL values.
    return {'state': 'ERROR', 'error_type': type(exc).__name__,
            'error_code': exc.args[0] if exc.args and isinstance(exc.args[0], int) else None}


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, FileExistsError, ImportError) as error:
        print(json.dumps(safe_error(error), ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
