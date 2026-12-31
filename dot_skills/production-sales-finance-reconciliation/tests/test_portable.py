"""Offline path, config, attachment and launcher checks."""
from pathlib import Path, PureWindowsPath, PurePosixPath
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from run import interpreter
from reconciliation_db import load_profile
from dingtalk_file import file_env, identical, main


class Portable(unittest.TestCase):
    def test_interpreter(self):
        path = PureWindowsPath('C:/用户/财务 技能')
        self.assertEqual(interpreter(path, True), path / 'Scripts' / 'python.exe')
        self.assertEqual(interpreter(PurePosixPath('/demo'), False), PurePosixPath('/demo/bin/python'))

    def test_profile(self):
        with tempfile.TemporaryDirectory(prefix='核对 空格') as folder:
            profile = Path(folder) / 'erp-mysql.env'
            with patch.dict(os.environ, {'RECONCILIATION_PROFILE_DIR': folder}, clear=True):
                raw = ('DB_HOST=example.invalid\r\nDB_USER=只读\r\n'
                       + 'DB_PASSWORD' + '=x=y\r\n')
                profile.write_bytes(raw.encode('utf-8-sig'))
                self.assertEqual(load_profile()['DB_USER'], '只读')
                self.assertEqual(load_profile()['DB_PASSWORD'], 'x=y')
                os.environ['ERP_MYSQL_DB_READONLY'] = '0'
                with self.assertRaises(ValueError):
                    load_profile()

    def test_file_compare(self):
        with tempfile.TemporaryDirectory(prefix='回读 文件') as folder:
            a, b = [Path(folder) / name for name in ('本机.xlsx', '钉钉.xlsx')]
            a.write_bytes(b'123')
            b.write_bytes(b'123')
            self.assertTrue(identical(a, b))
            self.assertFalse(identical(a, a))
            b.write_bytes(b'124')
            self.assertFalse(identical(a, b))

    def test_mock_delivery(self):
        from openpyxl import Workbook
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '核对 工作簿.xlsx'
            Workbook().save(path)
            args = ['helper', 'send', '--robot', 'mock', '--group', 'test', '--book', str(path), '--authorized']
            with patch.dict(os.environ, {'HTTP_PROXY': 'test'}), patch.object(sys, 'argv', args), \
                    patch('shutil.which', return_value='dws.exe'), patch.object(subprocess, 'call', return_value=0) as call:
                self.assertEqual(main(), 0)
                self.assertIn(str(path.resolve()), call.call_args.args[0])
                self.assertNotIn('HTTP_PROXY', call.call_args.kwargs['env'])
                self.assertEqual(os.environ['HTTP_PROXY'], 'test')
                self.assertEqual(file_env()['NO_PROXY'], '*')
