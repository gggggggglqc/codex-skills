"""Deterministic amortization workbook, narrative and DingTalk reply."""
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import deliverables
from reporting import STATES, decimal, display, style_table, title_line

MONEY = '#,##0.00'
ZERO = Decimal(0)
CENT_TOLERANCE = Decimal('0.005')
HEAD_FILL = PatternFill('solid', fgColor='23566C')
HEAD_FONT = Font(name='Microsoft YaHei', size=10, color='FFFFFF', bold=True)
THIN = None
STATE = {0: '未开始', 1: '已完成', 2: '进行中', 3: '异常完成'}
VSTATE = {0: '已保存', 1: '已审核', 2: '已提交', 3: '已过账'}
DSTATE = {0: '待摊（状态0）', 1: '成功（状态1）', 3: '异常完成（状态3）'}
DSTATE_DESC = {0: '本月摊销任务尚未执行，待生成凭证', 1: '已生成凭证并与卡片一致',
               3: '卡片状态为异常完成，明细不参与核对'}
MODE_LABEL = {'patent': '专利双项', 'net_balance': '土地净额', 'prior_basis': '建卡基数'}


def _d(value):
    result = decimal(value)
    return ZERO if result is None else result


def _num(value):
    result = decimal(value)
    return None if result is None else float(result)


def _status_key(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def canonical_dimension(value):
    dimensions = {}
    for part in str(value or '').split(','):
        if not part.strip():
            continue
        kind, separator, code = part.strip().partition('_&_')
        if not separator or not kind or not code or kind in dimensions:
            return None
        dimensions[kind] = code
    return ','.join(f'{kind}_&_{dimensions[kind]}' for kind in sorted(dimensions))


def dimension_label(value, departments, auxiliary):
    parts = []
    for part in str(value or '').split(','):
        if not part.strip():
            continue
        kind, separator, code = part.strip().partition('_&_')
        if not separator or not kind or not code:
            continue
        names = departments if kind == '2' else auxiliary
        parts.append(names.get(code, code))
    return '；'.join(parts) or '无维度'


def cards_label(cards):
    items = sorted(str(card) for card in cards or [] if card not in (None, ''))
    if not items:
        return '无'
    if len(items) == 1:
        return items[0]
    prefixes, suffixes = [], []
    for item in items:
        prefix = item.rstrip('0123456789')
        prefixes.append(prefix)
        suffixes.append(item[len(prefix):])
    if (len(set(prefixes)) == 1 and all(s.isdigit() and len(s) == len(suffixes[0]) for s in suffixes)):
        values = [int(s) for s in suffixes]
        if values == list(range(values[0], values[0] + len(values))):
            return f'{items[0]}—{values[-1]}'
    return ','.join(items)


def _source_rows(source, name):
    results = source.get('results') or {}
    rows = results.get(name) or []
    return rows if isinstance(rows, list) else []


def _voucher_counts(data, vouchers):
    counts = Counter(_status_key(v.get('voucher_status')) for v in vouchers)
    if not counts and data.get('voucher_status_counts'):
        for key, value in data['voucher_status_counts'].items():
            counts[_status_key(key)] = value
    return counts


def _voucher_status_text(counts):
    parts = [f'{VSTATE.get(key, key)}{counts[key]}行' for key in (0, 1, 2, 3) if counts.get(key)]
    return '、'.join(parts) if parts else '无凭证行'


def _state_label(statuses, temporary):
    statuses = [s for s in statuses if s]
    if statuses and all(s == '一致' for s in statuses):
        return '暂核一致' if temporary else '一致'
    if any(s == '差异' for s in statuses):
        return '有差异'
    if any(s == '待核验' for s in statuses):
        return '待核'
    return statuses[0] if statuses else '无可比记录'


def _result_label(status_value):
    if status_value in ('一致', '暂核一致'):
        return '一致'
    if status_value == '待核验':
        return '待核'
    return '差异'


def _report_metric(report, title, rows, keys, source, basis='业务 / 财务', temporary=False):
    a, b, diff = keys
    comparable = [r for r in rows if all(r.get(k) is not None for k in keys)]
    bad = [r for r in comparable if abs(decimal(r[diff])) >= CENT_TOLERANCE]
    pending = len(rows) - len(comparable)
    from reporting import status as row_status
    state = row_status(len(comparable), len(bad), pending)
    if state == '一致' and temporary:
        state = '暂核一致'
    left = sum((decimal(r[a]) for r in comparable), ZERO) if comparable else None
    right = sum((decimal(r[b]) for r in comparable), ZERO) if comparable else None
    note = f'可比 {len(comparable)} 组，差异 {len(bad)} 组，待核 {pending} 组'
    if bad:
        top = max(bad, key=lambda r: abs(decimal(r[diff])))
        anchor = top.get('card') or ' '.join(
            str(v) for v in (top.get('subject_code'), top.get('owner_code') or top.get('accounting_dimension'))
            if v) or ' '.join(map(str, top.get('key') or top.get('cards') or ()))
        note += f'。最大单组差 {display(decimal(top[diff]))}，{anchor}'
    report.add(title, state, basis, left, right, left - right if comparable else None, note, source)


def build_report(data, scope, finance_basis):
    from reporting import Report
    temporary = '暂核' in finance_basis
    month = scope.get('month') or data.get('scope', {}).get('month')
    title = f"{deliverables.month_label(month) or month or ''} 摊销核对"
    text = (f"账套 {scope.get('account_set')}，组织 {scope.get('org_code')}，"
            f"账簿 {scope.get('account_book_code')}，期间 {scope.get('fiscal_period')}，"
            f"{scope.get('currency')}。{finance_basis}。只汇总可比维度。")
    report = Report(title, text)
    ordinary = data.get('ordinary') or []
    voucher_checks = data.get('voucher_checks') or []
    special = data.get('special') or []
    _report_metric(report, '普通摊销期末', ordinary, ('business', 'finance', 'difference'),
                   '摊销明细', temporary=temporary)
    _report_metric(report, '摊销凭证', voucher_checks, ('expected', 'voucher_amount', 'difference'),
                   '凭证核对', '应摊 / 凭证', temporary)
    for mode in sorted({row.get('mode') for row in special}):
        rows = [row for row in special if row.get('mode') == mode]
        if mode == 'patent':
            for col, name in (('gross', '专利原值'), ('amortized', '专利累计摊销')):
                _report_metric(report, name, rows,
                               (col + '_card', col + '_finance', col + '_difference'),
                               '专利及土地', temporary=temporary)
        else:
            label = '特殊卡片净额' if mode == 'net_balance' else f'特殊卡片净额 · {mode}'
            _report_metric(report, label, rows, ('card_balance', 'finance_net', 'difference'),
                           '专利及土地', temporary=temporary)
    if data.get('unmatched_special_finance'):
        report.add('特殊科目', '待核',
                   note=f"{len(data['unmatched_special_finance'])} 组财务余额未匹配卡片",
                   detail='专利及土地')
    if data.get('issues'):
        issue = data['issues'][0]
        note = issue if isinstance(issue, str) else f"{issue.get('card', '')} {issue.get('issue', '')}".strip()
        report.add('数据与范围', '待核', note=f"{len(data['issues'])} 条提示。{note}", detail='核对总览')
    return report


def _append_table(ws, heading, headers, rows, money_cols=(), status_col=None):
    row = ws.max_row + 2
    title_line(ws, row, heading, max(len(headers), 1))
    header_row = row + 1
    ws.row_dimensions[header_row].height = 30
    for col, header in enumerate(headers, 1):
        cell = ws.cell(header_row, col, header)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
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
    return header_row


def _detail_sheet(book, name, title, note, headers, rows, formats=None, widths=None, status_col=None):
    ws = book.create_sheet(name)
    title_line(ws, 1, title, len(headers))
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(headers))
    cell = ws.cell(2, 1, note)
    cell.data_type = 's'
    cell.font = Font(name='Microsoft YaHei', size=10, color='44546A')
    cell.alignment = Alignment(vertical='center', wrap_text=True)
    ws.row_dimensions[2].height = 34
    for col, header in enumerate(headers, 1):
        ws.cell(4, col, header)
    for index, values in enumerate(rows, 5):
        for col, value in enumerate(values, 1):
            ws.cell(index, col, float(value) if isinstance(value, Decimal) else value)
    style_table(ws, widths or deliverables.auto_widths(headers, rows), 4, 0, formats, status_col, 24)
    return ws


