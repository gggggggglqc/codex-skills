"""Reconcile asset stocks and monthly movements from an independent extract."""
from collections import defaultdict,Counter
from decimal import Decimal as D
from pathlib import Path
import argparse
import json

from analyze_asset_config_amount import reconcile,number,split_evenly,ZERO
from asset_balance_mapping import candidates as balance_candidates
from extract_fixed_assets import checked_period, month_bounds

def voucher_in_scope(row,scope='all'):
    return row['voucher_status'] in (0, 1, 2, 3) if scope == 'all' else row['voucher_status'] == 3

def match(c,r):
    if r['asset_category_id'] not in c['asset_category_ids'].split(','):return False
    groups=json.loads(c.get('asset_belong_pojo') or '[]')
    if not groups:return True
    return any(g['assetBelongType'] == 'DEPARTMENT' and r.get('asset_belong_type', 2) == 2
               and any(str(o['assetBelongCode']) == str(r.get('owner_code', r.get('asset_belong_code')))
                       for o in g['assetBelongDetailList']) for g in groups)

def balance_configs(configs):
    return [c for c in configs if (c.get('subject_code') or '').startswith('1602.') and c['is_last_level']==1 and c['amount_field']==3 and c['handle_type'] in (1,3,5)]

def cumulative_snapshot(stocks,flows,masters,configs,cutoff,point):
    by_card=defaultdict(list);events=defaultdict(list);by_card_dates=defaultdict(set)
    for r in flows:
        by_card_dates[r['card_id']].add(r['billing_date'])
        if r['billing_date']<cutoff:events[(r['card_id'],r['handle_type'],r['billing_date'])].append(r)
    for k,rs in events.items():by_card[k[0]].append((k,rs))
    master_by={r['id']:r for r in masters};stock_by=defaultdict(list)
    for r in stocks:stock_by[r['card_id']].append(r)
    configs=balance_configs(configs);out=[]
    for card,ss in sorted(stock_by.items()):
        # Billing date defines period eligibility. Within that population the
        # generated state sequence matters: filing is created first and may be
        # followed by backdated depreciation with an earlier billing date.
        es=by_card[card];latest=max(es,key=lambda e:(max(r.get('create_time',r['billing_date']) for r in e[1]),max(r['id'] for r in e[1]))) if es else None
        master=master_by.get(card);total=None;basis='';value_by_owner={};amount_status='金额缺失：无截止日前累计折旧快照'
        if latest:
            key,rs=latest
            try:
                vals=[number(r.get('total_depreciated_amount')) for r in rs]
                if key[1]==1:
                    total=sum(vals,ZERO);value_by_owner={str(r['asset_belong_code']):v for r,v in zip(rs,vals)}
                elif len(set(vals))==1:total=vals[0]
                else:amount_status='金额缺失：同一事件整卡累计折旧不一致'
                if total is not None:basis='历史明细'+','.join(r.get('detail_flow_id',str(r['id'])) for r in rs);amount_status='历史还原'
            except (ValueError,ArithmeticError):amount_status='金额缺失：历史累计折旧为空或无效'
        # Automatic depreciation updates the cumulative field without reliably
        # advancing the editable master timestamp. Dated flows take precedence.
        if not latest and master and master['create_time']<cutoff and master['update_time']<cutoff and not any(billing_date >= cutoff for billing_date in by_card_dates[card]):
            try:
                total=number(master.get('total_depreciated_amount'));value_by_owner={}
                basis='截止日前有效主档 '+master['update_time'];amount_status='截止日前有效主档'
            except (ValueError,ArithmeticError):pass
        # The original-cost stock establishes the historical card, category and
        # owner population. A later master edit cannot replace those dimensions.
        owners=[str(r['owner_code']) for r in ss]
        filing_preserved=bool(value_by_owner and set(value_by_owner)==set(owners))
        amounts=([value_by_owner[o] for o in owners] if filing_preserved
                 else split_evenly(total,len(ss)) if total is not None else [None]*len(ss))
        for r,val in zip(ss,amounts):
            candidates=balance_candidates(configs,r,'1602')
            category_subjects=sorted({c['subject_code'] for c in configs if r['asset_category_id'] in c['asset_category_ids'].split(',')})
            status='唯一匹配' if len(candidates)==1 else '未匹配' if not candidates else '重复匹配'
            c=candidates[0] if len(candidates)==1 else None
            raw_value=value_by_owner[str(r['owner_code'])] if filing_preserved else total
            divisor=1 if filing_preserved else len(ss)
            remainder=val-(raw_value/divisor).quantize(D('.000001')) if val is not None and raw_value is not None else None
            out.append(dict(r,point=point,original_subject=r['subject_code'],original_amount=r['recognized_amount'],
                subject_code=c['subject_code'] if c else '',cumulative_amount=val if c else None,
                cumulative_raw_value=raw_value,cumulative_divisor=divisor,cumulative_remainder=remainder,
                allocated_cumulative=val,cumulative_source=basis,amount_status=amount_status,mapping_status=status,
                cumulative_config_id=c['config_id'] if c else None,candidate_subjects=category_subjects,
                cumulative_field='total_depreciated_amount',cutoff=cutoff))
    return out

