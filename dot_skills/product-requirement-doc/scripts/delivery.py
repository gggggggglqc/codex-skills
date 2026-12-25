"""Compare approved changes with external readbacks. No network or writes by default."""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

from read_style import unique_pairs


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_pairs)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    return digest(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def target(key):
    check(isinstance(key, dict) and all(nonempty(v) for v in key.values()), "bad_target")
    check(re.fullmatch(r"[A-Za-z0-9._-]{1,80}", key.get("site", "")), "bad_site")
    if key.get("kind") == "story":
        check(set(key) == {"kind", "site", "product", "id"} and
              all(re.fullmatch("[1-9][0-9]*", key[f]) for f in ("id", "product")), "bad_story")
    else:
        check(key.get("kind") == "svn" and set(key) == {"kind", "site", "folder", "name", "version"},
              "bad_svn_key")
        for s in (key["folder"], key["name"]):
            check(re.fullmatch(r'[^/\\:<>"|?*#%@\x00-\x1f]{1,120}', s)
                  and s == s.strip() and not s.startswith(".") and not s.endswith("."), "bad_segment")
        check(re.fullmatch(r"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", key["version"]), "bad_version")
    return key


def require_account(value, operator):
    check(nonempty(operator) and operator == operator.strip() and not any(c.isspace() for c in operator),
          "operator_required")
    check(value == operator, "account_mismatch")


def snapshot(snap, key, operator):
    keys = {"key", "revision", "values"}
    if key["kind"] == "story":
        keys.update(("account", "lastEditor"))
        require_account(snap.get("account") if isinstance(snap, dict) else None, operator)
        check(nonempty(snap.get("lastEditor")), "editor_unknown")
    check(isinstance(snap, dict) and set(snap) == keys and
          snap["key"] == key and nonempty(snap["revision"]), "wrong_target_or_revision")
    values = snap["values"]
    check(isinstance(values, dict), "bad_readback")
    if key["kind"] == "story":
        check(set(values) == {"title", "spec", "verify"} and all(isinstance(s, str) for s in values.values())
              and nonempty(values["title"]), "incomplete_story")
    else:
        check(re.fullmatch("[0-9]+", snap["revision"]) and set(values) == {"index", "page"}
              and all(s is None or isinstance(s, str) and re.fullmatch("[a-f0-9]{64}", s)
                      for s in values.values()), "bad_svn_readback")
    return values


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.targets.append(unquote(dict(attrs).get("href") or ""))
        check(tag != "base", "index_base_not_relative")


def patch(args, key, old):
    if key["kind"] == "story":
        check(args.changes and not args.index and not args.page, "need_story_patch")
        changes = load(args.changes)
        check(isinstance(changes, dict) and changes and set(changes) <= {"title", "spec", "verify"}
              and all(nonempty(x) for x in changes.values()), "invalid_patch")
        return changes, {"changes": changes}
    check(args.index and args.page and not args.changes, "need_html_files")
    name = key["name"]
    filename = name + "-v" + key["version"] + ".html"
    relative = name + "/" + filename
    index, page = Path(args.index), Path(args.page)
    check(page.name == filename and page.parent.name == name and index.name == "index.html"
          and page.parent.parent.resolve() == index.parent.resolve() and index.parent.name == key["folder"],
          "wrong_layout")
    check(not any(p.is_symlink() for p in (index, page, page.parent, index.parent)), "symlink")
    data, body = index.read_bytes(), page.read_bytes()
    links = Links()
    links.feed(data.decode("utf-8-sig"))
    links.close()
    check(body.strip() and any(h in (relative, "./" + relative) for h in links.targets), "missing_index_link")
    hashes = {"index": digest(data), "page": digest(body)}
    check(old["page"] is None or old["page"] == hashes["page"], "immutable_version")
    return hashes, {"files": {"index": str(index.resolve()), "page": str(page.resolve())}, "hashes": hashes}


def bridge(key, op, operator, **fields):
    # The executable comes solely from the operator's trusted runtime, never from a task file.
    path = Path(os.environ.get("PRD_" + key["kind"].upper() + "_BRIDGE", ""))
    check(path.is_absolute() and path.is_file() and not path.is_symlink() and
          path.suffix.lower() == ".py", "trusted_bridge_missing")
    if key["kind"] == "story":
        check(os.getenv("PRD_SHARED", "").strip().lower() in ("", "0", "false", "no"),
              "personal_session_required")
        if op != "whoami":
            fields["expectedAccount"] = operator
    request = json.dumps(dict(op=op, key=key, **fields), ensure_ascii=False).encode()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("ZENTAO_")}
    run = subprocess.run([sys.executable, "-I", str(path)], input=request, capture_output=True, env=env, timeout=90)
    check(run.returncode == 0, "bridge_failed")
    if op in ("read", "whoami"):
        return json.loads(run.stdout.decode("utf-8-sig"), object_pairs_hook=unique_pairs)