def _write_header(ws, row, headers):
    ws.row_dimensions[row].height = 30
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row, col, header)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(wrap_text=True, vertical='center', horizontal='center')


def _write_rows(ws, start, rows):
    for index, values in enumerate(rows, start):
        for col, value in enumerate(values, 1):
            cell = ws.cell(index, col, float(value) if isinstance(value, Decimal) else value)
            if isinstance(cell.value, str):
                cell.data_type = 's'
            cell.alignment = Alignment(vertical='center', wrap_text=True)
    return start + len(rows)


def _summary(data, source, fiscal, finance_basis):
    cards = data.get('cards') or []
    included = [c for c in cards if c.get('included')]
    cat = Counter(c.get('category') for c in cards)
    ordinary = data.get('ordinary') or []
    special = data.get('special') or []
    patents = [s for s in special if s.get('mode') == 'patent']
    non_patent = [s for s in special if s.get('mode') != 'patent']
    diffs = [r for r in ordinary if r.get('status') != '一致']
    special_diffs = [s for s in special if s.get('status') != '一致']
    voucher_checks = data.get('voucher_checks') or []
    vouchers = data.get('vouchers') or []
    vids = {str(v.get('voucher_id')) for v in vouchers if v.get('voucher_id') is not None}
    vcounts = _voucher_counts(data, vouchers)
    details = _source_rows(source, 'details')
    rules = _source_rows(source, 'rules')
    configs = _source_rows(source, 'configs')
    source_cards = _source_rows(source, 'cards')
    det = [d for d in details if d.get('fiscal_period') == fiscal]
    dstat = Counter(d.get('amortize_status') for d in det)
    dsum = defaultdict(lambda: ZERO)
    for row in det:
        dsum[row.get('amortize_status')] += _d(row.get('amortize_amount'))
    biz_total = sum((_d(r.get('business')) for r in ordinary), ZERO)
    fin_total = sum((_d(r.get('finance')) for r in ordinary), ZERO)
    patents_gross = sum((_d(p.get('gross_card')) for p in patents), ZERO)
    patents_gross_finance = sum((_d(p.get('gross_finance')) for p in patents), ZERO)
    patents_amortized = sum((_d(p.get('amortized_card')) for p in patents), ZERO)
    patents_amortized_finance = sum((_d(p.get('amortized_finance')) for p in patents), ZERO)
    vc_expected = sum((_d(v.get('expected')) for v in voucher_checks), ZERO)
    vc_amount = sum((_d(v.get('voucher_amount')) for v in voucher_checks), ZERO)
    vc_diffs = [v for v in voucher_checks if v.get('status') != '一致']
    posted = [r for r in ordinary if r.get('posted_difference') is not None
              and abs(decimal(r.get('posted_difference'))) >= CENT_TOLERANCE]
    posted_total = sum((decimal(r.get('posted_difference')) for r in posted), ZERO)
    vmap = {}
    for check in voucher_checks:
        for vid in check.get('voucher_ids') or []:
            vmap[str(vid)] = (check.get('card', ''), check.get('status', ''))
    dim_to_cards = {}
    for row in ordinary:
        if not row.get('cards'):
            continue
        key = row.get('key') or []
        if len(key) < 2:
            continue
        dim = canonical_dimension(key[1])
        if dim is not None:
            dim_to_cards[(key[0], dim)] = row['cards']

    def row_match(voucher):
        vid = str(voucher.get('voucher_id'))
        if vid in vmap:
            return vmap[vid]
        dim = canonical_dimension(voucher.get('accounting_dimension'))
        if dim is not None:
            cards = dim_to_cards.get((voucher.get('subject_code'), dim))
            if cards:
                return ','.join(cards), '一致'
        return '', '待核'

    non_check = [v for v in vouchers if str(v.get('voucher_id')) not in vmap]
    matched_other = [v for v in non_check if row_match(v)[1] == '一致']
    issues = data.get('issues') or []
    placeholder = sum(1 for c in configs
                      if c.get('wait_share_accounting_dimension_source') == 1
                      and '2_&_' in str(c.get('wait_share_accounting_dimension') or ''))
    source_one = sum(1 for c in configs if c.get('wait_share_accounting_dimension_source') == 1)
    return dict(cards=cards, included=included, cat=cat, ordinary=ordinary, special=special,
                patents=patents, non_patent=non_patent, diffs=diffs, special_diffs=special_diffs,
                voucher_checks=voucher_checks, vouchers=vouchers, vids=vids, vcounts=vcounts,
                details=details, rules=rules, configs=configs, source_cards=source_cards,
                det=det, dstat=dstat, dsum=dsum,
                biz_total=biz_total, fin_total=fin_total,
                patents_gross=patents_gross, patents_gross_finance=patents_gross_finance,
                patents_amortized=patents_amortized,
                patents_amortized_finance=patents_amortized_finance,
                vc_expected=vc_expected, vc_amount=vc_amount, vc_diffs=vc_diffs,
                posted=posted, posted_total=posted_total, row_match=row_match,
                non_check=non_check, matched_other=matched_other, issues=issues,
                placeholder=placeholder, source_one=source_one)


