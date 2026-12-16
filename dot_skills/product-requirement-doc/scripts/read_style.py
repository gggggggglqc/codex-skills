"""Resolve local writing preferences without reading other users' profiles."""
import argparse
import json
from pathlib import Path

FIELDS = {"标题", "结构", "字段", "操作", "措辞", "历史数据"}


def standard(reason):
    return {"mode": "standard", "reason": reason}


def resolve(scope):
    if scope != "self":
        return standard(scope)
    path = Path.home() / ".config" / "product-requirement-doc" / "zentao-style.json"
    try:
        if path.is_symlink() or path.parent.is_symlink():
            return standard("invalid")
        if path.stat().st_size > 65536 or not path.is_file():
            return standard("invalid")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return standard("missing")
    except (OSError, ValueError, RecursionError):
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
    return {"mode": "personal", "preferences": prefs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=["self", "standard", "other"])
    print(json.dumps(resolve(parser.parse_args().scope), ensure_ascii=False))