def identity(key, operator):
    if key["kind"] == "story":
        result = bridge(key, "whoami", operator)
        check(isinstance(result, dict) and set(result) == {"account", "site"}
              and result["site"] == key["site"], "identity_unknown")
        require_account(result["account"], operator)


def run(args):
    before = load(args.before)
    check(isinstance(before, dict), "bad_before")
    key = target(before.get("key"))
    old = snapshot(before, key, args.actor)
    changes, payload = patch(args, key, old)
    expected = dict(old, **changes)
    plan = fingerprint([before, expected])
    output = {"plan": plan, "key": key, "expected": fingerprint(expected)}
    if args.apply:
        check(args.live and not (args.current or args.after) and args.apply == plan, "plan_mismatch")
    check(not args.live or not (args.current or args.after), "mixed_inputs")
    if args.after:
        return verify(output, before, expected, load(args.after), args.actor)
    if not args.live and not args.current:
        return dict(output, state="plan_only")
    if args.live:
        identity(key, args.actor)
    now = bridge(key, "read", args.actor) if args.live else load(args.current)
    current = snapshot(now, key, args.actor)
    if current == expected:
        if key["kind"] == "story" and now["lastEditor"] != args.actor:
            return dict(output, state="matches_other_editor_no_write", revision=now["revision"])
        return dict(output, state="already_matches", revision=now["revision"])
    check(now == before, "conflict_reread_first")
    if not args.apply:
        return dict(output, state="ready_not_written")
    identity(key, args.actor)
    try:
        bridge(key, "apply", args.actor, before=before, plan=plan, **payload)
    except (subprocess.SubprocessError, OSError, ValueError):
        # Even a timeout may follow a successful commit. Never repeat the write.
        pass
    try:
        identity(key, args.actor)
        return verify(output, before, expected, bridge(key, "read", args.actor), args.actor)
    except (subprocess.SubprocessError, OSError, ValueError, TypeError, RecursionError):
        raise ValueError("uncertain_read_before_retry") from None


def verify(output, before, expected, after, operator):
    check(snapshot(after, output["key"], operator) == expected, "readback_mismatch")
    if output["key"]["kind"] == "story":
        require_account(after["lastEditor"], operator)
    if before["values"] != expected:
        check(after["revision"] != before["revision"], "unchanged_revision")
        if output["key"]["kind"] == "svn":
            check(int(after["revision"]) > int(before["revision"]), "old_revision")
    return dict(output, state="readback_matches", revision=after["revision"])


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", required=True)
    p.add_argument("--actor", help="禅道必填，当前操作者本人的唯一账号，禁止从目标需求或登录缓存推断")
    for name in ("changes", "index", "page"):
        p.add_argument("--" + name)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--current")
    group.add_argument("--after")
    group.add_argument("--live", action="store_true", help="使用本机可信适配器实时读取")
    p.add_argument("--apply", metavar="PLAN", help="仅在已授权时，以当前方案摘要执行一次")
    try:
        print(json.dumps(run(p.parse_args()), ensure_ascii=False))
    except (OSError, TypeError, ValueError, RecursionError, subprocess.SubprocessError) as e:
        reason = str(e) if re.fullmatch("[a-z_]{3,64}", str(e)) else "check_input_and_connection"
        print(json.dumps({"state": "stopped", "reason": reason}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