def _overview_rows(summary, fiscal, finance_basis, period, scope, departments, auxiliary):
    temporary = '暂核' in finance_basis
    cards, included, cat = summary['cards'], summary['included'], summary['cat']
    ordinary, special = summary['ordinary'], summary['special']
    patents, non_patent = summary['patents'], summary['non_patent']
    diffs, special_diffs = summary['diffs'], summary['special_diffs']
    included_states = Counter(c.get('card_status') for c in included)
    included_text = '、'.join(f'{STATE.get(k, k)}{included_states[k]}'
                             for k in sorted(included_states, key=lambda v: (v is None, v)))
    excluded = []
    for name in ('已关闭排除', '异常完成排除', '期后业务排除'):
        if cat.get(name):
            excluded.append(f'{name}{cat[name]}')
    unknown = [(k, v) for k, v in cat.items() if k not in ('纳入', '已关闭排除', '异常完成排除', '期后业务排除')]
    excluded.extend(f'{k}{v}' for k, v in unknown)
    exclude_text = '、'.join(excluded) if excluded else '无'
    mode_counts = Counter(s.get('mode') for s in special)
    group_parts = [f'普通{len(ordinary)}组']
    for mode in sorted(mode_counts):
        group_parts.append(f"{MODE_LABEL.get(mode, mode)}{mode_counts[mode]}组")
    ordinary_ok = sum(1 for r in ordinary if r.get('status') == '一致')
    special_ok = sum(1 for r in special if r.get('status') == '一致')
    vc_bad = sum(1 for v in summary['voucher_checks'] if v.get('status') != '一致')
    issues = summary['issues']
    issue_text = '无' if not issues else f'{len(issues)}条：{issues[0] if isinstance(issues[0], str) else issues[0].get("issue", "")}'
    if temporary:
        fin_note = '元；期初＋本期全部现存凭证'
    else:
        fin_note = '元；正式期末余额'
    overview = [
        ('卡片全量', len(cards), f"明细计划{len(summary['details'])}条；策略{len(summary['rules'])}个"),
        ('纳入核对卡片', len(included),
         f'{included_text or "无"}；排除：{exclude_text}'),
        ('核对组数', len(ordinary) + len(special), '、'.join(group_parts)),
        ('一致组数', ordinary_ok + special_ok,
         f'普通{ordinary_ok}组、特殊{special_ok}组；判定口径：{finance_basis}'),
        ('差异组数', len(diffs) + len(special_diffs),
         f'普通{len(diffs)}组、特殊{len(special_diffs)}组，明细见「摊销明细」和「专利及土地」'),
        ('普通卡片未摊销合计', float(summary['biz_total']),
         f"元；卡片待摊销总额－截至{fiscal}成功摊销"),
        ('普通卡片财务暂核余额合计', float(summary['fin_total']), fin_note),
        ('普通卡片净差异', float(summary['biz_total'] - summary['fin_total']), '元'),
        ('本期成功摊销凭证核对', len(summary['voucher_checks']), f'差异{vc_bad}条'),
        ('数据与范围提示', len(issues), issue_text),
    ]
    ordinary_state = _state_label([r.get('status') for r in ordinary], temporary)
    brief = [('普通摊销余额', f'{len(ordinary)}组', float(summary['biz_total']),
              float(summary['fin_total']), float(summary['biz_total'] - summary['fin_total']),
              ordinary_state,
              f"差异{len(diffs)}组；其他凭证行{len(summary['non_check'])}条"
              f"（匹配{len(summary['matched_other'])}条、待核{len(summary['non_check']) - len(summary['matched_other'])}条）")]
    if patents:
        patent_cards = [card for row in patents for card in row.get('cards') or []]
        patent_state = _state_label([row.get('status') for row in patents], temporary)
        gross_subjects = sorted({row.get('gross_key', ['', ''])[0] for row in patents if row.get('gross_key')})
        acc_subjects = sorted({row.get('accumulated_key', ['', ''])[0] for row in patents if row.get('accumulated_key')})
        brief.append(('专利原值', cards_label(patent_cards),
                      float(summary['patents_gross']), float(summary['patents_gross_finance']),
                      float(summary['patents_gross'] - summary['patents_gross_finance']), patent_state,
                      f'{"、".join(gross_subjects) or "未提供科目"}借方净额'))
        brief.append(('专利累计摊销', cards_label(patent_cards),
                      float(summary['patents_amortized']), float(summary['patents_amortized_finance']),
                      float(summary['patents_amortized'] - summary['patents_amortized_finance']), patent_state,
                      f'{"、".join(acc_subjects) or "未提供科目"}贷方净额'))
    for land in non_patent:
        key = land.get('gross_key') or ['', '']
        mode = land.get('mode')
        label = '土地净额' if mode == 'net_balance' else ('建卡基数' if mode == 'prior_basis' else f'{mode}净额')
        dim_text = dimension_label(key[1] if len(key) > 1 else '', departments, auxiliary)
        card_text = f'{cards_label(land.get("cards"))}／{dim_text}'
        if land.get('gross_finance') is not None or land.get('amortized_finance') is not None:
            note = (f'原值{display(decimal(land.get("gross_finance")))}'
                    f'－累计摊销{display(decimal(land.get("amortized_finance")))}'
                    f'＝净额{display(decimal(land.get("finance_net")))}')
        else:
            note = f'财务净额{display(decimal(land.get("finance_net")))}'
        brief.append((label, card_text, float(_d(land.get('card_balance'))),
                      float(_d(land.get('finance_net'))), float(_d(land.get('difference'))),
                      _state_label([land.get('status')], temporary), note))
    voucher_state = _state_label([v.get('status') for v in summary['voucher_checks']], temporary)
    voucher_note = (f'逐条与{fiscal}成功摊销明细金额及维度相符' if not summary['vc_diffs']
                    else f"差异{len(summary['vc_diffs'])}条")
    brief.append(('本期摊销凭证', f"{len(summary['voucher_checks'])}条",
                  float(summary['vc_expected']), float(summary['vc_amount']),
                  float(summary['vc_expected'] - summary['vc_amount']), voucher_state, voucher_note))
    diff_rows = []
    for row in diffs:
        key = row.get('key') or ['', '']
        diff_rows.append([key[0], row.get('dimension_name', ''),
                          ','.join(row.get('cards') or []) or '无',
                          _num(row.get('business')), _num(row.get('finance')),
                          _num(row.get('difference')), row.get('status', '')])
    for row in special_diffs:
        key = row.get('gross_key') or ['', '']
        dim_text = dimension_label(key[1] if len(key) > 1 else '', departments, auxiliary)
        cards_text = ','.join(row.get('cards') or []) or '无'
        if row.get('mode') == 'patent':
            diff_rows.append([key[0], dim_text, cards_text, _num(row.get('gross_card')),
                              _num(row.get('gross_finance')), _num(row.get('gross_difference')),
                              f"{row.get('status', '')}(原值)"])
            diff_rows.append([key[0], dim_text, cards_text, _num(row.get('amortized_card')),
                              _num(row.get('amortized_finance')), _num(row.get('amortized_difference')),
                              f"{row.get('status', '')}(累计摊销)"])
        else:
            diff_rows.append([key[0], dim_text, cards_text, _num(row.get('card_balance')),
                              _num(row.get('finance_net')), _num(row.get('difference')),
                              row.get('status', '')])
    return overview, brief, diff_rows