def depreciation_rows(flows,configs):
    out=[];stockconfigs=balance_configs(configs)
    depconfigs=[c for c in configs if c['handle_type']==2 and c.get('amount_direction')==1 and c.get('amount_field')==1
                and (c.get('subject_code') or '').startswith('1602.') and c['is_last_level']==1]
    for r in flows:
        if r['handle_type']!=2:continue
        candidates=[c for c in depconfigs if match(c,r)]
        full=len(candidates)==1
        if not candidates:candidates=balance_candidates(stockconfigs,r,'1602')
        c=candidates[0] if len(candidates)==1 else None
        try:amount=number(r.get('amount')) if c else None
        except (ValueError,ArithmeticError):amount=None
        out.append(dict(r,owner_code=str(r['asset_belong_code']),subject_code=c['subject_code'] if c else '',
            recognized_amount=amount,config_id=c['config_id'] if c else None,full_depreciation_strategy=full,
            mapping_status='唯一匹配' if c else '未匹配' if not candidates else '重复匹配',
            mapping_basis='折旧完整配置' if full else '累计余额配置提供科目，折旧完整策略缺配' if c else '未匹配'))
    return out

def compare_cumulative(snaps,ledger):
    business=defaultdict(lambda:ZERO);blocked=set();financial=defaultdict(lambda:[ZERO,ZERO,ZERO]);financial_bad=set();subjects=set()
    names={r.get('owner_code'):r.get('owner_name',r.get('asset_belong_name','')) for r in snaps}
    for r in snaps:
        sub=r['subject_code'];owner=r['owner_code'];value=r['cumulative_amount']
        if value is not None:business[(sub,owner,r['point'])]+=value
        else:
            for s in ([sub] if sub else r.get('candidate_subjects') or ['未匹配']):blocked.add((s,owner,r['point']))
    for r in ledger:
        s=r['subject_code'];subjects.add(s);dim=r['accounting_dimension'] or '';owner=dim[4:] if dim.startswith('2_&_') else dim;k=(s,owner)
        for idx, prefix in enumerate(('start', 'end', 'current')):
            try:
                financial[k][idx] += number(r[prefix + '_credit']) - number(r[prefix + '_debit'])
            except (ValueError, ArithmeticError):
                financial_bad.add((s, owner, idx))
    keys={(s,o) for s,o,p in business}|{(s,o) for s,o,p in blocked}|set(financial)
    out=[]
    for s,o in sorted(keys):
        bs=None if (s,o,'期初') in blocked else business[(s,o,'期初')]
        be=None if (s,o,'期末') in blocked else business[(s,o,'期末')]
        fs,fe,fm = [financial[(s, o)][idx] if s in subjects and (s, o, idx) not in financial_bad else None
                    for idx in range(3)]
        sub=lambda a,b:None if a is None or b is None else a-b
        od=sub(bs,fs);ed=sub(be,fe);bm=sub(be,bs);md=sub(bm,fm)
        status=lambda v:'待核验' if v is None else '金额一致' if v==0 else '存在差异'
        out.append(dict(subject_code=s,owner_code=o,owner_name=names.get(o,''),business_start=bs,finance_start=fs,opening_difference=od,
            business_amount=be,finance_amount=fe,difference=ed,business_movement=bm,finance_movement=fm,movement_difference=md,
            start_status=status(od),status=status(ed),movement_status=status(md),finance_rollforward_difference=sub(sub(fe,fs),fm)))
    fields=['business_start','finance_start','opening_difference','business_amount','finance_amount','difference','business_movement','finance_movement','movement_difference']
    def aggregate(rs):
        return {f:None if any(r[f] is None for r in rs) else sum((r[f] for r in rs),ZERO) for f in fields}
    summary=[]
    for s in sorted({r['subject_code'] for r in out}):
        rs=[r for r in out if r['subject_code']==s]
        summary.append(dict(subject_code=s,**aggregate(rs),owner_groups=len(rs),ending_difference_groups=sum(r['status']=='存在差异' for r in rs),
            ending_pending_groups=sum(r['status']=='待核验' for r in rs),period_difference_groups=sum(r['movement_status']=='存在差异' for r in rs),
            opening_difference_groups=sum(r['start_status']=='存在差异' for r in rs)))
    return dict(owners=out,summary=summary,totals=dict(**aggregate(out),owner_groups=len(out),
        ending_difference_groups=sum(r['status']=='存在差异' for r in out),period_difference_groups=sum(r['movement_status']=='存在差异' for r in out),
        opening_difference_groups=sum(r['start_status']=='存在差异' for r in out),pending_groups=sum(r['status']=='待核验' or r['movement_status']=='待核验' for r in out)))


