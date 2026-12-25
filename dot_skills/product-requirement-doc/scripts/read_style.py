"""Resolve writing preferences only in an explicitly personal context."""
import argparse
import json
import os
from pathlib import Path
import stat
import sys

FIELDS = {"标题", "结构", "字段", "操作", "措辞", "历史数据"}


def standard(reason):
    return {"mode": "standard", "reason": reason}


def unique_pairs(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def resolve(scope):
    if scope != "self":
        return standard(scope)
    if os.getenv("PRD_SHARED", "").strip().lower() not in ("", "0", "false", "no"):
        return standard("shared")
    try:
        custom = os.getenv("PRD_STYLE_FILE")
        path = Path(custom) if custom else Path.home() / ".config" / "product-requirement-doc" / "zentao-style.json"
        if not path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".json":
            return standard("invalid")
        if path.is_symlink() or path.parent.is_symlink():
            return standard("invalid")
        info = path.stat()
        if info.st_size > 65536 or not stat.S_ISREG(info.st_mode):
            return standard("invalid")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            return standard("not_private")
        with path.open("rb") as fp:
            if not os.path.samestat(info, os.fstat(fp.fileno())):
                return standard("invalid")
            raw = fp.read(65537)
        if len(raw) > 65536:
            return standard("invalid")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_pairs)
    except FileNotFoundError:
        return standard("missing")
    except (OSError, ValueError, RuntimeError):
        return standard("unreadable")
    if not isinstance(data, dict) or set(data) != {"version", "enabled", "preferences"}:
        return standard("invalid")
    if type(data["version"]) is not int or data["version"] != 1 or type(data["enabled"]) is not bool:
        return standard("invalid")
    if not data["enabled"]:
        return standard("disabled")
    prefs = data["preferences"]
    if not isinstance(prefs, dict) or not prefs or not set(prefs) <= FIELDS:
        return standard("invalid")
    if not all(isinstance(v, str) and v.strip() and len(v) <= 1000 for v in prefs.values()):
        return standard("invalid")
    try:
        json.dumps(prefs, ensure_ascii=False).encode("utf-8")
    except UnicodeError:
        return standard("invalid")
    return {"mode": "personal", "preferences": prefs}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=["self", "standard", "shared", "other"])
    print(json.dumps(resolve(parser.parse_args().scope), ensure_ascii=False))
