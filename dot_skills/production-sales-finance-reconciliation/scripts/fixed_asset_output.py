"""Deterministic fixed-asset workbook, narrative and DingTalk reply."""
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import deliverables
from reporting import STATES, decimal, display, status, style_table, title_line

THRESH = Decimal('0.02')
MONEY = '#,##0.00'
VSTATE = {0: '已保存', 1: '已审核', 2: '已提交', 3: '已过账'}
HEAD_FILL = PatternFill('solid', fgColor='23566C')
DIFF_FILL = PatternFill('solid', fgColor='FCE4D6')
REPORT_WIDTHS = [26, 15, 29, 20, 20, 20, 49, 20]


def _status_key(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _num(value):
    result = decimal(value)
    return None if result is None else float(result)


def _abs_ge(value, threshold=THRESH):
    result = decimal(value)
    return result is not None and abs(result) >= threshold


def _zero(value):
    result = decimal(value)
    return result is not None and result == 0


def _first(mapping, key):
    if isinstance(mapping, dict) and mapping.get(key) not in (None, ''):
        return mapping[key]
    return None


def normalize_scope(data):
    scope = data.get('scope') or {}
    original = data.get('original') or {}
    vouchers = data.get('vouchers') or []
    ledger = original.get('ledger') or []
    voucher = vouchers[0] if vouchers and isinstance(vouchers[0], dict) else {}
    balance = ledger[0] if ledger and isinstance(ledger[0], dict) else {}
    sources = (scope, data, original)
    result = {
        'month': next((v for v in (_first(s, 'month') for s in sources if isinstance(s, dict)) if v), None),
        'fiscal_period': next((v for v in (_first(s, 'fiscal_period') for s in sources if isinstance(s, dict)) if v), None),
        'account_set': next((v for v in (_first(s, 'account_set') for s in sources if isinstance(s, dict)) if v is not None), None),
        'org_code': next((v for v in (_first(s, 'org_code') for s in sources if isinstance(s, dict)) if v is not None), None),
        'account_book_code': next((v for v in ([_first(s, 'account_book_code') for s in sources]
                                              + [_first(voucher, 'account_book_code'), _first(balance, 'account_book_code')]
                                              + [_first(voucher, 'org_code'), _first(balance, 'org_code')])
                                         if v not in (None, '')), '—'),
        'currency': next((v for v in ([_first(s, 'currency') for s in sources]
                                      + [_first(voucher, 'standard_currency_code'), _first(voucher, 'currency_code'),
                                         _first(balance, 'currency_code')])
                         if v not in (None, '')), '—'),
    }
    return result


def finance_basis_text(data, period):
    if data.get('finance_basis'):
        return data['finance_basis']
    if isinstance(period, dict) and str(period.get('close_account_status')) == '1':
        return '已结账正式期末及发生额'
    return '未结账暂核：期初＋全状态凭证推算'


def normalize_controls(rows):
    result = []
    for row in rows or []:
        item = dict(row)
        subject = str(item.get('subject_code') or '')
        if not item.get('kind'):
            item['kind'] = '累计折旧' if subject.startswith('1602.') else '原值'
        if item.get('ledger_debit') is None:
            item['ledger_debit'] = item.get('finance_debit')
        if item.get('ledger_credit') is None:
            item['ledger_credit'] = item.get('finance_credit')
        if item.get('finance_debit') is None:
            item['finance_debit'] = item.get('ledger_debit')
        if item.get('finance_credit') is None:
            item['finance_credit'] = item.get('ledger_credit')
        if item.get('rollforward_difference') is None:
            item['rollforward_difference'] = item.get('finance_rollforward_difference')
        result.append(item)
    return result


def normalize_depreciation(rows, *owner_sources):
    names = {}
    for source in owner_sources:
        for row in source or []:
            code, name = row.get('owner_code'), row.get('owner_name')
            if code not in (None, '') and name and str(code) not in names:
                names[str(code)] = name
    result = []
    for row in rows or []:
        item = dict(row)
        if not item.get('owner_name'):
            item['owner_name'] = names.get(str(item.get('owner_code') or ''), '')
        result.append(item)
    return result


def classify_vouchers(data):
    lookup = {row.get('voucher_detail_id'): row.get('business_class')
              for row in data.get('voucher_classes') or [] if row.get('business_class')}
    result = []
    for row in data.get('vouchers') or []:
        item = dict(row)
        kind = item.get('business_class') or lookup.get(item.get('voucher_detail_id'))
        if not kind:
            subject = str(item.get('subject_code') or '')
            kind = '原值' if subject.startswith('1601.') else '累计折旧' if subject.startswith('1602.') else '其他'
        item['business_class'] = kind
        result.append(item)
    return result


def _anchor(row):
    if row.get('card'):
        return row.get('card')
    joined = ' '.join(str(v) for v in (row.get('subject_code'), row.get('owner_code') or row.get('accounting_dimension')) if v)
    if joined:
        return joined
    return ' '.join(map(str, row.get('key') or row.get('cards') or ()))


def _metric(report, title, rows, keys, source, basis='业务 / 财务', temporary=False):
    a, b, diff = keys
    comparable = [r for r in rows if all(r.get(k) is not None for k in keys)]
    bad = [r for r in comparable if decimal(r[diff]) != 0]
    pending = len(rows) - len(comparable)
    state = status(len(comparable), len(bad), pending)
    if state == '一致' and temporary:
        state = '暂核一致'
    left, right = (sum((decimal(r[k]) for r in comparable), Decimal(0)) if comparable else None for k in (a, b))
    note = f'可比 {len(comparable)} 组，差异 {len(bad)} 组，待核 {pending} 组'
    if bad:
        top = max(bad, key=lambda r: abs(decimal(r[diff])))
        note += f'。最大单组差 {display(decimal(top[diff]))}，{_anchor(top)}'
    report.add(title, state, basis, left, right, left - right if comparable else None, note, source)


def build_report(data, scope, controls, depreciation_compare, vouchers, finance_basis):
    original = data.get('original') or {}
    cumulative = data.get('cumulative') or {}
    temporary = '暂核' in finance_basis
    title = f"{deliverables.month_label(scope.get('month')) or scope.get('month') or ''} 固定资产核对"
    report = deliverables_report(title, scope, finance_basis)
    for field, name, sheet in (('original', '原值', '原值_所属'), ('cumulative', '累计折旧', '累计折旧_所属')):
        rows = (data.get(field) or {}).get('owners') or []
        for label, keys in (('期初', ('business_start', 'finance_start', 'opening_difference')),
                            ('发生额', ('business_movement', 'finance_movement', 'movement_difference')),
                            ('期末', ('business_amount', 'finance_amount', 'difference'))):
            _metric(report, f'{name} · {label}', rows, keys, sheet, temporary=temporary)
    _metric(report, '当期折旧计提', depreciation_compare,
            ('business_amount', 'finance_amount', 'difference'), '当月折旧计提', '业务 / 计提凭证', temporary)
    for col, name in (('debit', '借方'), ('credit', '贷方')):
        _metric(report, f'财务发生额 · {name}', controls,
                (f'voucher_{col}', f'finance_{col}', f'{col}_difference'), '校验与口径', '凭证 / 余额表', temporary)
    warnings = original.get('issues') or []
    if warnings:
        first = warnings[0] if isinstance(warnings[0], dict) else {}
        report.add('卡片及映射待核', '待核',
                   note=f"{len(warnings)} 条提示，先查 {first.get('card_code', '')} {first.get('kind', '')}".strip(),
                   detail='校验与口径')
    if not data.get('historical_master_capture'):
        report.add('历史所属', '待核', note='按截止日前记录重建，历史所属仍需核验。', detail='校验与口径')
    issues = data.get('issues') or []
    if issues:
        issue = issues[0]
        note = issue if isinstance(issue, str) else f"{issue.get('card', '')} {issue.get('issue', '')}".strip()
        report.add('数据与范围', '待核', note=f'{len(issues)} 条提示。{note}', detail='核对总览')
    return report


def deliverables_report(title, scope, finance_basis):
    from reporting import Report
    text = (f"账套 {scope.get('account_set')}，组织 {scope.get('org_code')}，账簿 {scope.get('account_book_code')}，"
            f"期间 {scope.get('fiscal_period')}，{scope.get('currency')}。{finance_basis}。只汇总可比维度。")
    return Report(title, text)


def _voucher_status_summary(vouchers):
    counts = Counter(_status_key(row.get('voucher_status')) for row in vouchers)
    parts = [f'{VSTATE.get(key, key)}{counts[key]}' for key in (0, 1, 2, 3) if counts.get(key)]
    return '，'.join(parts) if parts else '无凭证', counts


def _business_class_summary(vouchers):
    counts = Counter(row.get('business_class') for row in vouchers if row.get('business_class'))
    return '；'.join(f'{key}{value}' for key, value in counts.items()) if counts else '无'


def _append_table(ws, heading, headers, rows, money_cols=(), status_col=None):
    row = ws.max_row + 2
    title_line(ws, row, heading, max(len(headers), 1))
    header_row = row + 1
    ws.row_dimensions[header_row].height = 30
    for col, header in enumerate(headers, 1):
        cell = ws.cell(header_row, col, header)
        cell.fill = HEAD_FILL
        cell.font = Font(name='Microsoft YaHei', size=10, color='FFFFFF', bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical='center', horizontal='center')
    for index, values in enumerate(rows, header_row + 1):
        ws.row_dimensions[index].height = 24
        for col, value in enumerate(values, 1):
            cell = ws.cell(index, col, float(value) if isinstance(value, Decimal) else value)
            if isinstance(cell.value, str):
                cell.data_type = 's'
            cell.alignment = Alignment(vertical='center', wrap_text=True)
            if col in money_cols and cell.value is not None:
                cell.number_format = MONEY
            if col == status_col and cell.value in STATES:
                background, foreground = STATES[cell.value]
                cell.fill = PatternFill('solid', fgColor=background)
                cell.font = Font(bold=True, color=foreground)
                cell.alignment = Alignment(vertical='center', horizontal='center')
    return ws.max_row


def _notes(data, scope, controls, vouchers, finance_basis):
    original = data.get('original') or {}
    notes = []
    for issue in original.get('issues') or []:
        if isinstance(issue, dict):
            notes.append(f"问题[{issue.get('kind', '问题')}] {issue.get('detail', '')}"
                         f"（{issue.get('impact', '')}，{'阻断' if issue.get('blocking') else '非阻断'}）")
        else:
            notes.append(str(issue))
    seen = set()
    for item in list(data.get('limitations') or []) + list(original.get('limitations') or []):
        if item and item not in seen:
            seen.add(item)
            notes.append(str(item))
    if '暂核' in finance_basis:
        notes.append(f'期末与发生额为暂核口径：{finance_basis}；结账后按正式字段复核。')
    else:
        notes.append(f'期末与发生额为正式口径：{finance_basis}。')
    _, counts = _voucher_status_summary(vouchers)
    posted = counts.get(3, 0)
    if posted:
        notes.append(f'本期已过账(状态3)凭证{posted}条，已过账口径已列入对照。')
    else:
        notes.append('本期无已过账(状态3)凭证，已过账口径期末≈期初，仅作对照。')
    next_values = [decimal(c.get('next_opening_difference')) for c in controls
                   if decimal(c.get('next_opening_difference')) is not None]
    if next_values:
        nonzero = sum(1 for value in next_values if value != 0)
        notes.append(f'下期期初余额已提供{len(next_values)}项，其中与期末滚动差异{nonzero}项。')
    else:
        notes.append('下期期初余额尚未生成，期末对下期期初滚动暂无法核验。')
    mold = original.get('mold_subjects') or []
    if mold:
        notes.append(f"模具原值科目{'、'.join(map(str, mold))}已单列于 original.mold_summary；"
                     '累计折旧若与其他资产共用财务科目及所属，按该财务维度整体比较。')
    for issue in data.get('issues') or []:
        notes.append(issue if isinstance(issue, str) else f"{issue.get('card', '')} {issue.get('issue', '')}".strip())
    return notes


def _overview_data(data, controls, depreciation_compare, vouchers):
    original = data.get('original') or {}
    cumulative = data.get('cumulative') or {}
    mold = set(map(str, original.get('mold_subjects') or []))
    diffs = []
    for label, rows in (('原值', original.get('owners') or []), ('累计折旧', cumulative.get('owners') or [])):
        for row in rows:
            if _abs_ge(row.get('difference')):
                note = str(row.get('status') or '')
                if str(row.get('subject_code')) in mold:
                    note += '；模具科目单列' if note else '模具科目单列'
                diffs.append((label, row.get('subject_code', ''), row.get('owner_code', ''),
                              row.get('owner_name', ''), _num(row.get('business_amount')),
                              _num(row.get('finance_amount')), _num(row.get('difference')), note))
    diffs.sort(key=lambda r: abs(r[6] or 0), reverse=True)
    dep_rows = data.get('depreciation') or []
    business_values = [decimal(r.get('recognized_amount')) for r in dep_rows
                       if decimal(r.get('recognized_amount')) is not None]
    if not business_values:
        business_values = [decimal(r.get('business_amount')) for r in depreciation_compare
                           if decimal(r.get('business_amount')) is not None]
    finance_values = [decimal(r.get('finance_amount')) for r in depreciation_compare
                      if decimal(r.get('finance_amount')) is not None]
    dep_b = sum(business_values, Decimal(0)) if business_values else None
    dep_f = sum(finance_values, Decimal(0)) if finance_values else None
    dep_d = dep_b - dep_f if None not in (dep_b, dep_f) else None
    bad_dep = [r for r in depreciation_compare if r.get('status') not in ('核平', '金额一致')]
    if bad_dep:
        top = max(bad_dep, key=lambda r: abs(decimal(r.get('difference')) or Decimal(0)))
        dep_note = (f"差异{len(bad_dep)}组，最大差异 "
                    f"{top.get('subject_code', '')}/{top.get('owner_code', '')} "
                    f"{display(decimal(top.get('difference')))}")
    else:
        dep_note = f'核对{len(depreciation_compare)}组，全部一致'
    dep_row = ['当月折旧计提', _num(dep_b), _num(dep_f), _num(dep_d),
               '存在差异' if bad_dep else '一致']
    voucher_text, counts = _voucher_status_summary(vouchers)
    ctrl_ok = all(_zero(c.get('debit_difference')) and _zero(c.get('credit_difference'))
                  for c in controls) if controls else False
    posted = counts.get(3, 0)
    next_values = [decimal(c.get('next_opening_difference')) for c in controls
                   if decimal(c.get('next_opening_difference')) is not None]
    if next_values:
        nonzero = sum(1 for value in next_values if value != 0)
        next_text = f'下期期初已提供{len(next_values)}项，滚动差异{nonzero}项'
    else:
        next_text = '尚未生成下期期初，期末对下期期初滚动暂无法核验'
    warnings = original.get('issues') or []
    kinds = Counter((i.get('kind') if isinstance(i, dict) else '提示') for i in warnings)
    warning_text = '；'.join(f'{k}{v}' for k, v in kinds.items()) if kinds else '无'
    capture = data.get('historical_master_capture')
    history_text = (f'历史主档取数时间 {capture}；' if capture else '') + \
                   f'按资产明细与截止日前有效主档重建；问题提示{len(warnings)}条（{warning_text}）'
    status_rows = [
        ['凭证借贷 vs 推算余额（%d项）' % len(controls) if controls else '凭证借贷 vs 推算余额',
         '全部勾平' if ctrl_ok else '存在差异'],
        ['凭证张数/状态', f'共{len(vouchers)}条明细：{voucher_text}'],
        ['凭证业务分类', _business_class_summary(vouchers)],
        ['已过账口径对照',
         f'本期已过账(状态3)凭证{posted}条，已过账口径已列入对照。' if posted
         else '本期无已过账(状态3)凭证，已过账口径期末≈期初'],
        ['下期期初', next_text],
        ['历史主档重建', history_text],
    ]
    return diffs, dep_row, dep_note, status_rows


def _build_workbook(report, data, scope, controls, depreciation_compare, vouchers, finance_basis, path):
    original = data.get('original') or {}
    cumulative = data.get('cumulative') or {}
    book = deliverables.workbook()
    ws = book.create_sheet('核对总览')
    report.excel(ws)
    diffs, dep_row, dep_note, status_rows = _overview_data(data, controls, depreciation_compare, vouchers)
    _append_table(ws, '主要差异定位（业务−财务，|差额|≥0.02）',
                  ['核对项', '科目', '所属编码', '所属名称', '业务值', '财务值', '差额', '说明'],
                  diffs, money_cols={5, 6, 7})
    if not diffs:
        from deliverables import text_lines
        text_lines(ws, ws.max_row + 1, ['无满足阈值的差异记录。'], 8)
    _append_table(ws, '当月折旧计提', ['核对项', '业务值', '财务值', '差额', '状态'],
                  [dep_row], money_cols={2, 3, 4})
    from deliverables import text_lines
    text_lines(ws, ws.max_row + 1, [dep_note], 8)
    _append_table(ws, '凭证与余额勾稽 / 状态', ['项目', '结果'], status_rows)
    for index, width in enumerate(REPORT_WIDTHS, 1):
        ws.column_dimensions[get_column_letter(index)].width = width

    balance = original.get('balance_summary') or []
    headers = ['科目', '业务期初', '财务期初', '期初差额', '业务期末', '财务期末', '期末差额',
               '业务净变', '财务净变', '净变差额', '期末状态']
    rows = [[r.get('subject_code', ''), _num(r.get('business_start')), _num(r.get('finance_start')),
             _num(r.get('opening_difference')), _num(r.get('business_end')), _num(r.get('finance_end')),
             _num(r.get('ending_difference')), _num(r.get('business_movement')), _num(r.get('finance_movement')),
             _num(r.get('movement_difference')), r.get('end_status', '')] for r in balance]
    page = deliverables.sheet(book, '原值_科目', headers, rows,
                              formats={i: MONEY for i in range(2, 11)}, status_col=11)
    for index, row in enumerate(balance, 2):
        if row.get('end_status') not in ('核平', '金额一致', None):
            for col in range(1, 12):
                page.cell(index, col).fill = DIFF_FILL

    owner_headers = ['科目', '所属编码', '所属名称', '业务期初', '财务期初', '期初差额', '业务期末', '财务期末',
                     '期末差额', '业务净变', '财务净变', '净变差额', '状态']

    def write_owners(sheet_name, rows_data):
        rows = [[r.get('subject_code', ''), r.get('owner_code', ''), r.get('owner_name', ''),
                 _num(r.get('business_start')), _num(r.get('finance_start')), _num(r.get('opening_difference')),
                 _num(r.get('business_amount')), _num(r.get('finance_amount')), _num(r.get('difference')),
                 _num(r.get('business_movement')), _num(r.get('finance_movement')),
                 _num(r.get('movement_difference')), r.get('status', '')] for r in rows_data]
        page = deliverables.sheet(book, sheet_name, owner_headers, rows,
                                  formats={i: MONEY for i in range(4, 13)}, status_col=13)
        for index, row in enumerate(rows_data, 2):
            if (row.get('status') not in ('核平', '金额一致', None)
                    and (row.get('difference') is None or _abs_ge(row.get('difference')))):
                for col in range(1, 14):
                    page.cell(index, col).fill = DIFF_FILL
        return page

    write_owners('原值_所属', original.get('owners') or [])

    headers = ['科目', '业务期初', '财务期初', '期初差额', '业务期末', '财务期末', '期末差额',
               '业务净变', '财务净变', '净变差额', '所属组数', '期末差异组', '净变差异组']
    rows = [[r.get('subject_code', ''), _num(r.get('business_start')), _num(r.get('finance_start')),
             _num(r.get('opening_difference')), _num(r.get('business_amount')), _num(r.get('finance_amount')),
             _num(r.get('difference')), _num(r.get('business_movement')), _num(r.get('finance_movement')),
             _num(r.get('movement_difference')), r.get('owner_groups', 0), r.get('ending_difference_groups', 0),
             r.get('period_difference_groups', 0)] for r in cumulative.get('summary') or []]
    deliverables.sheet(book, '累计折旧_科目', headers, rows,
                       formats={i: MONEY for i in range(2, 11)})

    write_owners('累计折旧_所属', cumulative.get('owners') or [])

    rows = [[r.get('subject_code', ''), r.get('owner_code', ''), r.get('owner_name', ''),
             _num(r.get('business_amount')), _num(r.get('finance_amount')), _num(r.get('difference')),
             r.get('status', '')] for r in depreciation_compare]
    page = deliverables.sheet(book, '当月折旧计提',
                              ['科目', '所属编码', '所属名称', '业务计提', '财务计提', '差额', '状态'],
                              rows, formats={4: MONEY, 5: MONEY, 6: MONEY}, status_col=7)
    for index, row in enumerate(depreciation_compare, 2):
        if (row.get('status') not in ('核平', '金额一致', None)
                and (row.get('difference') is None or _abs_ge(row.get('difference')))):
            for col in range(1, 8):
                page.cell(index, col).fill = DIFF_FILL

    headers = ['凭证号', '业务日期', '会计期间', '状态', '来源', '策略', '科目', '核算维度', '摘要',
               '借方', '贷方', '业务分类']
    rows = [[r.get('voucher_no', ''), r.get('business_date', ''), r.get('fiscal_period', ''),
             r.get('voucher_status', ''), r.get('voucher_resource', ''), r.get('strategy_name', ''),
             r.get('subject_code', ''), r.get('accounting_dimension', ''), r.get('resume') or '',
             _num(r.get('debit_standard_currency_amount')), _num(r.get('credit_standard_currency_amount')),
             r.get('business_class', '')] for r in vouchers]
    deliverables.sheet(book, '凭证明细', headers, rows, formats={10: MONEY, 11: MONEY})

    diff_rows = []
    for label, rows_data, period_label in (('原值', original.get('owners') or [], '期末'),
                                           ('累计折旧', cumulative.get('owners') or [], '期末'),
                                           ('当月折旧计提', depreciation_compare, '本期')):
        for row in rows_data:
            if _abs_ge(row.get('difference')):
                diff_rows.append([label, row.get('subject_code', ''), row.get('owner_code', ''),
                                  row.get('owner_name', ''), period_label, _num(row.get('business_amount')),
                                  _num(row.get('finance_amount')), _num(row.get('difference')),
                                  row.get('status', '')])
    deliverables.sheet(book, '差异明细',
                       ['核对项', '科目', '所属编码', '所属名称', '口径', '业务值', '财务值', '差额', '状态'],
                       diff_rows, formats={6: MONEY, 7: MONEY, 8: MONEY}, status_col=9)

    has_dimension = any(c.get('accounting_dimension') for c in controls)
    headers = ['类别', '科目'] + (['核算维度'] if has_dimension else []) + \
              ['凭证借方', '推算借方', '借方差', '凭证贷方', '推算贷方', '贷方差', '下期期初差', '滚动差']
    rows = []
    for row in controls:
        values = [row.get('kind', ''), row.get('subject_code', '')]
        if has_dimension:
            values.append(row.get('accounting_dimension', ''))
        values.extend([_num(row.get('voucher_debit')), _num(row.get('ledger_debit')),
                       _num(row.get('debit_difference')), _num(row.get('voucher_credit')),
                       _num(row.get('ledger_credit')), _num(row.get('credit_difference')),
                       _num(row.get('next_opening_difference')), _num(row.get('rollforward_difference'))])
        rows.append(values)
    money_start = 4 if has_dimension else 3
    page = deliverables.sheet(book, '校验与口径', headers, rows,
                              title=f'凭证借贷与推算余额勾稽（{len(controls)} 项）',
                              formats={i: MONEY for i in range(money_start, len(headers) + 1)})
    notes = _notes(data, scope, controls, vouchers, finance_basis)
    text_lines(page, page.max_row + 2, [f'{index}. {note}' for index, note in enumerate(notes, 1)],
               span=max(len(headers), 1))

    path.parent.mkdir(parents=True, exist_ok=True)
    deliverables.link_sheets(book, ws, report)
    deliverables.save(book, path)
    return book


def _narrative(report, data, scope, controls, depreciation_compare, vouchers, finance_basis):
    diffs, dep_row, dep_note, status_rows = _overview_data(data, controls, depreciation_compare, vouchers)
    diff_lines = ['| 核对项 | 科目 | 所属编码 | 所属名称 | 业务值 | 财务值 | 差额 | 说明 |',
                  '|---|---|---|---|---:|---:|---:|---|']
    for row in diffs:
        diff_lines.append('| ' + ' | '.join(display(value) for value in row) + ' |')
    if not diffs:
        diff_lines.append('无满足阈值的差异记录。')
    dep_lines = [f"业务计提 {display(decimal(dep_row[1]))}，财务计提 {display(decimal(dep_row[2]))}，"
                 f"差额 {display(decimal(dep_row[3]))}；{dep_note}。"]
    status_lines = [f'- {item}：{value}' for item, value in status_rows]
    note_lines = [f'- {note}' for note in _notes(data, scope, controls, vouchers, finance_basis)]
    return [('主要差异定位（业务−财务，|差额|≥0.02）', diff_lines),
            ('当月折旧计提', dep_lines),
            ('凭证与余额勾稽 / 状态', status_lines),
            ('校验与口径', note_lines)]


def render(analysis_path, out_dir=None, stamp=None):
    analysis_path = Path(analysis_path)
    data = json.loads(analysis_path.read_text(encoding='utf-8'))
    out_dir = Path(out_dir) if out_dir else analysis_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    scope = normalize_scope(data)
    period = data.get('period') or {}
    finance_basis = finance_basis_text(data, period)
    original = data.get('original') or {}
    cumulative = data.get('cumulative') or {}
    controls = normalize_controls(data.get('controls') or [])
    depreciation_compare = normalize_depreciation(data.get('depreciation_compare') or [],
                                                  original.get('owners'), cumulative.get('owners'))
    vouchers = classify_vouchers(data)
    report = build_report(data, scope, controls, depreciation_compare, vouchers, finance_basis)
    resolved_stamp = deliverables.date_stamp(data.get('queried_at'), stamp)
    xlsx = out_dir / deliverables.standard_xlsx(scope.get('month'), '固资核对', resolved_stamp)
    book = _build_workbook(report, data, scope, controls, depreciation_compare,
                           vouchers, finance_basis, xlsx)
    meta = [('月份', deliverables.month_label(scope.get('month')) or '—'),
            ('会计期间', scope.get('fiscal_period') or '—'),
            ('账套 / 组织 / 账簿',
             f"{scope.get('account_set')} / {scope.get('org_code')} / {scope.get('account_book_code')}"),
            ('币种', scope.get('currency') or '—'),
            ('取数时间', data.get('queried_at') or '—')]
    deliverables.write_deliverables(out_dir, scope.get('month'), '固资核对', report, stamp=resolved_stamp,
                                    queried_at=data.get('queried_at'), tab='核对总览', meta=meta,
                                    sections=_narrative(report, data, scope, controls,
                                                        depreciation_compare, vouchers, finance_basis))
    return {'workbook': xlsx, 'narrative': out_dir / '核对报告.md', 'reply': out_dir / '钉钉回复.txt',
            'stamp': resolved_stamp, 'sheets': [sheet.title for sheet in book.worksheets]}