def ledger_scope(row, scope, period=None):
    return (row['fiscal_period'] == (period or scope['fiscal_period'])
            and row['org_code'] == scope['org_code']
            and row['account_book_code'] == scope['account_book_code']
            and row['currency_code'] == scope['currency']
            and row['subject_code'].startswith(('1601.', '1602.')))


def detail_key(row):
    return row['subject_code'], row['accounting_dimension'] or ''


def summed_vouchers(vouchers, scope):
    grouped = defaultdict(lambda: [ZERO, ZERO])
    for row in vouchers:
        if voucher_in_scope(row, scope):
            key = detail_key(row)
            debit, credit = grouped[key]
            if debit is not None:
                try:
                    grouped[key] = [debit + number(row['debit_standard_currency_amount']),
                                    credit + number(row['credit_standard_currency_amount'])]
                except (ValueError, ArithmeticError):
                    grouped[key] = [None, None]
    return grouped


def temporary_ledger(balances, movements, vouchers_available, scope):
    """Use opening + selected voucher movements for an open period."""
    rows = []
    seen = set()
    for balance in balances:
        row = dict(balance)
        key = detail_key(row)
        # Assign movements once even when a key has more than one balance record.
        debit, credit = movements.get(key, (ZERO, ZERO)) if key not in seen else (ZERO, ZERO)
        seen.add(key)
        row.update(current_debit=debit if vouchers_available else None,
                   current_credit=credit if vouchers_available else None)
        if not vouchers_available or debit is None or row['start_debit'] is None or row['start_credit'] is None:
            row.update(end_debit=None, end_credit=None)
        else:
            net = number(row['start_debit']) - number(row['start_credit']) + debit - credit
            row.update(end_debit=max(net, ZERO), end_credit=max(-net, ZERO))
        rows.append(row)

    for (subject, dim), (debit, credit) in sorted(movements.items()):
        if (subject, dim) in seen:
            continue
        # An in-period voucher for a new key may have zero opening. Require a
        # scoped opening extract before using that assumption.
        net = None if debit is None else debit - credit
        rows.append(dict(balance_id=f'voucher:{subject}:{dim}',
                         fiscal_period=scope['fiscal_period'], org_code=scope['org_code'],
                         account_book_code=scope['account_book_code'], currency_code=scope['currency'],
                         subject_code=subject, accounting_dimension=dim,
                         start_debit=ZERO if balances else None, start_credit=ZERO if balances else None,
                         end_debit=max(net, ZERO) if balances and net is not None else None,
                         end_credit=max(-net, ZERO) if balances and net is not None else None,
                         current_debit=debit, current_credit=credit))
    return rows