def _notes(summary, fiscal, finance_basis, scope, period):
    temporary = '暂核' in finance_basis
    vcounts = summary['vcounts']
    vouchers = summary['vouchers']
    notes = []
    if temporary:
        head = f'范围：{fiscal}未结账，按暂核口径（{finance_basis}）核对'
    else:
        head = f'范围：{fiscal}已结账，按正式口径（{finance_basis}）核对'
    status_text = _voucher_status_text(vcounts)
    if not vouchers:
        voucher_text = '无相关凭证行'
    elif vcounts.get(3):
        voucher_text = f'{len(vouchers)}条相关凭证行（{status_text}）'
    else:
        voucher_text = f'{len(vouchers)}条相关凭证行均为未过账状态（{status_text}）'
    posted_text = f"仅以已过账口径有{len(summary['posted'])}组暂差、合计{summary['posted_total']:,.2f}元"
    if summary['posted'] and any(k != 3 and v for k, v in vcounts.items()):
        posted_text += '，属未过账在途'
    notes.append(f'{head}；{voucher_text}；{posted_text}。')
    parts = '、'.join(f"{DSTATE.get(s, str(s))}{summary['dstat'][s]}条（{summary['dsum'][s]:,.2f}元）"
                     for s in sorted(summary['dstat']))
    progress = f"本期摊销执行进度：{fiscal}计划明细{len(summary['det'])}条" + (f'，{parts}' if parts else '')
    progress += '；未结账，待结账后复核正式期末。' if temporary else '。'
    notes.append(progress)
    non_check = summary['non_check']
    matched = len(summary['matched_other'])
    if non_check:
        if matched == len(non_check):
            notes.append(f'本期新增待摊付款/领用凭证（{len(non_check)}条凭证行）均按科目及完整维度匹配到对应卡片并纳入核对。')
        else:
            notes.append(f'非成功摊销凭证行共{len(non_check)}条，其中匹配普通组{matched}条、待核{len(non_check) - matched}条。')
    else:
        notes.append('本期无成功摊销明细之外的其他相关凭证行。')
    if summary['placeholder']:
        notes.append(f"策略明细中维度来源=1（取卡片维度）的固定维度占位值 2_&_ 共{summary['placeholder']}条，"
                     f"分析时忽略占位并按卡片维度取数；数据与范围提示{len(summary['issues'])}条。")
    elif summary['source_one']:
        notes.append(f"策略明细中维度来源=1（取卡片维度）共{summary['source_one']}条，固定维度为空，"
                     f"按卡片维度取数；数据与范围提示{len(summary['issues'])}条。")
    elif summary['configs']:
        notes.append('策略配置明细中未出现 2_&_ 占位值。')
    else:
        notes.append('源数据未提供策略配置明细。')
    for issue in summary['issues']:
        if isinstance(issue, str):
            notes.append(f'数据与范围提示：{issue}')
        else:
            notes.append(f"数据与范围提示：{issue.get('card', '')} {issue.get('issue', '')}".strip())
    notes.append('全程只读，未修改业务数据。')
    return notes


