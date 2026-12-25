"""Source, requirement, prototype project and legacy provenance records."""
from pathlib import Path
import json
import re
from .core import encoded, git, identifier, relative_path, require, stamp


def add_item(repo, catalog, record, config=None):
    items = repo.items(catalog)
    require(not any(x['id'] == record['id'] for x in items), 'duplicate', '编号已经登记，不能覆盖。')
    changes = {f'registry/{catalog}.json': encoded({'schema_version': 1, 'items': items + [record]})}
    if config is not None:
        changes['local.config.json'] = encoded(config)
    repo.change(changes, f'catalog: register {catalog}/{record["id"]}')
    return record


def source_add(repo, args):
    identifier(args.id, slug=True)
    require(not any(x['id'] == args.id for x in repo.items('sources')), 'duplicate', '来源编号已登记。')
    path = Path(args.path).resolve()
    anchor = git(path, 'rev-parse', 'HEAD^{commit}').stdout.strip()
    require(not git(path, 'status', '--porcelain').stdout.strip(), 'dirty_source', '来源仓库有未提交修改。')
    config = repo.config()
    config['sources'][args.id] = str(path)
    return add_item(repo, 'sources', {'id': args.id, 'name': args.name, 'kind': args.kind,
                    'anchor_commit': anchor, 'observed_at': stamp()}, config)


def source_bind(repo, args):
    record = repo.find('sources', args.id)
    path = Path(args.path).resolve()
    obj = git(path, 'cat-file', '-t', record['anchor_commit'], check=False)
    require(obj.returncode == 0 and obj.stdout.strip() == 'commit', 'wrong_source', '仓库身份不匹配。')
    config = repo.config()
    config['sources'][args.id] = str(path)
    repo.change({'local.config.json': encoded(config)}, f'local: bind {args.id}')
    return {'source_id': args.id, 'bound': True}


def requirement_add(repo, args):
    identifier(args.id)
    require(bool(args.title.strip()), 'invalid_requirement', '需求标题不能为空。')
    return add_item(repo, 'requirements', {'id': args.id, 'title': args.title,
                    'external_url': args.url, 'external_reference_status': '已提供' if args.url else '待补',
                    'created_at': stamp()})


def project_add(repo, args):
    identifier(args.id, slug=True)
    path = f'prototypes/{args.id}/project.json'
    require(not repo.path(path).exists(), 'duplicate', '原型项目已存在。')
    for key in args.requirement:
        repo.find('requirements', key)
    baseline = repo.baseline(args.source, args.commit, args.page, clean=True)
    for include in args.include:
        relative_path(include)
    record = {'id': args.id, 'name': args.name, 'domain': args.domain,
              'requirements': sorted(set(args.requirement)), 'baseline': baseline,
              'snapshot_includes': sorted(set(args.include)), 'data_policy': 'synthetic',
              'tech_stack': {'vue': '2.7.16', 'ant_design_vue': '1.7.8'}, 'created_at': stamp()}
    repo.change({path: encoded(record)}, f'project: register {args.id}')
    return record


def legacy_add(repo, args):
    identifier(args.id, slug=True)
    path = Path(args.path).resolve()
    require(path.is_dir(), 'invalid_legacy', '历史原型来源目录不存在。')
    config = repo.config()
    config['legacy'][args.id] = str(path)
    return add_item(repo, 'legacy', {'id': args.id, 'name': args.name,
                    'version_label': 'legacy-unversioned', 'baseline': None,
                    'baseline_status': '待核实', 'contains_real_data_snapshots': args.contains_real_data,
                    'imported': False, 'observed_at': stamp()}, config)


EVENT_STATUS = {'review-approved': '评审通过', 'review-changes': '需修改',
                'implemented': '已实现', 'released': '已上线'}


def read_events(repo):
    return [json.loads(line) for line in repo.path('registry/events.jsonl').read_text(encoding='utf-8').splitlines()
            if line.strip()]