def controls_by_key(ledger, all_movements, posted_movements, next_openings):
    groups = defaultdict(list)
    for row in ledger:
        groups[detail_key(row)].append(row)
    next_groups = defaultdict(list)
    for row in next_openings:
        next_groups[detail_key(row)].append(row)

    def total(rows, field):
        if not rows or any(row[field] is None for row in rows):
            return None
        return sum((number(row[field]) for row in rows), ZERO)

    def subtract(left, right):
        return None if left is None or right is None else left - right

    results = []
    for key in sorted(set(groups) | set(all_movements)):
        subject, dimension = key
        rows = groups[key]
        sign = -1 if subject.startswith('1602.') else 1
        start = subtract(total(rows, 'start_debit'), total(rows, 'start_credit'))
        end = subtract(total(rows, 'end_debit'), total(rows, 'end_credit'))
        debit, credit = all_movements.get(key, (ZERO, ZERO))
        posted_debit, posted_credit = posted_movements.get(key, (ZERO, ZERO))
        current_debit, current_credit = total(rows, 'current_debit'), total(rows, 'current_credit')
        posted_net = None if start is None or posted_debit is None or not all_movements else sign * (start + posted_debit - posted_credit)
        upcoming = subtract(total(next_groups[key], 'start_debit'), total(next_groups[key], 'start_credit'))
        carry = subtract(end, upcoming)
        results.append(dict(
            subject_code=subject, accounting_dimension=dimension, signed_opening=None if start is None else sign * start,
            signed_ending=None if end is None else sign * end,
            finance_debit=current_debit, finance_credit=current_credit,
            voucher_debit=debit, voucher_credit=credit, posted_debit=posted_debit, posted_credit=posted_credit,
            posted_ending=posted_net,
            debit_difference=subtract(debit, current_debit),
            credit_difference=subtract(credit, current_credit),
            next_opening_difference=None if carry is None else sign * carry,
            finance_rollforward_difference=(
                None if None in (end, start, current_debit, current_credit)
                else sign * (end - start - current_debit + current_credit)
            ),
        ))
    return results


def analyze(source, earlier_source=None, mold_subjects=('1601.03',)):
    scope = source['scope']
    queries = {query['name']: query['rows'] for query in source['results']}
    configs, current, all_balances, masters, history, vouchers, periods, merge_links = (
        queries[name] for name in ('configs', 'current_flows', 'balances', 'masters', 'history', 'vouchers', 'period', 'merge_links')
    )
    start_date, end_date = month_bounds(scope['month'])
    period_row = checked_period(periods, start_date, end_date, scope['fiscal_period'])
    closed = int(period_row['close_account_status']) == 1
    start, end = start_date.isoformat(), end_date.isoformat()
    all_movements = summed_vouchers(vouchers, 'all')
    posted_movements = summed_vouchers(vouchers, 'posted')
    formal_ledger = [row for row in all_balances if ledger_scope(row, scope)]
    next_period = scope.get('next_fiscal_period')
    next_openings = [row for row in all_balances if next_period and ledger_scope(row, scope, next_period)]
    ledger = formal_ledger if closed else temporary_ledger(formal_ledger, all_movements, bool(all_movements), scope)

    prior_masters = []
    if earlier_source:
        if any(earlier_source['scope'].get(k) != scope[k] for k in ('account_set', 'org_code', 'account_book_code', 'currency')):
            raise ValueError('上期提取文件的账套、组织、账簿或币种与本期不一致')
        prior_masters = next(row['rows'] for row in earlier_source['results'] if row['name'] == 'masters')

    result_info = dict(queried_at=source['queried_at'])
    extract = dict(result_info, results=[{'rows': rows} for rows in (configs, current, ledger)])
    audit = dict(result_info, results=[{'rows': rows} for rows in (masters, history)])
    original = reconcile(extract, audit, scope['month'], scope['fiscal_period'], scope['account_set'],
                         scope['org_code'], scope['account_book_code'], scope['currency'], historical_masters=prior_masters)
    original['mold_subjects'] = sorted(mold_subjects)
    original['mold_summary'] = [row for row in original['balance_summary'] if row['subject_code'] in mold_subjects]
    all_flows = history + current
    opening_snapshots = cumulative_snapshot(original['opening_snapshot'], all_flows, masters, configs, start, '期初')
    snapshots = opening_snapshots + cumulative_snapshot(original['closing_snapshot'], all_flows, masters, configs, end, '期末')
    cumulative_ledger = [row for row in ledger if row['subject_code'].startswith('1602.')]
    cumulative = compare_cumulative(snapshots, cumulative_ledger)

    classifications = classify_vouchers(vouchers, configs)
    depreciation = depreciation_rows(current, configs)
    depreciation_compare = compare_depreciation(depreciation, classifications)
    controls = controls_by_key(ledger, all_movements, posted_movements, next_openings)
    issues = []
    if not formal_ledger:
        issues.append('目标期财务余额表为空')
    if not closed and not all_movements:
        issues.append('未结账且目标期资产凭证为空，期末和发生额缺数')
    if any(debit is None for debit, _ in all_movements.values()):
        issues.append('部分财务凭证借贷金额缺失，相关科目及所属待核验')
    if not configs or not (masters or all_flows):
        issues.append('资产卡片、流水或映射配置缺数')
    if any(issue['blocking'] and issue['impact'] in ('期初', '期末') for issue in original['issues']):
        issues.append('原值快照缺失或映射受阻，累计折旧范围可能有遗漏')

    return dict(scope=scope, queried_at=source['queried_at'], period=period_row,
                finance_basis='已结账正式期末及发生额' if closed else '未结账暂核：期初＋全状态凭证推算',
                original=original, cumulative=cumulative, snapshots=snapshots, depreciation=depreciation,
                depreciation_compare=depreciation_compare, controls=controls, form_balances=formal_ledger,
                vouchers=classifications, voucher_status_counts=Counter(v['voucher_status'] for v in vouchers),
                merge_links=merge_links, issues=issues,
                historical_master_capture=earlier_source['queried_at'] if earlier_source else None)


