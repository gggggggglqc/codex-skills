"""Git transactions, safe paths and source-baseline validation."""
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
from datetime import timezone


class ManagerError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def require(condition, code, message):
    if not condition:
        raise ManagerError(code, message)


def identifier(value, slug=False):
    pattern = r'[a-z][a-z0-9-]{0,63}' if slug else r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}'
    require(isinstance(value, str) and re.fullmatch(pattern, value), 'invalid_id', '编号格式不合法。')
    return value


def relative_path(value):
    require(isinstance(value, str) and value and ':' not in value and not any(c in value for c in '\\\n\r\0'),
            'unsafe_path', '路径必须使用安全的相对路径。')
    p = PurePosixPath(value)
    require(not p.is_absolute() and all(x not in ('', '.', '..') for x in value.split('/')),
            'unsafe_path', '路径不能越出项目或包含空路径段。')
    return value


def stamp():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def git(path, *args, input=None, check=True, env=None):
    process_env = {k: v for k, v in os.environ.items() if k not in
                   {'GIT_DIR','GIT_WORK_TREE','GIT_COMMON_DIR','GIT_INDEX_FILE','GIT_OBJECT_DIRECTORY'}}
    process_env['GIT_TERMINAL_PROMPT'] = '0'
    if env:
        process_env.update(env)
    result = subprocess.run(['git', '--no-optional-locks', '-C', str(path), '-c', 'core.quotePath=false',
                             *args],
                            input=input.encode('utf-8') if input is not None else None,
                            capture_output=True, env=process_env, timeout={'ls-remote': 30, 'clone': 900}.get(args[0]))
    result.stdout = result.stdout.decode('utf-8', errors='replace')
    result.stderr = result.stderr.decode('utf-8', errors='replace')
    if check and result.returncode:
        raise ManagerError('git_error', result.stderr.strip() or result.stdout.strip())
    return result


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temporary = f.name
            f.write(data)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


