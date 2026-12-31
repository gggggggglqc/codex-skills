"""macOS / Windows 启动器。无需激活虚拟环境，保持调用者的工作目录。"""
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent


def interpreter(folder, windows):
    return folder / ('Scripts/python.exe' if windows else 'bin/python')


def main(args):
    if not args or args[0] in ('-h', '--help'):
        print('run.py setup | check | scripts/专项脚本.py [参数...]')
        return 0
    if sys.version_info < (3, 10):
        raise SystemExit('请使用 Python 3.10 或更新版本，建议 3.12。')
    base = Path(os.environ.get('RECONCILIATION_VENV') or
                Path.home() / '.venvs' / 'production-sales-finance-reconciliation').expanduser().resolve()
    python = interpreter(base, os.name == 'nt')
    if args == ['setup'] and not python.is_file():
        if base.exists() and (not base.is_dir() or any(base.iterdir())):
            raise SystemExit('目标目录非空且缺少虚拟环境。请另设 RECONCILIATION_VENV。')
        venv.create(base, with_pip=True, symlinks=os.name != 'nt')
    if not python.is_file() or not (base / 'pyvenv.cfg').is_file():
        raise SystemExit('未找到专用环境，请先运行 run.py setup。')
    if args == ['setup']:
        command = ['-m', 'pip', 'install', '-r', str(ROOT / 'requirements.txt')]
    elif args == ['check']:
        command = ['-m', 'unittest', 'discover', '-s', str(ROOT / 'tests')]
    else:
        target = ROOT / 'scripts' / Path(args[0]).name
        if args[0] not in (target.name, 'scripts/'+target.name, str(Path('scripts')/target.name)) or not (
                target.suffix == '.py' and target.is_file() and target.resolve().parent == ROOT/'scripts'):
            raise SystemExit('请指定包内 scripts/ 下的专项脚本。')
        command = [str(target), *args[1:]]
    return subprocess.call([str(python), '-X', 'utf8', '-B', *command],
                           env=dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8'))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