def classify_vouchers(vouchers, configs):
    strategy_types = {str(c['config_id']): c['handle_type'] for c in configs}
    labels = {1: '资产建档带入', 2: '当月折旧计提', 3: '资产处置转出', 5: '调拨'}
    rows = []
    for row in vouchers:
        handle_type = strategy_types.get(str(row['strategy_id'])) if row['voucher_resource'] == 22 else None
        resume = row.get('resume') or ''
        category = labels.get(handle_type)
        if category is None:
            category = '当月折旧计提' if '折旧' in resume and '调整' not in resume else '其他调整及调拨'
        rows.append(dict(row, business_class=category))
    return rows


def compare_depreciation(rows, vouchers):
    business = defaultdict(lambda: ZERO)
    finance = defaultdict(lambda: ZERO)
    posted = defaultdict(lambda: ZERO)
    pending, pending_finance, pending_posted = set(), set(), set()
    for row in rows:
        key = row['subject_code'], row['owner_code']
        amount = row['recognized_amount']
        if amount is None:
            pending.add(key)
        else:
            business[key] += amount
    for row in vouchers:
        if row['business_class'] != '当月折旧计提' or not row['subject_code'].startswith('1602.'):
            continue
        subject, dim = detail_key(row)
        key = subject, dim[4:] if dim.startswith('2_&_') else dim
        try:
            amount = number(row['credit_standard_currency_amount']) - number(row['debit_standard_currency_amount'])
        except (ValueError, ArithmeticError):
            pending_finance.add(key)
            if row['voucher_status'] == 3:
                pending_posted.add(key)
            continue
        finance[key] += amount
        if row['voucher_status'] == 3:
            posted[key] += amount
    result = []
    for key in sorted(set(business) | set(finance) | pending | pending_finance):
        amount = None if key in pending else business[key]
        actual = finance[key] if vouchers and key not in pending_finance else None
        difference = None if amount is None or actual is None else amount - actual
        result.append(dict(subject_code=key[0], owner_code=key[1], business_amount=amount, finance_amount=actual,
                           posted_finance=posted[key] if vouchers and key not in pending_posted else None, difference=difference,
                           status='待核验' if difference is None else '金额一致' if difference == 0 else '存在差异'))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--previous-source', type=Path, help='可选同范围的前次提取文件，用于补充历史主档')
    parser.add_argument('--mold-subject', action='append', help='单列的模具原值科目，可重复指定，默认 1601.03')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--stamp', help='可选 YYYYMMDD，覆盖交付文件日期戳')
    args = parser.parse_args(argv)
    source = json.loads(args.source.read_text(encoding='utf-8'))
    earlier = json.loads(args.previous_source.read_text(encoding='utf-8')) if args.previous_source else None
    result = analyze(source, earlier, args.mold_subject or ['1601.03'])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    from check_summaries import asset_report
    asset_report(result, args.output)
    from fixed_asset_output import render
    render(args.output, out_dir=args.output.parent, stamp=args.stamp)
    print(json.dumps(dict(finance_basis=result['finance_basis'], issues=result['issues'],
                          original=result['original']['totals'], cumulative=result['cumulative']['totals']),
                     ensure_ascii=False, indent=2, default=str))


if __name__ == '__main__':
    main()
