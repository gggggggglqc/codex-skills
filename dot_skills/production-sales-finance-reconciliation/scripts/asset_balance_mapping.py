"""Resolve balance fields without treating transfer-in/out legs as two stocks."""
import json

def matches(config,row):
    if row['asset_category_id'] not in config['asset_category_ids'].split(','):return False
    groups=json.loads(config.get('asset_belong_pojo') or '[]')
    owner=str(row.get('owner_code',row.get('asset_belong_code','')))
    return not groups or any(g['assetBelongType']=='DEPARTMENT' and row.get('asset_belong_type',2)==2
        and any(str(x['assetBelongCode'])==owner for x in g['assetBelongDetailList']) for g in groups)

def candidates(configs,row,root):
    field=2 if root=='1601' else 3
    rows=[c for c in configs if (c.get('subject_code') or '').startswith(root+'.')
          and (c.get('amount_field')==field if root=='1602' or c['handle_type']==5 else c.get('amount_field') in (1,2,3,4,5,6))
          and c.get('is_last_level')==1 and c['handle_type'] in (1,3,5) and matches(c,row)]
    preferred=[row.get('handle_type')] if row.get('handle_type') in (1,3,5) else []
    preferred += [1,3,5] if root=='1601' else [3,1,5]
    for kind in dict.fromkeys(preferred):
        applicable=[c for c in rows if c['handle_type']==kind]
        if not applicable:continue
        # Two legs inside one transfer template describe one balance subject.
        # Different templates remain distinct so ambiguous coverage stays visible.
        distinct={}
        for c in applicable:distinct.setdefault((c['config_id'],c['subject_code'],c['amount_field']),c)
        return list(distinct.values())
    return []
