"""仅处理已授权的单个附件，或离线逐字节校验回读文件。"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile, BadZipFile


def identical(original, downloaded):
    if original.samefile(downloaded) or not original.stat().st_size:
        return False
    with original.open('rb') as left, downloaded.open('rb') as right:
        while True:
            block = left.read(1048576)
            if block != right.read(1048576):
                return False
            if not block:
                return True


def file_env():
    env = {k: v for k, v in os.environ.items()
           if k.lower() not in ('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy')}
    env['NO_PROXY'] = '*'
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    check = commands.add_parser('verify')
    check.add_argument('original', type=Path)
    check.add_argument('downloaded', type=Path)
    send = commands.add_parser('send')
    send.add_argument('--robot', required=True)
    send.add_argument('--group', required=True)
    send.add_argument('--book', type=Path, required=True)
    send.add_argument('--authorized', action='store_true', required=True)
    args = parser.parse_args()
    if args.action == 'verify':
        if not identical(args.original, args.downloaded):
            raise SystemExit('校验未通过，请确认回读文件与本批原件。')
        print('附件内容一致')
        return 0
    cli = shutil.which('dws')
    if not cli or Path(cli).suffix.lower() in ('.bat', '.cmd'):
        parser.error('请安装并登录原生 dws 命令行，Windows 使用 dws.exe。')
    if args.book.suffix.lower() != '.xlsx' or not args.book.is_file():
        parser.error('请指定本批 Excel 工作簿。')
    try:
        with ZipFile(args.book) as book:
            if 'xl/workbook.xml' not in book.namelist() or book.testzip():
                parser.error('工作簿损坏。')
    except BadZipFile:
        parser.error('无法识别工作簿。')
    return subprocess.call([cli, 'chat', 'message', 'send-by-bot', '--robot-code', args.robot,
                            '--conversation-id', args.group, '--msg-type', 'file',
                            '--file-path', str(args.book.resolve()), '--yes', '--format', 'json'],
                           env=file_env())


if __name__ == '__main__':
    raise SystemExit(main())
