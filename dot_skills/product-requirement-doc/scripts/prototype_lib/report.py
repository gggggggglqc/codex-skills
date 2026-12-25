"""Human-readable lineage index, generated from the structured catalog."""
from .catalog import read_events, state_for, validated_events
from .versions import check_version, versions


def cell(value):
    return str(value or '—').replace('|', '\\|').replace('\n', ' ').replace('\r', ' ')


def render(repo):
    lines = ['# 产品原型版本台账', '', '关系：需求 → 原型项目 → 原型版本 → 前端基线 → 研发实现 → 上线记录。', '',
             '本台账由登记数据生成；来源锚点是本地核查记录，不代表最新线上版本。', '', '## 前端与实现代码来源', '',
             '| 来源编号 | 名称 | 类型 | 登记锚点提交 |', '| --- | --- | --- | --- |']
    sources = repo.items('sources')
    for source in sources:
        lines.append('| ' + ' | '.join(cell(source[x]) for x in ('id', 'name', 'kind', 'anchor_commit')) + ' |')
    if not sources:
        lines.append('| 尚未登记 | — | — | — |')
    lines += ['', '## 原型版本关联', '', '| 项目 | 版本 | 上一版 | 需求 | 前端基线 | 状态 | 实现记录 | 变更说明 |',
              '| --- | --- | --- | --- | --- | --- | --- | --- |']
    count = 0
    events = read_events(repo)
    path = repo.path('prototypes')
    projects = sorted(path.iterdir()) if path.exists() else []
    for p in projects:
        project = repo.read(f'prototypes/{p.name}/project.json')
        for version in versions(repo, p.name):
            data = repo.read(f'prototypes/{p.name}/versions/{version}/version.json')
            implementations = [x for x in events if x['project_id'] == p.name
                               and x['version'] == version and x['type'] == 'implemented']
            impl = '; '.join(f'{x["id"]}: {x["implementation"]["source_id"]}@{x["implementation"]["commit"]}'
                             for x in implementations)
            reqs = [repo.find('requirements', key) for key in data['requirements']]
            req_text = '; '.join(f'{r["id"]} {r["title"]}' for r in reqs)
            baseline = f'{data["baseline"]["source_id"]}@{data["baseline"]["commit"]}'
            link = f'[{version}](../prototypes/{p.name}/versions/{version}/CHANGELOG.md)'
            row = [project['name'] + ' (' + p.name + ')', link, data['parent_version'], req_text,
                   baseline, state_for(events, p.name, version), impl, data['summary']]
            lines.append('| ' + ' | '.join(cell(x) for x in row) + ' |')
            count += 1
    if not count:
        lines.append('| 尚无正式原型版本 | — | — | — | — | — | — | — |')
    lines += ['', '## 评审、实现与上线事件', '', '| 事件 | 原型版本 | 类型 | 记录人 | 证据来源 | 说明 |',
              '| --- | --- | --- | --- | --- | --- |']
    for event in events:
        row = [event['id'], event['project_id'] + '@' + event['version'], event['type'],
               event['actor'], event['reference'], event['note']]
        lines.append('| ' + ' | '.join(cell(x) for x in row) + ' |')
    if not events:
        lines.append('| 尚无事件记录 | — | — | — | — | — |')
    lines += ['', '## 历史原型待核', '', '| 编号 | 名称 | 版本标识 | 前端基线 | 纳管状态 | 含真实数据快照 |',
              '| --- | --- | --- | --- | --- | --- |']
    legacy = repo.items('legacy')
    for item in legacy:
        row = [item['id'], item['name'], item['version_label'], item['baseline_status'],
               '未导入' if not item['imported'] else '已导入', '是' if item['contains_real_data_snapshots'] else '否']
        lines.append('| ' + ' | '.join(cell(x) for x in row) + ' |')
    if not legacy:
        lines.append('| 尚无历史登记 | — | — | — | — | — |')
    return '\n'.join(lines) + '\n'


def report(repo, args):
    path = repo.path('prototypes')
    if path.exists():
        for project in path.iterdir():
            for version in versions(repo, project.name):
                check_version(repo, project.name, version)
    validated_events(repo, check_code=False)
    markdown = render(repo)
    if args.write:
        repo.change({'docs/版本台账.md': markdown.encode()}, 'docs: refresh prototype lineage index')
    return {'path': 'docs/版本台账.md', 'markdown': markdown}
