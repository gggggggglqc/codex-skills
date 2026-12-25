"""Offline capability check, Git baseline inspection and isolated requirement worktrees."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from prototype_lib.core import ManagerError, git, require, identifier, relative_path


def doctor():
    return {
        "draft": True,
        "python": sys.version.split()[0],
        "tools_on_path": {x: bool(shutil.which(x)) for x in ("git", "node", "npm", "pnpm", "yarn", "svn")},
        "shared": os.getenv("PRD_SHARED", "").strip().lower() not in ("", "0", "false", "no"),
        "not_tested": ["账号与权限", "远端连接", "浏览器", "依赖版本", "文档生成器"],
    }


def root(path):
    path = Path(path).resolve(strict=True)
    actual = git(path, "rev-parse", "--show-toplevel", check=False)
    require(not actual.returncode and Path(actual.stdout.strip()).resolve() == path,
            "not_root", "请指定独立 Git 仓库根目录。")
    return path


def separate(a, b):
    require(a != b and a not in b.parents and b not in a.parents,
            "overlap", "前端、原型和新工作树要放在彼此独立的目录。")


def ref(repo, branch, remote):
    require(not branch.startswith("-") and not git(repo, "check-ref-format", "refs/heads/" + branch,
            check=False).returncode, "invalid_branch", "请指定分支短名。")
    name = "refs/heads/" + branch
    if remote:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", remote)
                and remote in git(repo, "remote").stdout.splitlines(), "no_remote", "未配置指定远端。")
        query = git(repo, "ls-remote", "--exit-code", "--heads", remote, name, check=False)
        require(not query.returncode and len(query.stdout.splitlines()) == 1
                and query.stdout.split()[-1] == name, "remote_unknown", "远端分支未核实，不能标记最新。")
        sha = query.stdout.split()[0]
    else:
        sha = git(repo, "rev-parse", "--verify", name + "^{commit}", check=False).stdout.strip()
    require(re.fullmatch(r"[a-f0-9]{40}", sha), "invalid_ref", "没有找到有效的分支提交。")
    local = git(repo, "cat-file", "-t", sha, check=False).stdout.strip() == "commit"
    return {"branch": branch, "commit": sha, "verified_remote": bool(remote), "available": local}


def baseline(args):
    src, proto = root(args.source), root(args.prototype)
    separate(src, proto)
    def common(path):
        other = Path(git(path, "rev-parse", "--git-common-dir").stdout.strip())
        return (path / other).resolve()
    require(common(src) != common(proto), "same_repo", "业务源码与原型不能共用 Git 历史。")
    f = ref(src, args.source_branch, args.source_remote)
    p = ref(proto, args.prototype_branch, args.prototype_remote)
    for page in args.page:
        relative_path(page)
        if f["available"]:
            entry = git(src, "--literal-pathspecs", "ls-tree", f["commit"], "--", page).stdout
            require(entry.startswith(("100644 blob ", "100755 blob ")), "missing_page",
                    "前端提交中没有指定的普通页面文件。")
    ready = f["available"] and p["available"]
    if p["available"]:
        for name in ("registry/sources.json", "registry/requirements.json", "registry/events.jsonl",
                     "registry/legacy.json", ".gitignore"):
            obj = git(proto, "cat-file", "-t", p["commit"] + ":" + name, check=False)
            require(obj.stdout.strip() == "blob", "wrong_prototype", "指定分支缺少原型库登记结构。")
        head = git(proto, "rev-parse", "HEAD").stdout.strip()
        older = head != p["commit"] and git(proto, "merge-base", "--is-ancestor",
                                            p["commit"], head, check=False).returncode == 0
        p["behind_checkout"] = older
    result = {"checked_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "source": f, "prototype": p, "pages": args.page, "objects_available": ready,
              "both_remotes_checked": f["verified_remote"] and p["verified_remote"]}
    if args.action == "check":
        return result
    require(ready, "missing_commit", "先在独立副本同步缺少的提交，重新核查后再建分支。")
    require(not p["behind_checkout"], "older_base", "原型基线落后于当前检出提交，请先核对主线，用主线副本发起。")
    require((args.source_sha, args.prototype_sha) == (f["commit"], p["commit"]),
            "moved", "基线已变动，重新比对并确认。")
    branch = "req/" + identifier(args.requirement)
    target = Path(args.to).absolute()
    require(not target.exists() and not target.is_symlink() and target.parent.is_dir(),
            "occupied", "请使用现有父目录下的全新路径。")
    target = target.resolve()
    for repo in (src, proto):
        separate(repo, target)
    require(not git(target.parent, "rev-parse", "--show-toplevel", check=False).stdout.strip(),
            "inside_repo", "新工作树不能放在其他 Git 仓库中。")
    name = "refs/heads/" + branch
    require(not git(proto, "check-ref-format", name, check=False).returncode, "bad_id", "需求编号不能用于分支。")
    require(git(proto, "show-ref", "--verify", "--quiet", name, check=False).returncode == 1,
            "exists", "本地已存在该需求分支，请核实后续用。")
    if args.prototype_remote:
        r = git(proto, "ls-remote", "--exit-code", "--heads", args.prototype_remote, name, check=False)
        require(r.returncode == 2, "remote_conflict", "远端已有该分支或无法确认，先核实归属。")
    result.update(branch=branch, created=False)
    if args.apply:
        git(proto, "worktree", "add", "-b", branch, str(target), p["commit"])
        require(git(target, "rev-parse", "HEAD").stdout.strip() == p["commit"]
                and git(target, "symbolic-ref", "HEAD").stdout.strip() == name,
                "inspect_first", "操作后状态不符，请先核查工作树。")
        result["created"] = True
    return result


def sync(args):
    """Refresh the source into a new commit-specific copy without touching the business checkout."""
    src = root(args.source)
    info = ref(src, args.source_branch, args.source_remote)
    require(info["commit"] == args.source_sha, "moved", "远端提交已变化，请重新核实。")
    path = Path(args.to).absolute()
    require(not path.exists() and not path.is_symlink() and path.parent.is_dir(),
            "occupied", "请指定不存在的新目录。")
    path = path.resolve()
    separate(src, path)
    require(git(path.parent, "rev-parse", "--show-toplevel", check=False).returncode != 0,
            "nested", "请在仓库外存放独立副本。")
    url = git(src, "remote", "get-url", args.source_remote).stdout.strip()
    require(not re.search(r"^https?://[^/]*@|[?#\r\n]", url, re.I)
            and (url.startswith(("https://", "http://", "ssh://", "file://", "git@"))
                 or Path(url).is_absolute()), "check_remote", "使用无内嵌凭据的可信仓库地址。")
    if not args.apply:
        return {"created": False, "source": info}
    git(path.parent, "clone", "--no-local", "--single-branch", "--no-tags", "--branch",
        args.source_branch, "--", url, str(path))
    require(git(path, "rev-parse", "HEAD").stdout.strip() == args.source_sha
            and ref(src, args.source_branch, args.source_remote)["commit"] == args.source_sha,
            "moved", "同步期间基线变化，请核实新副本，暂不用于交付。")
    return {"created": True, "source": info}


def initialize(args):
    """Create only a brand-new stand-alone library, never repurpose a working tree."""
    path = Path(args.to).absolute()
    require(not path.exists() and not path.is_symlink() and path.parent.is_dir(),
            "occupied", "请使用现有父目录下的全新路径。")
    require(git(path.parent, "rev-parse", "--show-toplevel", check=False).returncode != 0,
            "nested", "不能在 Git 仓库内部初始化。")
    if not args.apply:
        return {"created": False, "branch": "main"}
    path.mkdir(mode=0o700)
    git(path, "init", "-b", "main")
    (path / "registry").mkdir()
    for name in ("sources", "requirements", "legacy"):
        (path / "registry" / (name + ".json")).write_bytes(b'{"schema_version":1,"items":[]}\n')
    (path / "registry/events.jsonl").touch()
    (path / ".gitignore").write_bytes(
        b"local.config.json\n.manager.lock\nprototypes/*/workspace/\nrestored/\n.env*\nnode_modules/\n__pycache__/\n.DS_Store\n")
    (path / ".gitattributes").write_bytes(
        b"*.json text eol=lf\n*.jsonl text eol=lf\n*.md text eol=lf\nprototypes/*/versions/** -text\n")
    git(path, "add", "--", ".gitignore", ".gitattributes", "registry")
    git(path, "commit", "-m", "Initialize prototype library")
    return {"created": True, "branch": "main", "commit": git(path, "rev-parse", "HEAD").stdout.strip()}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor")
    sync_parser = sub.add_parser("sync", help="按已核实的前端提交拉取独立副本")
    for name in ("source", "source-branch", "source-remote", "source-sha", "to"):
        sync_parser.add_argument("--" + name, required=True)
    sync_parser.add_argument("--apply", action="store_true")
    for action in ("init", "check", "branch"):
        p = sub.add_parser(action)
        if action in ("check", "branch"):
            for kind in ("source", "prototype"):
                p.add_argument("--" + kind, required=True)
                p.add_argument("--" + kind + "-branch", required=True)
                p.add_argument("--" + kind + "-remote", help="仅指定时查远端，否则只看本地分支")
            p.add_argument("--page", action="append", required=True)
        if action == "branch":
            for name in ("source-sha", "prototype-sha", "requirement"):
                p.add_argument("--" + name, required=True)
        if action != "check":
            p.add_argument("--to", required=True)
            p.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "doctor":
            data = doctor()
        else:
            data = {"check": baseline, "branch": baseline, "sync": sync, "init": initialize}[args.action](args)
        print(json.dumps({"ok": True, **data}, ensure_ascii=False))
    except ManagerError as e:
        message = "Git 操作失败，请核对本机工具、身份和操作结果。" if e.code == "git_error" else str(e)
        print(json.dumps({"ok": False, "code": e.code, "message": message}, ensure_ascii=False))
        return 1
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print(json.dumps({"ok": False, "code": "check_environment_and_result"}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
