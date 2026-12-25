#!/usr/bin/env python3
"""Manage local prototype lineage. Every mutation is committed locally, never pushed."""
import argparse
import json
import sys
from prototype_lib.core import ManagerError, Repository
from prototype_lib import catalog, versions, report


def parser():
    p = argparse.ArgumentParser(description='产品原型版本与代码关联管理')
    p.add_argument('--root', required=True, help='指定独立原型库或需求工作树根目录')
    sub = p.add_subparsers(dest='command', required=True)
    s = sub.add_parser('source-add', help='登记前端或实现代码仓库')
    s.add_argument('id')
    s.add_argument('--name', required=True)
    s.add_argument('--path', required=True)
    s.add_argument('--kind', choices=['frontend', 'implementation'], default='frontend')
    s = sub.add_parser('source-bind', help='绑定移动或克隆后的本机源码路径')
    s.add_argument('id')
    s.add_argument('--path', required=True)
    s = sub.add_parser('requirement-add', help='登记需求，可使用本地需求编号')
    s.add_argument('id')
    s.add_argument('--title', required=True)
    s.add_argument('--url')
    s = sub.add_parser('project-add', help='登记 Vue 原型项目与精确代码基线')
    s.add_argument('id')
    s.add_argument('--name', required=True)
    s.add_argument('--domain', required=True)
    s.add_argument('--source', required=True)
    s.add_argument('--commit', required=True)
    s.add_argument('--page', action='append', required=True)
    s.add_argument('--requirement', action='append', required=True)
    s.add_argument('--include', action='append', required=True)
    s = sub.add_parser('legacy-add', help='只登记历史原型来源，不导入数据')
    s.add_argument('id')
    s.add_argument('--name', required=True)
    s.add_argument('--path', required=True)
    s.add_argument('--contains-real-data', action='store_true')
    s = sub.add_parser('freeze', help='保存不可覆盖的评审版本及精确关联')
    s.add_argument('id')
    s.add_argument('version')
    s.add_argument('--summary', required=True)
    s.add_argument('--parent')
    s.add_argument('--source')
    s.add_argument('--commit')
    s.add_argument('--page', action='append')
    s.add_argument('--requirement', action='append')
    s = sub.add_parser('diff', help='比较两个固定版本的源码及基线')
    s.add_argument('id')
    s.add_argument('old')
    s.add_argument('new')
    s.add_argument('--details', action='store_true')
    s = sub.add_parser('restore', help='将已验证版本恢复到新目录')
    s.add_argument('id')
    s.add_argument('version')
    s.add_argument('--to', required=True)
    sub.add_parser('verify', help='校验代码关联、历史快照及固定标签')
    s = sub.add_parser('event', help='追加实际评审、实现或上线记录')
    s.add_argument('project_id')
    s.add_argument('version')
    s.add_argument('--id', dest='event_id', required=True)
    s.add_argument('--type', choices=list(catalog.EVENT_STATUS), required=True)
    s.add_argument('--actor', required=True)
    s.add_argument('--reference', required=True)
    s.add_argument('--note', required=True)
    s.add_argument('--source')
    s.add_argument('--commit')
    s.add_argument('--page', action='append')
    s = sub.add_parser('report', help='查看或更新中文版本台账')
    s.add_argument('--write', action='store_true')
    return p


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        repo = Repository(args.root)
        commands = {'freeze': versions.freeze, 'diff': versions.diff_versions,
                    'restore': versions.restore, 'verify': versions.verify, 'report': report.report}
        action = commands.get(args.command) or getattr(catalog, args.command.replace('-', '_'))
        with repo.lock():
            data = action(repo, args)
        print(json.dumps({'ok': True, 'data': data}, ensure_ascii=False, indent=2))
        return 0
    except ManagerError as e:
        print(json.dumps({'ok': False, 'code': e.code, 'error': str(e)}, ensure_ascii=False))
        return 1
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({'ok': False, 'code': 'invalid_data', 'error': str(e)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