def _build_workbook(report, data, source, scope, period, summary, finance_basis, path):
    fiscal = scope.get('fiscal_period')
    month = scope.get('month')
    month_text = deliverables.month_label(month) or month or ''
    temporary = '暂核' in finance_basis
    departments = {str(row.get('id')): row.get('department') for row in _source_rows(source, 'departments')}
    auxiliary = {row.get('auxiliary_material_code'): row.get('auxiliary_material_name')
                 for row in _source_rows(source, 'auxiliary')}
    book = deliverables.workbook()
    ws = book.create_sheet('核对总览')
    overview_ws = ws
    report.excel(ws)
    overview, brief, diff_rows = _overview_rows(summary, fiscal, finance_basis, period, scope,
                                                departments, auxiliary)
    header = _append_table(ws, '一、总体结果', ['指标', '数值', '说明'], overview)
    for offset in (5, 6, 7):
        if offset < len(overview):
            ws.cell(header + 1 + offset, 2).number_format = MONEY
    _append_table(ws, '二、结论简表',
                  ['核对项', '关键维度', '来源值（卡片）', '对侧值（财务）', '差额', '结论', '说明'],
                  brief, money_cols={3, 4, 5})
    _append_table(ws, '三、差异清单（卡片未摊销－财务暂核余额）',
                  ['科目', '维度', '卡片', '卡片未摊销', '财务暂核余额', '差额', '结论'],
                  diff_rows, money_cols={4, 5, 6})
    if not diff_rows:
        ws.cell(ws.max_row + 1, 1, '无差异组').alignment = Alignment(vertical='center', wrap_text=True)
    notes = _notes(summary, fiscal, finance_basis, scope, period)
    from deliverables import text_lines
    text_lines(ws, ws.max_row + 2, ['· ' + note for note in notes], 8)
    for index, width in enumerate([26, 20, 26, 22, 20, 18, 52, 20], 1):
        ws.column_dimensions[get_column_letter(index)].width = width

    ordinary = summary['ordinary']
    rows = [[(r.get('key') or ['', ''])[0], r.get('subject_name', ''), r.get('dimension_name', ''),
             ','.join(r.get('cards') or []) or '无', _num(r.get('business')), _num(r.get('finance')),
             _num(r.get('difference')), _num(r.get('opening')),
             _num(r.get('voucher_debit')), _num(r.get('voucher_credit')),
             _num(r.get('posted_finance')), r.get('status', '')] for r in ordinary]
    _detail_sheet(book, '摊销明细', f'{month_text} 普通摊销逐组核对｜会计期间{fiscal}',
                  f'金额元。差额＝卡片未摊销－财务暂核余额（{finance_basis}）。'
                  '凭证状态：0已保存、1已审核、2已提交、3已过账。',
                  ['科目', '科目名称', '核算维度', '涉及卡片', '卡片未摊销', '财务暂核余额', '差额', '期初余额',
                   '本期凭证借方', '本期凭证贷方', '仅已过账余额', '结论'],
                  rows, formats={i: MONEY for i in range(5, 12)},
                  widths=[18, 30, 56, 16, 16, 16, 12, 16, 16, 16, 16, 10])

    agg = defaultdict(lambda: dict(cards=0, groups=0, biz=ZERO, fin=ZERO, diffs=0, name=''))
    for row in ordinary:
        subject = (row.get('key') or ['', ''])[0]
        group = agg[subject]
        group['name'] = row.get('subject_name', '')
        group['cards'] += len(row.get('cards') or [])
        group['groups'] += 1
        group['biz'] += _d(row.get('business'))
        group['fin'] += _d(row.get('finance'))
        if row.get('status') != '一致':
            group['diffs'] += 1
    rows = [[subject, group['name'], group['cards'], group['groups'], float(group['biz']),
             float(group['fin']), float(group['biz'] - group['fin']), group['diffs']]
            for subject, group in sorted(agg.items())]
    rows.append(['合计', '', sum(r[2] for r in rows), sum(r[3] for r in rows),
                 float(summary['biz_total']), float(summary['fin_total']),
                 float(summary['biz_total'] - summary['fin_total']), sum(r[7] for r in rows)])
    _detail_sheet(book, '科目汇总', f'{month_text} 普通摊销科目汇总',
                  '金额元；仅普通卡片，专利与土地见「专利及土地」。',
                  ['科目', '科目名称', '卡片数', '组数', '卡片未摊销', '财务暂核余额', '差额', '差异组数'],
                  rows, formats={5: MONEY, 6: MONEY, 7: MONEY}, widths=[20, 46, 10, 10, 18, 18, 16, 10])

    order = {'纳入': 0, '已关闭排除': 1, '异常完成排除': 2, '期后业务排除': 3}
    rows = [[c.get('amortize_card_code', ''), c.get('amortize_card_name', ''),
             STATE.get(c.get('card_status'), c.get('card_status')), c.get('subject_code', ''),
             c.get('accounting_dimension', ''), _num(c.get('gross')), _num(c.get('successful')),
             _num(c.get('remaining')), c.get('category', ''), _num(c.get('no_amortize_amount')),
             c.get('share_rule_id', ''), c.get('rule_name', ''), c.get('first_period') or '']
            for c in sorted(summary['cards'],
                            key=lambda c: (order.get(c.get('category'), 9), c.get('amortize_card_code', '')))]
    _detail_sheet(book, '卡片依据', f'摊销卡片依据｜{month_text}（会计期间{fiscal}）',
                  f'成功摊销按会计期间截至{fiscal}汇总；金额元。含全部{len(summary["cards"])}张卡片及纳入标记。',
                  ['卡片编号', '名称', '卡片状态', '策略待摊科目', '核算维度', '待摊销总额',
                   f'截至{fiscal}已摊', f'{fiscal}未摊余额', '纳入标记', '主档当前未摊销', '策略编号',
                   '策略名称', '首次摊销期间'],
                  rows, formats={6: MONEY, 7: MONEY, 8: MONEY, 10: MONEY},
                  widths=[14, 50, 10, 14, 34, 16, 16, 16, 12, 16, 12, 30, 12])

    ws = book.create_sheet('专利及土地')
    title_line(ws, 1, f'专利双项及土地净额｜{month_text}', 10)
    note = f'专利原值、累计摊销分别判断；净额特殊组按原值减累计摊销判断；均为{fiscal}余额，金额元。'
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=10)
    cell = ws.cell(2, 1, note)
    cell.data_type = 's'
    cell.font = Font(name='Microsoft YaHei', size=10, color='44546A')
    cell.alignment = Alignment(vertical='center', wrap_text=True)
    ws.row_dimensions[2].height = 34
    _write_header(ws, 4, ['卡片编号', '核算维度', '卡片待摊总额', '财务原值', '原值差异', '原值结果',
                          '卡片已摊销', '累计摊销贷方额', '累计差异', '累计结果'])
    patent_rows = []
    for p in summary['patents']:
        key = p.get('gross_key') or ['', '']
        patent_rows.append([','.join(p.get('cards') or []), key[1] if len(key) > 1 else '',
                            _num(p.get('gross_card')), _num(p.get('gross_finance')),
                            _num(p.get('gross_difference')), _result_label(p.get('status')),
                            _num(p.get('amortized_card')), _num(p.get('amortized_finance')),
                            _num(p.get('amortized_difference')), _result_label(p.get('status'))])
    next_row = _write_rows(ws, 5, patent_rows)
    if not patent_rows:
        ws.cell(next_row, 1, '无专利特殊组')
        next_row += 1
    for index in range(5, 5 + len(patent_rows)):
        for col in (3, 4, 5, 7, 8, 9):
            ws.cell(index, col).number_format = MONEY
    r = next_row + 1
    _write_header(ws, r, ['卡片编号', '核算维度', '财务原值', '累计摊销', '财务净额', '卡片未摊余额',
                          '差额', '结果'])
    special_rows = []
    for land in summary['non_patent']:
        key = land.get('gross_key') or ['', '']
        special_rows.append([','.join(land.get('cards') or []), key[1] if len(key) > 1 else '',
                             _num(land.get('gross_finance')), _num(land.get('amortized_finance')),
                             _num(land.get('finance_net')), _num(land.get('card_balance')),
                             _num(land.get('difference')), _result_label(land.get('status'))])
    next_row = _write_rows(ws, r + 1, special_rows)
    if not special_rows:
        ws.cell(next_row, 1, '无非专利特殊组')
        next_row += 1
    for index in range(r + 1, r + 1 + len(special_rows)):
        for col in (3, 4, 5, 6, 7):
            ws.cell(index, col).number_format = MONEY
    widths = [14, 40, 16, 16, 14, 12, 16, 16, 14, 12]
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.sheet_view.showGridLines = False

    finance_rows = data.get('finance_rows') or []
    rows = [[(r.get('key') or ['', ''])[0], (r.get('key') or ['', ''])[1] if len(r.get('key') or []) > 1 else '',
             _num(r.get('opening')), _num(r.get('finance_debit')), _num(r.get('finance_credit')),
             _num(r.get('finance')), _num(r.get('voucher_debit')), _num(r.get('voucher_credit')),
             _num(r.get('posted_finance')), f"{r.get('source_count', 0)}／{r.get('voucher_count', 0)}"]
            for r in finance_rows]
    balance_note = ('暂核余额＝期初＋本期全部现存凭证净发生；仅已过账余额仅供对照。金额元。'
                    if temporary else '正式余额取自余额表；仅已过账余额仅供对照。金额元。')
    _detail_sheet(book, '余额计算', f'财务余额计算｜{month_text}（会计期间{fiscal}）', balance_note,
                  ['科目', '核算维度', '期初', '本期借方', '本期贷方', '财务余额', '本期凭证借',
                   '本期凭证贷', '仅已过账余额', '余额来源行数／凭证行数'],
                  rows, formats={i: MONEY for i in range(3, 10)},
                  widths=[18, 34, 16, 16, 16, 16, 16, 16, 16, 18])

    vouchers = summary['vouchers']
    counts = summary['vcounts']
    if not vouchers:
        voucher_state = '无凭证行'
    elif not counts.get(3):
        voucher_state = '均未过账'
    elif all(key == 3 for key in counts if counts[key]):
        voucher_state = '全部已过账'
    else:
        voucher_state = f"其中已过账{counts.get(3, 0)}行"
    voucher_rows = []
    for voucher in vouchers:
        card, state = summary['row_match'](voucher)
        voucher_rows.append([voucher.get('business_date', ''), voucher.get('voucher_no', ''),
                             VSTATE.get(_status_key(voucher.get('voucher_status')), voucher.get('voucher_status')),
                             voucher.get('subject_code', ''), voucher.get('accounting_dimension', ''),
                             _num(voucher.get('debit')), _num(voucher.get('credit')),
                             voucher.get('resume', ''), card, state, voucher.get('voucher_id', '')])
    _detail_sheet(book, '凭证依据', f'{fiscal}相关凭证｜{month_text}',
                  f'待摊/长期待摊相关科目凭证；状态0已保存、1已审核、2已提交、3已过账。'
                  f'共{len(vouchers)}条凭证行，{voucher_state}。金额元。',
                  ['业务日期', '凭证号', '状态', '科目', '核算维度', '借方', '贷方', '摘要',
                   '匹配卡片', '核对结果', '凭证ID'],
                  voucher_rows, formats={6: MONEY, 7: MONEY},
                  widths=[12, 10, 10, 16, 34, 14, 14, 56, 14, 10, 22])

    rows = [[v.get('card', ''), _num(v.get('expected')), _num(v.get('voucher_amount')),
             _num(v.get('difference')), v.get('status', ''), ','.join(v.get('voucher_ids') or []),
             ','.join(str(x) for x in v.get('voucher_detail_ids') or []),
             ' | '.join(v.get('voucher_dimensions') or [])] for v in summary['voucher_checks']]
    _detail_sheet(book, '凭证核对', f'{fiscal}成功摊销明细凭证匹配｜{month_text}',
                  f'应摊金额取自{fiscal}成功摊销明细，凭证金额取关联凭证对应科目行贷方减借方；金额元。',
                  ['卡片编号', '应摊金额', '凭证金额', '差额', '结论', '凭证ID', '凭证明细ID', '凭证核算维度'],
                  rows, formats={2: MONEY, 3: MONEY, 4: MONEY}, widths=[14, 16, 16, 12, 10, 22, 30, 60])

    ws = book.create_sheet('摊销进度')
    parts = '、'.join(f'{DSTATE.get(s, str(s))}{summary["dstat"][s]}条' for s in sorted(summary['dstat']))
    title_line(ws, 1, f'{fiscal}摊销执行进度｜截至取数时点', 6)
    note = f'会计期间{fiscal}计划明细共{len(summary["det"])}条：{parts or "无"}。金额元。'
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=6)
    cell = ws.cell(2, 1, note)
    cell.data_type = 's'
    cell.font = Font(name='Microsoft YaHei', size=10, color='44546A')
    cell.alignment = Alignment(vertical='center', wrap_text=True)
    ws.row_dimensions[2].height = 34
    _write_header(ws, 4, ['摊销状态', '明细条数', '金额合计', '说明', '', ''])
    status_rows = [[DSTATE.get(s, str(s)), summary['dstat'][s], float(summary['dsum'][s]),
                    DSTATE_DESC.get(s, ''), '', ''] for s in sorted(summary['dstat'])]
    next_row = _write_rows(ws, 5, status_rows)
    for index in range(5, 5 + len(status_rows)):
        ws.cell(index, 3).number_format = MONEY
    r = next_row + 1
    ws.cell(r, 1, f'{fiscal}计划明细清单').font = Font(name='Microsoft YaHei', size=12, bold=True, color='234557')
    r += 1
    _write_header(ws, r, ['卡片编号', '卡片名称', '卡片状态', '摊销状态', '计划金额', '凭证核对／说明'])
    card_by_code = {c.get('amortize_card_code'): c for c in summary['source_cards']}
    card_by_code.update({c.get('amortize_card_code'): c for c in summary['cards']})
    check_by_card = {v.get('card'): v for v in summary['voucher_checks']}
    detail_rows = []
    for row in sorted(summary['det'],
                      key=lambda d: (d.get('amortize_status'), d.get('amortize_card_code', ''))):
        code = row.get('amortize_card_code', '')
        card = card_by_code.get(code, {})
        st = row.get('amortize_status')
        if st == 1:
            check = check_by_card.get(code)
            text = f'{",".join(check.get("voucher_ids") or []) if check else ""}（{check.get("status") if check else "未核"}）'
        elif st == 3:
            text = '异常完成卡片，排除核对'
        else:
            text = '待摊销，尚未生成凭证'
        detail_rows.append([code, card.get('amortize_card_name', ''),
                            STATE.get(card.get('card_status'), ''),
                            DSTATE.get(st, str(st)), _num(row.get('amortize_amount')), text])
    next_row = _write_rows(ws, r + 1, detail_rows)
    for index in range(r + 1, r + 1 + len(detail_rows)):
        ws.cell(index, 5).number_format = MONEY
    for index, width in enumerate([14, 46, 10, 18, 16, 30], 1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.sheet_view.showGridLines = False

    path.parent.mkdir(parents=True, exist_ok=True)
    deliverables.link_sheets(book, overview_ws, report)
    deliverables.save(book, path)
    return book


def _text(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return display(decimal(str(value)))
    return display(value)


def _narrative(report, data, scope, summary, finance_basis, departments, auxiliary, fiscal):
    overview, brief, diff_rows = _overview_rows(summary, fiscal, finance_basis, None, scope,
                                                departments, auxiliary)
    overview_lines = ['| 指标 | 数值 | 说明 |', '|---|---:|---|']
    for label, value, note in overview:
        overview_lines.append(f'| {label} | {_text(value)} | {note} |')
    brief_lines = ['| 核对项 | 关键维度 | 来源值（卡片） | 对侧值（财务） | 差额 | 结论 | 说明 |',
                   '|---|---|---:|---:|---:|---|---|']
    for row in brief:
        brief_lines.append('| ' + ' | '.join(_text(value) for value in row) + ' |')
    diff_lines = ['| 科目 | 维度 | 卡片 | 卡片未摊销 | 财务暂核余额 | 差额 | 结论 |',
                  '|---|---|---|---:|---:|---:|---|']
    for row in diff_rows:
        diff_lines.append('| ' + ' | '.join(_text(value) for value in row) + ' |')
    if not diff_rows:
        diff_lines.append('无差异组。')
    return [('总体结果', overview_lines), ('结论简表', brief_lines), ('差异清单', diff_lines)]


def render(analysis_path, source_path, out_dir=None, stamp=None):
    analysis_path = Path(analysis_path)
    source_path = Path(source_path)
    data = json.loads(analysis_path.read_text(encoding='utf-8'))
    source = json.loads(source_path.read_text(encoding='utf-8'))
    out_dir = Path(out_dir) if out_dir else analysis_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    scope = dict(data.get('scope') or source.get('scope') or {})
    period = dict(data.get('period') or source.get('period') or {})
    if not scope.get('fiscal_period'):
        scope['fiscal_period'] = period.get('fiscal_period')
    if not scope.get('month'):
        scope['month'] = source.get('scope', {}).get('month')
    finance_basis = data.get('finance_basis') or (
        '已结账正式期末及发生额' if str(period.get('close_account_status')) == '1'
        else '未结账暂核：期初＋全状态凭证推算')
    fiscal = scope.get('fiscal_period')
    summary = _summary(data, source, fiscal, finance_basis)
    report = build_report(data, scope, finance_basis)
    resolved_stamp = deliverables.date_stamp(data.get('queried_at') or source.get('queried_at'), stamp)
    xlsx = out_dir / deliverables.standard_xlsx(scope.get('month'), '摊销核对', resolved_stamp)
    departments = {str(row.get('id')): row.get('department') for row in _source_rows(source, 'departments')}
    auxiliary = {row.get('auxiliary_material_code'): row.get('auxiliary_material_name')
                 for row in _source_rows(source, 'auxiliary')}
    book = _build_workbook(report, data, source, scope, period, summary, finance_basis, xlsx)
    meta = [('月份', deliverables.month_label(scope.get('month')) or '—'),
            ('会计期间', fiscal or '—'),
            ('账套 / 组织 / 账簿',
             f"{scope.get('account_set')} / {scope.get('org_code')} / {scope.get('account_book_code')}"),
            ('币种', scope.get('currency') or '—'),
            ('取数时间', data.get('queried_at') or source.get('queried_at') or '—')]
    notes = ['本报告由技能内置脚本按核对结果自动生成。'] + _notes(summary, fiscal, finance_basis, scope, period)
    deliverables.write_deliverables(
        out_dir, scope.get('month'), '摊销', report, stamp=resolved_stamp,
        queried_at=data.get('queried_at') or source.get('queried_at'), tab='核对总览', meta=meta,
        sections=_narrative(report, data, scope, summary, finance_basis, departments, auxiliary, fiscal),
        notes=notes)
    return {'workbook': xlsx, 'narrative': out_dir / '核对报告.md', 'reply': out_dir / '钉钉回复.txt',
            'stamp': resolved_stamp, 'sheets': [sheet.title for sheet in book.worksheets]}
