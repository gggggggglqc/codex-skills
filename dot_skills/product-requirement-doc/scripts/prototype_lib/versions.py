"""Immutable Vue source snapshots, Git tags, comparisons and safe restoration."""
import difflib
import hashlib
import json
from pathlib import Path
import re
import shutil
from .core import encoded, git, identifier, relative_path, require, stamp

ALLOWED_EXTENSIONS = {'.vue', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.css', '.less',
                      '.scss', '.sass', '.json', '.html', '.md', '.svg', '.png', '.jpg',
                      '.jpeg', '.webp', '.gif', '.ico', '.woff', '.woff2', '.py', '.patch'}
ALLOWED_LOCKFILES = {'pnpm-lock.yaml'}
BLOCKED_NAMES = {'node_modules', 'vendor', 'dist', 'build', '__pycache__', 'outputs',
                 'credentials.json', 'auth.json', 'local.config.json'}


def check_snapshot_name(value):
    name = value.lower()
    require(not name.startswith('.') and name not in BLOCKED_NAMES
            and not name.startswith(('trial', 'private', 'credentials')),
            'invalid_snapshot', f'不纳入依赖、凭据或试运行数据路径: {value}')


def version_number(value):
    require(bool(re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value)),
            'invalid_version', '版本号应为 0.1.0 形式。')
    return tuple(map(int, value.split('.')))


def project(repo, project_id):
    identifier(project_id, slug=True)
    require(not any(x['id'] == project_id for x in repo.items('legacy')),
            'unverified_baseline', '历史原型基线未核实，不能直接冻结为正常评审版本。')
    path = f'prototypes/{project_id}/project.json'
    require(repo.path(path).is_file(), 'unknown_project', '原型项目尚未登记。')
    return repo.read(path)


def version_root(project_id, version):
    identifier(project_id, slug=True)
    version_number(version)
    return f'prototypes/{project_id}/versions/{version}'


def tag_name(project_id, version):
    version_root(project_id, version)
    return f'prototype/{project_id}/v{version}'


def versions(repo, project_id):
    path = repo.path(f'prototypes/{identifier(project_id, slug=True)}/versions')
    if not path.exists():
        return []
    names = [p.name for p in path.iterdir()]
    for name in names:
        version_number(name)
        require((path / name).is_dir() and not (path / name).is_symlink(),
                'tampered_version', '版本目录不正确。')
    return sorted(names, key=version_number)


def collect_snapshot(repo, data):
    workspace = repo.path(f'prototypes/{data["id"]}/workspace')
    require(workspace.is_dir(), 'invalid_snapshot', '原型工作区不存在。')
    files = {}

    def visit(path):
        require(not path.is_symlink(), 'invalid_snapshot', '快照中不能包含软链接。')
        check_snapshot_name(path.name)
        if path.is_dir():
            for child in sorted(path.iterdir()):
                visit(child)
        else:
            require(path.is_file() and (path.suffix.lower() in ALLOWED_EXTENSIONS or path.name in ALLOWED_LOCKFILES),
                    'invalid_snapshot', f'不支持纳入此类文件: {path.name}')
            require(path.stat().st_size <= 20 * 1024 * 1024,
                    'invalid_snapshot', '单个原型文件超过 20 MiB。')
            key = path.relative_to(workspace).as_posix()
            files[key] = path.read_bytes()

    for include in data['snapshot_includes']:
        relative_path(include)
        path = workspace / include
        require(path.exists() or path.is_symlink(), 'invalid_snapshot', f'快照白名单路径缺失: {include}')
        # Check every ancestor before entering an explicitly included nested path.
        current = workspace
        for part in Path(include).parts:
            current = current / part
            require(not current.is_symlink(), 'invalid_snapshot', '白名单路径不能经过软链接。')
            check_snapshot_name(part)
        visit(path)
    require(files and any(p.endswith('.vue') for p in files),
            'invalid_snapshot', '快照至少需要一个 Vue 单文件组件。')
    require(sum(len(x) for x in files.values()) <= 200 * 1024 * 1024,
            'invalid_snapshot', '原型快照超过 200 MiB。')
    return files


