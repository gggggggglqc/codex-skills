"""Build a local product Master annotation projection. No network or repository writes."""
import argparse
import json
from pathlib import Path


def check(test, message):
    if not test:
        raise ValueError(message)


def required(obj, *keys):
    for key in keys:
        value = obj.get(key)
        check(isinstance(value, str) and value and value.strip() == value, '缺少有效的 ' + key)


def pair(obj):
    required(obj, 'project_id', 'version')
    check('@' not in obj['project_id'] + obj['version'], '项目名或原型版本含 @')
    return obj['project_id'] + '@' + obj['version']


def project(manifest, events):
    scope = manifest['projects']
    check(isinstance(scope, list) and scope and len(scope) == len(set(scope))
          and all(isinstance(s, str) and s.strip() == s and s for s in scope), '请列明不重复的项目范围')
    batches = {}
    for batch in manifest['batches']:
        ref = pair(batch)
        check(batch['project_id'] in scope, '超出项目范围 ' + ref)
        if ref in batches:
            check(batches[ref] == batch, '同一冻结版存在不同变更 ' + ref)
        batches[ref] = batch

    # Resolve withdrawals before replay. The ledger order, not version strings, is authoritative.
    decisions, releases, seen = {}, {}, {}
    for i, event in enumerate(events):
        if event['project_id'] not in scope:
            continue
        ref = pair(event)
        required(event, 'id', 'type')
        eid = event['id']
        if eid in seen:
            check(seen[eid] == event, '事件编号冲突 ' + eid)
            continue
        seen[eid] = event
        action = event['type']
        check(action in ('review-approved','review-changes','implemented','released'),
              '无法识别的事件，请先核实 ' + eid)
        if action in ('review-approved', 'review-changes'):
            required(event, 'reference', 'recorded_at')
            decisions[ref] = (i, event)
        elif action == 'released':
            required(event, 'reference', 'recorded_at')
            releases[ref] = (i, eid)

    current, last, history, ignored = {}, {}, [], []
    for ref, (i, event) in sorted(decisions.items(), key=lambda it: it[1][0]):
        if event['type'] != 'review-approved':
            continue
        check(ref in batches, '通过版缺少变更清单，不能保证继承完整 ' + ref)
        batch = batches[ref]
        required(batch, 'release', 'requirement', 'owner')
        edits = batch['changes']
        check(isinstance(edits, list), 'changes 应为数组')
        touched = set()
        for edit in edits:
            required(edit, 'key', 'op')
            key, op = edit['key'], edit['op']
            parts = key.split('/')
            check(len(parts) == 4 and all(p and p == p.strip() for p in parts),
                  '批注编号应为 产品/页面/类型/对象 ' + key)
            check(key not in touched, '同一版本重复修改 ' + key)
            touched.add(key)
            check(op in ('add','update','delete'), '操作无效 ' + key)
            check('base' in edit, '缺少基准版本 ' + key)
            expected = last.get(key)
            check(edit['base'] == expected,
                  f'批注冲突 {key}（{ref} 基于 {edit["base"]}，当前 {expected}），请产品确认')
            before = current.get(key)
            check((op == 'add') == (before is None), '新增、修改或删除与现状不符 ' + key)
            after = None
            if op != 'delete':
                required(edit, 'label', 'text')
                release_idx, release_id = releases.get(ref, (-1, None))
                after = dict(key=key, label=edit['label'], text=edit['text'], source=ref,
                             release=batch['release'], requirement=batch['requirement'],
                             owner=batch['owner'], approved_at=event['recorded_at'],
                             approval=event['id'], release_event=release_id if release_idx > i else None)
                current[key] = after
            else:
                del current[key]
            last[key] = ref
            history.append(dict(source=ref, release=batch['release'], requirement=batch['requirement'],
                                owner=batch['owner'], approval=event['id'], approved_at=event['recorded_at'],
                                key=key, op=op, before=before, after=after))
    for ref in batches:
        if ref not in decisions or decisions[ref][1]['type'] != 'review-approved':
            ignored.append(ref)
    return dict(projects=scope, current=current, last=last, history=history, excluded=ignored)


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), 'JSON 存在重复键')
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('events', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.manifest.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
        events = [json.loads(line, object_pairs_hook=unique) for line in
                  args.events.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
        result = project(data, events)
        content = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
        with args.output.open('x', encoding='utf8') as stream:
            stream.write(content)
        print('有效批注', len(result['current']), '已合入变更', len(result['history']),
              '未纳入版本', len(result['excluded']))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
