"""Generate review tables and SVGs from traced transitions (Python 3.9+)."""
import argparse
from html import escape
import json
from pathlib import Path
import re
from state_flow import render, require

FIELDS = ('from', 'role', 'action', 'when', 'to', 'result')
CODE = {'frontend', 'backend'}


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def cell(value):
    return escape(str(value)).replace('|', '&#124;').replace('\n', '<br>')


def build(data):
    mode, name, sources = data['mode'], data['object'], data['sources']
    require(mode in ('new', 'change', 'current') and nonempty(name), '请填写对象和任务类型')
    needed = set(data.get('required', ['frontend', 'backend']))
    require('backend' in needed and needed <= CODE, '已有功能至少核对后端')
    if mode != 'new' and 'frontend' not in needed:
        require(nonempty(data.get('backendOnly')), '请说明为何无前端入口')
    for key, source in sources.items():
        require(source['kind'] in CODE | {'requirement','prototype','document','decision'} and
                nonempty(source['ref']), '缺少来源类型或定位 '+key)
        if source['kind'] in CODE:
            require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', source.get('commit','')), '缺少完整提交号 '+key)
    before, after = data.get('before', {}), data.get('after', {})
    require((mode != 'new' or not before) and (mode != 'current' or not after), '版本与任务类型不符')
    require(before or after, '至少提供一条已知规则')
    gaps = list(data.get('gaps', []))
    if mode == 'change' and not before:
        gaps.append('缺现状，无法判定增删改')
    if mode != 'new' and not data.get('baseline'):
        gaps.append('缺基线说明')
    if mode == 'change' and not after and not data.get('removeAll'):
        gaps.append('缺调整后规则')
    removed = data.get('removedRefs', {})
    if mode == 'change':
        for key in before.keys() - after.keys():
            ids = removed.get(key, [])
            if not ids or any(i not in sources for i in ids) or not any(
                    sources[i]['kind'] in ('requirement', 'decision') for i in ids):
                gaps.append(key+' 缺删除依据')
    for stage, rows in [('before',before), ('after',after)]:
        for key, row in rows.items():
            require(nonempty(key) and all(nonempty(row.get(f)) for f in FIELDS), '流转字段缺失 '+key)
            require(row.get('refs') and all(k in sources for k in row['refs']), '来源缺失 '+key)
            kinds = {sources[k]['kind'] for k in row['refs']}
            if stage == 'before' and not needed <= kinds:
                gaps.append(key+' 缺代码依据 '+','.join(sorted(needed-kinds)))
            if stage == 'after' and not kinds.intersection({'requirement','decision'}) and (
                    key not in before or signature(before[key]) != signature(row)):
                gaps.append(key+' 缺需求或产品确认依据')
            if any('待确认' in row[f] for f in FIELDS):
                gaps.append(key+' 有待确认项')
            if row.get('blocked'):
                require(row['from']==row['to'], '拦截时状态必须不变 '+key)
    partial = bool(gaps)
    prototype_only = bool(before) and all(
        sources[k]['kind']=='prototype' for r in before.values() for k in r['refs'])
    title = name+'状态流转'+('（局部草图，待核实）' if partial else '（评审稿）')
    table = ['# '+cell(title), '', '基线　'+cell(data.get('baseline') or '未指定')]
    if data.get('backendOnly'):
        table.append('仅后台　'+cell(data['backendOnly']))
    table.extend('- '+cell(g) for g in gaps)
    table += ['', '|版本|路径|变化|原状态|角色|动作|条件|目标状态或结果|联动或拦截|依据|',
              '|---|---|---|---|---|---|---|---|---|---|---|']
    files = {}
    for stage, rows in [('before',before), ('after',after)]:
        if not rows:
            continue
        if stage == 'before':
            label = '原型演示' if prototype_only else ('现状线索' if partial else '代码现状')
        else:
            label = '新功能' if mode=='new' else '拟调整'
        edges, used, notes = [], set(), []
        nodes = data.get(stage+'Nodes', data.get('nodes', {}))
        for key, row in rows.items():
            if mode == 'current':
                diff = '待核' if partial else '现状'
            elif partial and mode == 'change':
                diff = '待比对'
            elif key not in before:
                diff = '新增'
            elif key not in after:
                diff = '删除'
            elif signature(before[key]) != signature(after[key]):
                diff = '变更'
            else:
                diff = '沿用'
            refs = list(row['refs'])
            if mode == 'change' and key not in after:
                refs.extend(removed.get(key, []))
            values = [label,key,diff]+[row[f] for f in FIELDS]+[', '.join(refs)]
            table.append('|'+'|'.join(map(cell,values))+'|')
            if row.get('blocked'):
                notes.append('- '+cell(key+' '+diff+' · '+row['when']+' → '+row['result']+'，状态不变'))
                continue
            used.update([row['from'], row['to']])
            mark = diff+' ' if diff in ('新增','删除','变更') and mode=='change' else ''
            edges.append([row['from'],row['to'],row['role'],mark+row['action'],row.get('layout',{})])
        caption = title+' · '+label
        if edges:
            spec = dict(title=caption,nodes={n:[n]+nodes[n] for n in sorted(used)},edges=edges)
            svg = render(spec)
            x,y = map(int,re.search(r'viewBox="(-?\d+) (-?\d+)',svg).groups())
            head = f'<text x="{x+12}" y="{y+17}" font-size="13" fill="#34475b">{escape(label+(" · 局部草图，待核实" if partial else " · 评审稿"))}</text>'
            files[stage+'.svg'] = svg.replace('<g font-family=',head+'<g font-family=',1)
        files[stage+'.notes'] = ['','## '+cell(caption),'']+(
            [f'![{cell(caption)}]({stage}.svg)',''] if edges else [])+notes
    for stage in ('before','after'):
        table.extend(files.pop(stage+'.notes',[]))
    table.extend(['','## 依据',''])
    for key, source in sources.items():
        table.append('- '+cell(' '.join([key,source['kind'],source['ref'],source.get('commit','')]).strip()))
    files['review.md'] = '\n'.join(table)+'\n'
    return files, partial


def signature(row):
    return tuple(row[f] for f in FIELDS)+(bool(row.get('blocked')),)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('target',type=Path,help='new directory')
    args=parser.parse_args()
    files, partial=build(json.loads(args.source.read_text(encoding='utf-8-sig')))
    args.target.mkdir(parents=True,exist_ok=False)
    for name, content in files.items():
        (args.target/name).write_text(content,encoding='utf-8')
    print('局部草图，待核实' if partial else '评审稿，需人工核实依据与图文')