def check_version(repo, project_id, version):
    root = version_root(project_id, version)
    require(repo.path(root + '/version.json').is_file(), 'unknown_version', '原型版本不存在。')
    data = repo.read(root + '/version.json')
    require(data.get('schema_version') == 1 and data.get('project_id') == project_id
            and data.get('version') == version and isinstance(data.get('files'), dict),
            'tampered_version', '版本登记信息不一致。')
    parent = data.get('parent_version')
    if parent:
        require(version_number(parent) < version_number(version)
                and repo.path(version_root(project_id, parent) + '/version.json').is_file(),
                'invalid_parent', '上一版关系不正确。')
    tag = tag_name(project_id, version)
    commit = git(repo.root, 'rev-parse', '--verify', f'refs/tags/{tag}^{{commit}}', check=False)
    require(commit.returncode == 0, 'missing_tag', f'缺少版本标签: {tag}')
    committed = git(repo.root, 'show', f'{tag}:{root}/version.json', check=False)
    require(committed.returncode == 0 and committed.stdout.encode() == repo.path(root + '/version.json').read_bytes(),
            'tampered_version', '版本关联信息与固定标签不一致。')
    # A genuine freeze tag points at the commit that first introduces this version.
    prior = git(repo.root, 'cat-file', '-e', f'{tag}^:{root}/version.json', check=False)
    require(prior.returncode != 0, 'tampered_version', '标签已移动到版本创建之后的提交。')
    snapshot = repo.path(root + '/snapshot')
    require(snapshot.is_dir(), 'tampered_version', '缺少版本源码快照。')
    actual = {}
    for p in snapshot.rglob('*'):
        require(not p.is_symlink(), 'tampered_version', '快照出现软链接。')
        if p.is_file():
            actual[p.relative_to(snapshot).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    require(actual == data['files'], 'tampered_version', '快照内容已变化或文件缺失。')
    all_files = {p.relative_to(repo.path(root)).as_posix()
                 for p in repo.path(root).rglob('*') if p.is_file()}
    expected = {'version.json', 'CHANGELOG.md'} | {'snapshot/' + x for x in data['files']}
    require(all_files == expected, 'tampered_version', '固定版本出现额外文件或文件缺失。')
    diff = git(repo.root, 'diff', '--quiet', tag, '--', root, check=False)
    require(diff.returncode == 0, 'tampered_version', '版本文件已偏离固定标签。')
    return data


def freeze(repo, args):
    data = project(repo, args.id)
    number = version_number(args.version)
    known = versions(repo, args.id)
    root = version_root(args.id, args.version)
    require(args.version not in known, 'duplicate', '该原型版本已冻结，不能覆盖。')
    require(not known or number > version_number(known[-1]),
            'invalid_version', '新版本号必须大于已有版本。')
    parent = args.parent or (known[-1] if known else None)
    require(parent is None or parent in known, 'invalid_parent', '指定的上一版本不存在。')
    previous = check_version(repo, args.id, parent) if parent else data
    base = previous['baseline']
    baseline = repo.baseline(args.source or base['source_id'], args.commit or base['commit'],
                             args.page or base['pages'], clean=True)
    requirements = sorted(set(args.requirement or previous['requirements']))
    require(requirements, 'unknown_requirement', '冻结版本需要关联已登记的需求。')
    for key in requirements:
        repo.find('requirements', key)
    require(bool(args.summary.strip()), 'invalid_version', '请填写本版变更说明。')
    files = collect_snapshot(repo, data)
    record = {'schema_version': 1, 'project_id': args.id, 'version': args.version,
              'parent_version': parent, 'requirements': requirements, 'baseline': baseline,
              'summary': args.summary, 'frozen_at': stamp(), 'data_policy': data['data_policy'],
              'files': {k: hashlib.sha256(v).hexdigest() for k, v in sorted(files.items())}}
    changes = {root + '/snapshot/' + k: v for k, v in files.items()}
    changes[root + '/version.json'] = encoded(record)
    changes[root + '/CHANGELOG.md'] = (f'# {args.id} {args.version}\n\n上一版：{parent or "无"}\n\n'
                                       + args.summary + '\n').encode()
    repo.change(changes, f'prototype: freeze {args.id} v{args.version}', tag_name(args.id, args.version))
    return record


def diff_versions(repo, args):
    old = check_version(repo, args.id, args.old)
    new = check_version(repo, args.id, args.new)
    a, b = old['files'], new['files']
    result = {'project_id': args.id, 'old': args.old, 'new': args.new,
              'added': sorted(b.keys() - a.keys()), 'removed': sorted(a.keys() - b.keys()),
              'modified': sorted(k for k in a.keys() & b.keys() if a[k] != b[k]),
              'baseline_changed': old['baseline'] != new['baseline'],
              'old_baseline': old['baseline'], 'new_baseline': new['baseline'],
              'requirements_changed': old['requirements'] != new['requirements'],
              'old_summary': old['summary'], 'new_summary': new['summary']}
    if args.details:
        details = {}
        for key in result['modified'] + result['added'] + result['removed']:
            try:
                old_path = repo.path(version_root(args.id, args.old) + '/snapshot/' + key)
                new_path = repo.path(version_root(args.id, args.new) + '/snapshot/' + key)
                before = old_path.read_text(encoding='utf-8').splitlines(True) if key in a else []
                after = new_path.read_text(encoding='utf-8').splitlines(True) if key in b else []
                details[key] = ''.join(difflib.unified_diff(before, after, args.old + '/' + key, args.new + '/' + key))
            except UnicodeDecodeError:
                details[key] = '二进制文件有变化'
        result['text_diff'] = details
    return result


def restore(repo, args):
    check_version(repo, args.id, args.version)
    target = Path(args.to).absolute()
    require(not target.exists() and not target.is_symlink(), 'target_exists', '恢复目标已存在，不覆盖已有文件。')
    target = target.resolve()
    try:
        within = target.relative_to(repo.root)
    except ValueError:
        within = None
    if within:
        allowed = within.parts[0] == 'restored' or within.parts[:3] == ('prototypes', args.id, 'workspace')
        require(allowed, 'unsafe_path', '仓库内只能恢复到 restored/ 或该原型的新工作区。')
    source = repo.path(version_root(args.id, args.version) + '/snapshot')
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)
    return {'project_id': args.id, 'version': args.version, 'restored_to': str(target)}


def verify(repo, args=None):
    for item in repo.items('sources'):
        repo.source(item['id'])
    project_count = version_count = 0
    path = repo.path('prototypes')
    if path.exists():
        for p in sorted(path.iterdir()):
            data = project(repo, p.name)
            base = data['baseline']
            repo.baseline(base['source_id'], base['commit'], base['pages'])
            for req in data['requirements']:
                repo.find('requirements', req)
            project_count += 1
            for version in versions(repo, p.name):
                record = check_version(repo, p.name, version)
                base = record['baseline']
                repo.baseline(base['source_id'], base['commit'], base['pages'])
                for req in record['requirements']:
                    repo.find('requirements', req)
                version_count += 1
    from .catalog import validated_events
    records = validated_events(repo)
    return {'verified': True, 'projects': project_count, 'versions': version_count, 'events': len(records),
            'legacy_pending': len(repo.items('legacy'))}