class Repository:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self._lock_depth = 0
        actual = git(self.root, 'rev-parse', '--show-toplevel', check=False)
        require(actual.returncode == 0 and Path(actual.stdout.strip()).resolve() == self.root
                and (self.root / "registry" / "sources.json").is_file(),
                'invalid_repository', '请指定独立原型仓库的根目录。')

    def read(self, relative):
        try:
            return json.loads(self.path(relative).read_text(encoding='utf-8'))
        except (OSError, ValueError) as e:
            raise ManagerError('invalid_registry', f'无法读取登记文件 {relative}: {e}')

    def path(self, relative):
        relative_path(relative)
        current = self.root
        for part in PurePosixPath(relative).parts:
            current = current / part
            require(not current.is_symlink(), 'unsafe_path', '管理路径不能包含软链接。')
        return current

    def items(self, name):
        data = self.read(f'registry/{name}.json')
        require(data.get('schema_version') == 1 and isinstance(data.get('items'), list),
                'invalid_registry', f'{name} 登记格式不正确。')
        ids = [x.get('id') for x in data['items']]
        require(len(ids) == len(set(ids)), 'invalid_registry', f'{name} 编号重复。')
        return data['items']

    def find(self, name, key):
        identifier(key)
        item = next((x for x in self.items(name) if x['id'] == key), None)
        require(item is not None, 'unknown_' + name.rstrip('s'), f'未登记的 {name}: {key}')
        return item

    def config(self):
        path = self.path('local.config.json')
        return self.read('local.config.json') if path.exists() else {'sources': {}, 'legacy': {}}

    def source(self, source_id, clean=False):
        record = self.find('sources', source_id)
        location = self.config().get('sources', {}).get(source_id)
        require(location is not None, 'missing_config', f'请先绑定本机源码路径: {source_id}')
        path = Path(location)
        anchor = git(path, 'cat-file', '-t', record['anchor_commit'], check=False)
        require(anchor.returncode == 0 and anchor.stdout.strip() == 'commit',
                'wrong_source', '源码仓库不包含已登记的锚点提交。')
        if clean:
            require(not git(path, 'status', '--porcelain').stdout.strip(),
                    'dirty_source', '源码有未提交修改；请先明确并提交基线。')
        return path

    def baseline(self, source_id, commit, pages, clean=False):
        require(bool(re.fullmatch(r'[0-9a-f]{40}', commit or '')),
                'invalid_commit', '必须提供完整的 40 位 Git 提交号。')
        path = self.source(source_id, clean=clean)
        obj = git(path, 'cat-file', '-t', commit, check=False)
        require(obj.returncode == 0 and obj.stdout.strip() == 'commit',
                'invalid_commit', '源码提交不存在。')
        require(bool(pages), 'missing_page', '至少关联一个源码页面。')
        for page in pages:
            relative_path(page)
            result = git(path, 'cat-file', '-t', f'{commit}:{page}', check=False)
            require(result.returncode == 0 and result.stdout.strip() == 'blob',
                    'missing_page', f'该提交中找不到页面文件: {page}')
        return {'source_id': source_id, 'commit': commit, 'pages': sorted(set(pages))}

    @contextmanager
    def lock(self):
        if self._lock_depth:
            yield
            return
        path = self.path('.manager.lock')
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
        except FileExistsError:
            raise ManagerError('locked', '另一个管理操作尚未结束，请稍后重试。')
        try:
            self._lock_depth = 1
            os.write(fd, f'{os.getpid()}\n'.encode())
            yield
        finally:
            self._lock_depth = 0
            os.close(fd)
            path.unlink()

    def contents(self, key):
        path = self.path(key)
        require(not path.exists() or path.is_file(), 'unsafe_path', '登记路径应为普通文件。')
        return path.read_bytes() if path.exists() else None

    @contextmanager
    def index_guard(self, index_path, expected):
        """Protect the final index comparison/install with Git's conventional lock."""
        lock_path = Path(str(index_path) + '.lock')
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
        except FileExistsError:
            raise ManagerError('concurrent_change', '另一个 Git 操作正在更新索引，请稍后重试。')
        inode = os.fstat(fd).st_ino
        try:
            with os.fdopen(fd, 'wb') as handle:
                current = index_path.read_bytes() if index_path.exists() else None
                require(current == expected, 'concurrent_change', '检测到并发 Git 修改，已保留其暂存内容并停止本次提交。')
                yield lock_path, handle
        finally:
            # After installation another Git process may create a new lock; never delete its lock.
            if lock_path.exists() and lock_path.stat().st_ino == inode:
                lock_path.unlink()

    def rollback_files(self, previous, written):
        for key, ours in written.items():
            try:
                if self.contents(key) != ours:
                    continue  # An editor changed/deleted this file; preserve that work.
            except ManagerError:
                continue
            path = self.path(key)
            if previous[key] is not None:
                atomic_write(path, previous[key])
            else:
                path.unlink()
                parent = path.parent
                while parent != self.root:
                    try:
                        parent.rmdir()
                    except OSError:
                        break
                    parent = parent.parent

    def change(self, changes, message, tag=None):
        """Commit only these changes; publish commit+optional tag in one ref transaction."""
        with self.lock():
            require(git(self.root, 'check-ignore', '-q', 'local.config.json', check=False).returncode == 0,
                    'invalid_repository', '本机配置必须先加入忽略规则。')
            require(not git(self.root, 'status', '--porcelain').stdout.strip(),
                    'dirty_repository', '原型库有未提交修改；请先保存已有工作。')
            ref = git(self.root, 'symbolic-ref', '-q', 'HEAD', check=False)
            require(ref.returncode == 0, 'invalid_repository', '请在原型库的命名分支上操作。')
            old_head = git(self.root, 'rev-parse', 'HEAD').stdout.strip()
            index_path = Path(git(self.root, 'rev-parse', '--git-path', 'index').stdout.strip())
            if not index_path.is_absolute():
                index_path = self.root / index_path
            require(not index_path.is_symlink(), 'unsafe_path', 'Git 索引不能使用软链接。')
            initial_index = index_path.read_bytes() if index_path.exists() else None
            changes = dict(changes)
            report_path = 'docs/版本台账.md'
            changes.setdefault(report_path, self.path(report_path).read_bytes() if self.path(report_path).exists() else b'')
            previous = {key: self.contents(key) for key in changes}
            tracked = [key for key in changes if key != 'local.config.json']
            published = False
            written = {}
            try:
                for key, data in changes.items():
                    require(self.contents(key) == previous[key], 'concurrent_change', '登记文件发生并发修改。')
                    atomic_write(self.path(key), data)
                    written[key] = data
                from .report import render
                report_bytes = render(self).encode()
                require(self.contents(report_path) == written[report_path], 'concurrent_change', '台账发生并发修改。')
                atomic_write(self.path(report_path), report_bytes)
                written[report_path] = report_bytes
                with tempfile.TemporaryDirectory(prefix='prototype-index-') as temporary:
                    private_index = Path(temporary) / 'index'
                    env = {'GIT_INDEX_FILE': str(private_index)}
                    git(self.root, 'read-tree', old_head, env=env)
                    if tracked:
                        git(self.root, 'add', '--', *tracked, env=env)
                    tree = git(self.root, 'write-tree', env=env).stdout.strip()
                    old_tree = git(self.root, 'rev-parse', old_head + '^{tree}').stdout.strip()
                    with self.index_guard(index_path, initial_index) as (lock_path, index_file):
                        require(git(self.root, 'symbolic-ref', '-q', 'HEAD').stdout == ref.stdout,
                                'concurrent_change', '操作期间原型库分支发生变化。')
                        require(all(self.contents(key) == value for key, value in written.items()),
                                'concurrent_change', '操作期间文件被修改，本次未提交。')
                        if tree == old_tree and not tag:
                            published = True
                            return old_head
                        new_head = git(self.root, 'commit-tree', tree, '-p', old_head, input=message + '\n').stdout.strip()
                        index_file.write(private_index.read_bytes())
                        index_file.flush()
                        os.fsync(index_file.fileno())
                        index_file.close()
                        transaction = f'start\nupdate {ref.stdout.strip()} {new_head} {old_head}\n'
                        if tag:
                            transaction += f'create refs/tags/{tag} {new_head}\n'
                        transaction += 'prepare\ncommit\n'
                        git(self.root, 'update-ref', '--stdin', input=transaction)
                        published = True
                        try:
                            os.replace(lock_path, index_path)
                        except OSError as e:
                            raise ManagerError('index_sync_failed', f'提交 {new_head} 已保存，索引同步失败，请检查后恢复索引。') from e
                        return new_head
            finally:
                if not published:
                    self.rollback_files(previous, written)
