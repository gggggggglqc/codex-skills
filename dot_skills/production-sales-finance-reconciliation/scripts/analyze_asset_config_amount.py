"""Reconcile complete asset stocks and monthly movements from frozen extracts.

All amounts come from configuration and business evidence. Finance values are
comparison inputs, never used to construct a balancing adjustment.
"""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
from asset_balance_mapping import candidates as balance_candidates
import json

ZERO = D('0.000000')
SIX = D('0.000001')
FIELDS = {1:'amount',2:'asset_amount',3:'total_depreciated_amount',4:'not_depreciated_amount',5:'income_tax_amount',6:'total_price_tax_amount'}


def number(value):
    if value is None or value == '':
        raise ValueError('金额为空')
    result = D(str(value))
    if not result.is_finite():
        raise ValueError('金额不是有限数值')
    return result.quantize(SIX)


def total(rows, field):
    return sum((r[field] for r in rows if r[field] is not None), ZERO)


def cents(value):
    return None if value is None else value.quantize(D('.01'),rounding=ROUND_HALF_UP)


def split_evenly(value, count):
    share = (value/count).quantize(SIX,rounding=ROUND_HALF_UP)
    return [share]*(count-1)+[value-share*(count-1)]


def reconcile(extract, audit, month, fiscal_period, account_set, org_code, account_book_code, currency,
              excluded_subjects=(), historical_masters=()):
    year, mon = map(int,month.split('-'))
    start = date(year,mon,1).isoformat()
    end = date(year+(mon==12),1 if mon==12 else mon+1,1).isoformat()
    excluded = set(excluded_subjects)
    configs = [dict(c) for c in extract['results'][0]['rows'] if (c.get('subject_code') or '').startswith('1601.') and c['handle_type'] in (1,3,5)]
    raw = [dict(r) for r in extract['results'][1]['rows'] if start<=r['billing_date']<end
           and r.get('account_set',account_set)==account_set and r.get('org_code',org_code)==org_code]
    history = [dict(r) for r in audit['results'][1]['rows']
               if (r['billing_date'] < start or r['billing_date'] >= end)
               and r.get('account_set', account_set) == account_set and r.get('org_code', org_code) == org_code]
    masters = {r['id']:dict(r) for r in audit['results'][0]['rows']}
    master_versions=defaultdict(list)
    for m in list(historical_masters)+list(masters.values()):master_versions[m['id']].append(m)
    issues, issue_keys = [], set()

    def issue(kind, detail, card_id=None, impact='期末', blocking=True):
        key=(kind,detail,card_id,impact)
        if key in issue_keys:return
        issue_keys.add(key)
        issues.append(dict(kind=kind,detail=detail,card_id=card_id,
            card_code=masters.get(card_id,{}).get('asset_card_code',''),impact=impact,blocking=blocking,status='待核验'))

    owner_names={}
    for c in configs:
        c['_categories']=set(c['asset_category_ids'].split(','))
        c['_owners']=json.loads(c.get('asset_belong_pojo') or '[]')
        for g in c['_owners']:
            for o in g['assetBelongDetailList']:owner_names[str(o['assetBelongCode'])]=o.get('assetBelongName','')
    for r in raw:
        if r.get('asset_belong_name'):owner_names[str(r['asset_belong_code'])]=r['asset_belong_name']
    subject_names={c['subject_code']:c['subject_full_name'].split('_')[-1] for c in configs}

    def resolve(row, impact):
        candidates=balance_candidates(configs,row,'1601')
        if len(candidates)!=1:
            issue('配置缺失' if not candidates else '配置重复匹配',
                f"类别{row['asset_category_id']}，所属{row['asset_belong_code']}，类型{row['handle_type']}，匹配{len(candidates)}条",row['card_id'],impact)
            return None
        c=candidates[0]
        if c['is_last_level']!=1 or c['amount_field'] not in FIELDS:
            issue('配置无效',str(c['config_id']),row['card_id'],impact);return None
        return c

    events, by_card, normalized = defaultdict(list),defaultdict(list),{}
    seen_ids=set()
    for row in history+raw:
        if row['id'] in seen_ids:
            issue('重复流水',str(row['id']),row['card_id']);continue
        seen_ids.add(row['id'])
        events[(row['card_id'],row['handle_type'],row['billing_date'])].append(row)
    for key,rows in events.items():
        rows.sort(key=lambda r:r['id'])
        by_card[key[0]].append(dict(key=key,rows=rows,rank=(key[2],max(r['id'] for r in rows))))
    for card_events in by_card.values():card_events.sort(key=lambda e:e['rank'])

    def event_entries(event, impact):
        key=event['key'];cache_key=(key,impact)
        if cache_key in normalized:return normalized[cache_key]
        rows=event['rows'];normalized[cache_key]=[]
        owners=[(r['asset_belong_type'],str(r['asset_belong_code'])) for r in rows]
        if len(set(owners))!=len(owners):
            issue('同事件所属重复',str(key),key[0],impact);return []
        chosen=[resolve(r,impact) for r in rows]
        if any(c is None for c in chosen):return []
        fields={FIELDS[c['amount_field']] for c in chosen}
        if len(fields)!=1:
            issue('同卡金额字段冲突',str(key),key[0],impact);return []
        field=next(iter(fields))
        try:values=[number(r.get(field)) for r in rows]
        except (ValueError,ArithmeticError) as error:
            issue('配置金额缺失',f'{field}: {error}',key[0],impact);return []
        if key[1]!=1 and len(set(values))!=1:
            issue('多所属整卡金额不一致',str(key),key[0],impact);return []
        allocated=values if key[1]==1 else split_evenly(values[0],len(rows))
        result=[]
        for row,c,value,amount in zip(rows,chosen,values,allocated):
            divisor=1 if key[1]==1 else len(rows)
            result.append(dict(row,subject_code=c['subject_code'],category_group=subject_names[c['subject_code']],
                config_id=c['config_id'],config_name=c['config_name'],amount_field=field,original_config_amount=value,
                owner_divisor=divisor,allocated_amount=amount,allocation_remainder=amount-(value/divisor).quantize(SIX),
                owner_code=str(row['asset_belong_code']),owner_name=owner_names.get(str(row['asset_belong_code']),''),
                in_scope=c['subject_code'] not in excluded))
        normalized[cache_key]=result
        return result

    def snapshot(cutoff, impact):
        output=[]
        for card_id in sorted(set(by_card)|set(masters)):
            past=[e for e in by_card[card_id] if e['key'][2]<cutoff]
            latest_master=masters.get(card_id)
            valid_versions=[m for m in master_versions[card_id] if m['create_time']<cutoff and m['update_time']<cutoff]
            master=max(valid_versions,key=lambda m:m['update_time']) if valid_versions else latest_master
            disposals=[e for e in past if e['key'][1]==3]
            if disposals:
                last_disposal=max(e['rank'] for e in disposals)
                if any(e['rank']>last_disposal and e['key'][1]!=3 for e in past):
                    issue('已处置卡片仍有后续快照','按处置保留余额为零，后续折旧快照不恢复在册',card_id,impact,False)
                continue
            event=max(past,key=lambda e:e['rank']) if past else None
            valid_master=master and master['create_time']<cutoff and master['update_time']<cutoff
            if valid_master and event and master['update_time']<max(r.get('create_time',r['billing_date']) for r in event['rows']):
                valid_master=False
            if not event and not valid_master:
                if master and master['create_time'] < cutoff:
                    issue('历史快照缺失', '已建卡但截止日前无有效主档或业务明细', card_id, impact)
                continue
            entries=event_entries(event,impact) if event else []
            source='历史有效明细';evidence=','.join(r['detail_flow_id'] for r in event['rows']) if event else ''
            if valid_master:
                owners=[s.strip() for s in str(master['asset_belong_code'] or '').split(',') if s.strip()]
                synthetic=[dict(master,card_id=card_id,id=card_id,handle_type=2,billing_date=master['update_time'],
                    detail_flow_id='主档',asset_belong_code=owner) for owner in owners]
                master_entries=event_entries(dict(key=(card_id,2,master['update_time']+'#master'),rows=synthetic),impact) if synthetic else []
                if not synthetic:issue('主档所属为空','无法分配资产金额',card_id,impact)
                if master_entries:
                    # Preserve already split filing rows when the whole-card state agrees.
                    same=(entries and total(entries,'allocated_amount')==total(master_entries,'allocated_amount')
                        and {r['subject_code'] for r in entries}=={r['subject_code'] for r in master_entries}
                        and {r['owner_code'] for r in entries}=={r['owner_code'] for r in master_entries})
                    if not same:
                        entries=master_entries;source='截止日前有效主档'
                        evidence=f"主档更新{master['update_time']}；此前明细{evidence}"
            for r in entries:
                output.append(dict(r,card_code=r.get('asset_card_code') or (master or {}).get('asset_card_code',''),
                    asset_name=r.get('asset_name') or (master or {}).get('asset_name',''),
                    recognized_amount=r['allocated_amount'] if r['in_scope'] else ZERO,
                    snapshot_cutoff=cutoff,source=source,evidence=evidence,
                    temporal_note='主档期后已更新，沿用截止日前有效版本或明细；历史所属生效记录仍待核验' if latest_master and latest_master['update_time']>=cutoff else ''))
        return output

    opening_all=snapshot(start,'期初');closing_all=snapshot(end,'期末')
    opening=[r for r in opening_all if r['in_scope']];closing=[r for r in closing_all if r['in_scope']]
    processed=[];monthly_baseline=[];month_ids={r['card_id'] for r in raw}
    for card_id in sorted(month_ids):
        card_events=[e for e in by_card[card_id] if start<=e['key'][2]<end]
        latest=max(card_events,key=lambda e:e['rank'])
        disposed=any(e['key'][1]==3 and e['key'][2]<end for e in by_card[card_id])
        for event in card_events:
            entries=event_entries(event,'当月明细');by_id={r['id']:r for r in entries}
            for raw_row in event['rows']:
                r=by_id.get(raw_row['id'])
                if r is None:
                    processed.append(dict(raw_row,subject_code='',category_group='',config_id=None,config_name='',amount_field='',
                        original_config_amount=None,owner_divisor=None,allocated_amount=None,allocation_remainder=None,
                        latest_event=event is latest,recognized_amount=None,processing_reason='配置或金额异常，待核验'));continue
                selected=event is latest
                reason=('范围排除' if not r['in_scope'] else '历史已处置，不恢复余额' if disposed
                    else '同卡后续明细替代' if not selected else '纳入期末')
                amount=r['allocated_amount'] if reason=='纳入期末' else ZERO
                processed.append(dict(r,latest_event=selected,recognized_amount=amount,processing_reason=reason))
                if reason=='纳入期末':monthly_baseline.append(dict(r,recognized_amount=amount))

    def group(rows,dimensions,field='recognized_amount'):
        result=defaultdict(lambda:ZERO)
        for r in rows:
            if r[field] is not None:result[tuple(r[k] for k in dimensions)]+=r[field]
        return result

    by_close=defaultdict(list);by_raw=defaultdict(list)
    for r in closing_all:by_close[r['card_id']].append(r)
    for r in monthly_baseline:by_raw[r['card_id']].append(r)
    missing=[];changes=[];adjustments=[]
    for card_id in sorted(set(by_close)|set(by_raw)):
        full=by_close[card_id];base=by_raw[card_id];full_scope=[r for r in full if r['in_scope']]
        old_subjects=group(base,['subject_code']);new_subjects=group(full_scope,['subject_code'])
        if card_id not in month_ids and full_scope:
            first=full_scope[0]
            missing.append(dict(card_id=card_id,card_code=first['card_code'],asset_name=first['asset_name'],
                subject_code=first['subject_code'],category_group=first['category_group'],asset_amount=total(full_scope,'recognized_amount'),
                last_flow_id=first['detail_flow_id'],last_billing_date=first['billing_date'],
                owner_code=','.join(r['owner_code'] for r in full_scope),reason='当月无明细，未处置存量原值结转'))
        changed=card_id in month_ids and dict(old_subjects)!=dict(new_subjects)
        if changed and (full or base):
            first=(full_scope or full or base)[0];old_rows=[r for r in processed if r['card_id']==card_id and r['latest_event'] and r['subject_code']]
            old_sub=old_rows[0]['subject_code'] if old_rows else '';new_sub=first['subject_code']
            changes.append(dict(card_id=card_id,card_code=first.get('card_code',first.get('asset_card_code','')),asset_name=first['asset_name'],
                old_subject=old_sub,subject_code=new_sub,category_group=first['category_group'],
                before_amount=total(old_rows,'allocated_amount'),after_amount=total(full,'allocated_amount'),
                delta=total(full_scope,'recognized_amount')-total(base,'recognized_amount'),
                change_date=masters.get(card_id,{}).get('update_time',''),last_flow_id=old_rows[0]['detail_flow_id'] if old_rows else '',
                reason='原值变更未生成新资产明细' if old_sub==new_sub else '类别转移未体现在当月资产明细',
                voucher_status='待核验',evidence=first['evidence']))
        old_map=group(base,['subject_code','owner_code']);new_map=group(full_scope,['subject_code','owner_code'])
        kind='存量补入' if card_id not in month_ids else '原值或类别变更' if changed else '所属调整'
        for key in sorted(set(old_map)|set(new_map)):
            delta=new_map[key]-old_map[key]
            if delta:
                first=(full_scope or base)[0]
                adjustments.append(dict(card_id=card_id,card_code=first.get('card_code',first.get('asset_card_code','')),
                    asset_name=first['asset_name'],subject_code=key[0],owner_code=key[1],owner_name=owner_names.get(key[1],''),
                    delta=delta,kind=kind,evidence=first.get('evidence',first.get('detail_flow_id','')),
                    voucher_status='不适用' if kind=='存量补入' else '待核验'))

    ledger=[];seen_balances=set()
    for raw_balance in extract['results'][2]['rows']:
        if not (raw_balance['fiscal_period']==fiscal_period and raw_balance['subject_code'].startswith('1601.')
            and raw_balance['subject_code'] not in excluded and raw_balance['org_code']==org_code
            and raw_balance['account_book_code']==account_book_code and raw_balance['currency_code']==currency):continue
        if raw_balance['balance_id'] in seen_balances:
            issue('财务余额记录重复',raw_balance['balance_id'],impact='财务');continue
        seen_balances.add(raw_balance['balance_id']);r=dict(raw_balance)
        for target, source in (('start_net', 'start'), ('end_net', 'end'), ('movement_net', 'current')):
            try:
                r[target] = number(r.get(source + '_debit')) - number(r.get(source + '_credit'))
            except (ValueError, ArithmeticError) as error:
                issue('财务金额缺失', f"{r['balance_id']} / {target}: {error}", impact='财务')
                r[target] = None
        r['accounting_dimension'] = r['accounting_dimension'] or ''
        r['owner_code']=r['accounting_dimension'][4:] if r['accounting_dimension'].startswith('2_&_') else r['accounting_dimension']
        if not r['accounting_dimension'].startswith('2_&_'):issue('财务核算维度无法匹配',r['accounting_dimension'],impact='所属')
        ledger.append(r)
    if not ledger:issue('财务余额缺失',f'{fiscal_period} / {org_code} / {currency}',impact='财务')
    opening_available=not any(i['blocking'] and i['impact']=='期初' for i in issues)
    closing_available=not any(i['blocking'] and i['impact']=='期末' for i in issues)
    raw_available=not any(i['blocking'] and i['impact']=='当月明细' for i in issues)
    op=group(opening,['subject_code']);cl=group(closing,['subject_code']);rb=group(monthly_baseline,['subject_code'])
    supplements=group(adjustments,['subject_code'],'delta');financial=defaultdict(list)
    for r in ledger:financial[r['subject_code']].append(r)
    balance_summary=[]
    for (sub,) in sorted(set(op)|set(cl)|set(rb)|{(s,) for s in financial}):
        fr=financial[sub]
        fs, fe, fm = [total(fr, field) if fr and all(r[field] is not None for r in fr) else None
                      for field in ('start_net', 'end_net', 'movement_net')]
        if not fr:issue('科目财务余额缺失',sub,impact='财务')
        od=op[(sub,)]-fs if fs is not None and opening_available else None
        ed=cl[(sub,)]-fe if fe is not None and closing_available else None
        movement=cl[(sub,)]-op[(sub,)] if opening_available and closing_available else None
        balance_summary.append(dict(subject_code=sub,category_group=subject_names.get(sub,''),business_start=op[(sub,)] if opening_available else None,finance_start=fs,
            opening_difference=od,business_end=cl[(sub,)] if closing_available else None,finance_end=fe,ending_difference=ed,
            business_movement=movement,finance_movement=fm,movement_difference=movement-fm if fm is not None and movement is not None else None,
            raw_business=rb[(sub,)] if raw_available else None,raw_difference=rb[(sub,)]-fe if fe is not None and raw_available else None,
            explained_amount=supplements[(sub,)] if raw_available and closing_available else None,unexplained_difference=ed,finance_rollforward_difference=fe-fs-fm if all(v is not None for v in (fe, fs, fm)) else None,
            end_status='待核验' if ed is None else '核平' if cents(ed)==0 else '存在差异',
            start_status='待核验' if od is None else '核平' if cents(od)==0 else '存在差异'))
    co=group(closing,['subject_code','owner_code']);ro=group(monthly_baseline,['subject_code','owner_code'])
    oo=group(opening,['subject_code','owner_code'])
    so=group(adjustments,['subject_code','owner_code'],'delta');fo=group(ledger,['subject_code','owner_code'],'end_net')
    fso=group(ledger,['subject_code','owner_code'],'start_net');fmo=group(ledger,['subject_code','owner_code'],'movement_net');owners=[]
    # Include opening-only owners: their closing balance may be zero while
    # their current-period outgoing movement is material.
    for key in sorted(set(co)|set(ro)|set(fo)|set(oo)|set(fso)|set(fmo)):
        fr = financial[key[0]]
        def available(field):
            return bool(fr) and all(r[field] is not None for r in fr)
        f=fo[key] if available('end_net') else None
        diff=co[key]-f if f is not None and closing_available else None
        bs=oo[key] if opening_available else None
        fs=fso[key] if available('start_net') else None
        fm=fmo[key] if available('movement_net') else None
        od=bs-fs if bs is not None and fs is not None else None
        bm=co[key]-oo[key] if closing_available and opening_available else None
        md=bm-fm if bm is not None and fm is not None else None
        owners.append(dict(subject_code=key[0],category_group=subject_names.get(key[0],''),owner_code=key[1],owner_name=owner_names.get(key[1],''),
            raw_business=ro[key] if raw_available else None,supplement=so[key] if raw_available and closing_available else None,
            business_amount=co[key] if closing_available else None,finance_amount=f,difference=diff,
            business_start=bs,finance_start=fs,opening_difference=od,business_movement=bm,finance_movement=fm,movement_difference=md,
            temporal_note='按截止日前证据重建；历史所属生效记录仍待核验',
            start_status='待核验' if od is None else '核平' if od==0 else '存在差异',
            movement_status='待核验' if md is None else '核平' if md==0 else '存在差异',
            status='待核验' if diff is None else '核平' if diff==0 else '存在差异'))
    oc=group(opening,['card_id','subject_code','owner_code']);cc=group(closing,['card_id','subject_code','owner_code']);movements=[]
    for key in sorted(set(oc)|set(cc)):
        delta=cc[key]-oc[key]
        if delta:
            card=masters.get(key[0],{})
            movements.append(dict(card_id=key[0],card_code=card.get('asset_card_code',''),asset_name=card.get('asset_name',''),
                subject_code=key[1],owner_code=key[2],owner_name=owner_names.get(key[2],''),opening_amount=oc[key],closing_amount=cc[key],delta=delta,
                voucher_status='待核验',basis='期末减期初；不是逐笔凭证匹配'))
    totals=dict(raw_business=total(monthly_baseline,'recognized_amount') if raw_available else None,
        business_month_start=total(opening,'recognized_amount') if opening_available else None,
        business_month_end=total(closing,'recognized_amount') if closing_available else None,
        finance_start=total(ledger,'start_net') if ledger and all(r['start_net'] is not None for r in ledger) else None,
        finance_end=total(ledger,'end_net') if ledger and all(r['end_net'] is not None for r in ledger) else None,
        finance_movement=total(ledger,'movement_net') if ledger and all(r['movement_net'] is not None for r in ledger) else None,
        missing=total(missing,'asset_amount'),changes=total(changes,'delta'),owner_difference_groups=sum(r['status']!='核平' for r in owners))
    totals['raw_difference']=totals['raw_business']-totals['finance_end'] if totals['finance_end'] is not None and raw_available else None
    totals['explained_amount']=total(adjustments,'delta') if raw_available and closing_available else None
    totals['unexplained_difference']=totals['business_month_end']-totals['finance_end'] if totals['finance_end'] is not None and closing_available else None
    totals['opening_difference']=totals['business_month_start']-totals['finance_start'] if totals['finance_start'] is not None and opening_available else None
    totals['business_movement']=totals['business_month_end']-totals['business_month_start'] if opening_available and closing_available else None
    totals['movement_difference']=totals['business_movement']-totals['finance_movement'] if totals['finance_movement'] is not None and totals['business_movement'] is not None else None
    totals['ending_subject_difference_groups']=sum(r['end_status']!='核平' for r in balance_summary)
    totals['ending_absolute_difference']=sum((abs(r['ending_difference']) for r in balance_summary if r['ending_difference'] is not None),ZERO)
    totals['owner_groups']=len(owners)
    totals['owner_movement_difference_groups']=sum(r['movement_status']!='核平' for r in owners)
    totals['owner_opening_difference_groups']=sum(r['start_status']!='核平' for r in owners)
    complete=not any(i['blocking'] for i in issues)
    all_equal=(balance_summary and all(r['end_status']=='核平' and r['start_status']=='核平' and cents(r['movement_difference'])==0
        and cents(r['finance_rollforward_difference'])==0 for r in balance_summary)
        and all(r['status']=='核平' and r['movement_status']=='核平' and r['start_status']=='核平' for r in owners))
    status='待核验' if not complete else '核平' if all_equal and not changes else '存在差异或待核验项'
    return dict(rule_version='asset-balance-v4-all-assets' if not excluded else 'asset-balance-v3-owner',month=month,fiscal_period=fiscal_period,account_set=account_set,org_code=org_code,
        currency=currency,excluded_subjects=sorted(excluded),queried_at=extract.get('queried_at'),audit_queried_at=audit.get('queried_at'),
        config_basis='用户确认按当前配置；本次配置及取数时间随结果冻结',overall_status=status,processed=processed,
        opening_snapshot=opening,closing_snapshot=closing,balance_summary=balance_summary,owners=owners,missing=missing,changes=changes,
        adjustments=adjustments,movements=movements,issues=issues,ledger=ledger,
        configs=[{k:v for k,v in c.items() if not k.startswith('_')} for c in configs],type_counts=dict(Counter(r['handle_type'] for r in raw)),totals=totals,
        limitations=['期初与期末按历史明细和截止日前有效主档重建，尚无系统冻结的月末快照',
            '逐卡变更记录及凭证关联尚未提取，金额一致不代表凭证生成流程已修复',
            '部分卡片主档期后更新，历史所属生效记录仍需核验'])