def state_for(records, project_id, version):
    matching = [x for x in records if x['project_id'] == project_id and x['version'] == version]
    return EVENT_STATUS[matching[-1]['type']] if matching else '待评审'


def check_transition(records, record):
    status = state_for(records, record['project_id'], record['version'])
    if record['type'] == 'implemented':
        require(status in ('评审通过', '已实现', '已上线'), 'invalid_event', '先记录实际评审通过，再关联实现。')
    if record['type'] == 'released':
        require(status in ('已实现', '已上线'), 'invalid_event', '先登记评审及代码实现，再记录上线。')


def check_implementation(repo, source_id, commit, pages):
    require(bool(re.fullmatch(r'[0-9a-f]{40}', commit or '')), 'invalid_commit', '实现记录需要完整代码提交号。')
    path = repo.source(source_id)
    obj = git(path, 'cat-file', '-t', commit, check=False)
    require(obj.returncode == 0 and obj.stdout.strip() == 'commit', 'invalid_commit', '实现提交不存在。')
    if pages:
        repo.baseline(source_id, commit, pages)
    return {'source_id': source_id, 'commit': commit, 'pages': pages or []}


def validated_events(repo, check_code=True):
    from .versions import check_version, project
    path = 'registry/events.jsonl'
    current = repo.path(path).read_text(encoding='utf-8')
    history = git(repo.root, 'log', '--reverse', '--format=%H', '--', path).stdout.splitlines()
    prior = ''
    for commit in history:
        saved = git(repo.root, 'show', f'{commit}:{path}').stdout
        require(saved.startswith(prior), 'tampered_events', '历史事件被删除或改写，应追加更正记录。')
        prior = saved
    require(current == prior, 'tampered_events', '事件文件存在未提交的更改。')
    seen = set()
    accepted = []
    for record in read_events(repo):
        identifier(record['id'])
        require(record['id'] not in seen, 'duplicate', '事件编号重复。')
        require(record['type'] in EVENT_STATUS and all(isinstance(record.get(k), str) and record[k].strip()
                for k in ('actor', 'note', 'reference', 'recorded_at')), 'invalid_event', '事件证据不完整。')
        project(repo, record['project_id'])
        check_version(repo, record['project_id'], record['version'])
        check_transition(accepted, record)
        if record['type'] == 'implemented':
            impl = record.get('implementation')
            require(bool(impl), 'invalid_event', '实现事件缺少代码关联。')
            if check_code:
                check_implementation(repo, impl['source_id'], impl['commit'], impl['pages'])
        seen.add(record['id'])
        accepted.append(record)
    return accepted


def event(repo, args):
    from .versions import project, check_version
    identifier(args.event_id)
    project(repo, args.project_id)
    check_version(repo, args.project_id, args.version)
    records = validated_events(repo)
    require(not any(x['id'] == args.event_id for x in records), 'duplicate', '事件编号已使用。')
    require(all(x.strip() for x in (args.actor, args.note, args.reference)),
            'invalid_event', '请填写实际记录人、结论说明和证据来源。')
    record = {'id': args.event_id, 'project_id': args.project_id, 'version': args.version,
              'type': args.type, 'actor': args.actor, 'note': args.note,
              'reference': args.reference, 'recorded_at': stamp()}
    check_transition(records, record)
    if args.type == 'implemented':
        require(bool(args.source and args.commit), 'invalid_event', '实现事件需要已登记来源和精确提交号。')
        record['implementation'] = check_implementation(repo, args.source, args.commit, args.page)
    else:
        require(not any((args.source, args.commit, args.page)), 'invalid_event', '代码提交参数仅用于实现事件。')
    old = repo.path('registry/events.jsonl').read_bytes()
    line = (json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
    repo.change({'registry/events.jsonl': old + line}, f'event: {args.project_id} {args.version} {args.type}')
    return record
