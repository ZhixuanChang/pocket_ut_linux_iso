"""Exercise deployment against a local shell in place of the SSH transport."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('deploy_boot.py')
FILES = ('BOOT.BIN', 'boot.scr', 'image.ub')


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.src = root / 'source'
        self.dest = root / "board boot's files"
        self.src.mkdir()
        self.dest.mkdir()
        (self.dest / 'backup' / '20180313-114925').mkdir(parents=True)
        (self.dest / 'backup' / '20180313-114925' / 'mtd0.bak').write_bytes(b'flash dump')
        for name in FILES:
            (self.src / name).write_bytes(('new ' + name).encode())
            (self.dest / name).write_bytes(('old ' + name).encode())
        (self.dest / 'rootfs.tar.gz').write_bytes(b'untouched rootfs')
        bindir = root / 'bin'
        bindir.mkdir()
        ssh = bindir / 'ssh'
        ssh.write_text('''#!/usr/bin/env python3
import os, pathlib, shlex, sys
command = sys.argv[-1]
parts = shlex.split(command)
mode, dest = parts[4:6]
marker = pathlib.Path(dest) / 'applied.marker'
if os.environ.get('CHANGE_AFTER_APPLY'):
    if mode == 'apply':
        marker.touch()
    elif marker.exists():
        (pathlib.Path(dest) / 'image.ub').unlink()
os.execv('/bin/sh', ['sh', '-c', command])
''')
        ssh.chmod(0o755)
        self.env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ['PATH'])

    def run_deploy(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), '--source', str(self.src),
                               '--destination', str(self.dest), *args],
                              env=self.env, capture_output=True, text=True)

    def test_backups_precede_replacement_and_rerun_is_noop(self):
        (self.dest / 'boot.scr').write_bytes(b'new boot.scr')
        unchanged_stat = (self.dest / 'boot.scr').stat()
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        versions = [p for p in (self.dest / 'backup').iterdir() if p.name != '20180313-114925']
        self.assertEqual(len(versions), 1)
        self.assertEqual((versions[0] / 'BOOT.BIN').read_bytes(), b'old BOOT.BIN')
        self.assertEqual((versions[0] / 'image.ub').read_bytes(), b'old image.ub')
        self.assertFalse((versions[0] / 'boot.scr').exists())
        for name in FILES:
            self.assertEqual((self.dest / name).read_bytes(), ('new ' + name).encode())
        self.assertEqual((self.dest / 'boot.scr').stat().st_mtime_ns, unchanged_stat.st_mtime_ns)
        self.assertEqual((self.dest / 'rootfs.tar.gz').read_bytes(), b'untouched rootfs')
        self.assertEqual((self.dest / 'backup' / '20180313-114925' / 'mtd0.bak').read_bytes(), b'flash dump')
        before = {p: p.stat().st_mtime_ns for p in self.dest.rglob('*')}
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.dest.rglob('*')})

    def test_check_never_changes_board(self):
        before = {p: p.stat().st_mtime_ns for p in self.dest.rglob('*')}
        result = self.run_deploy('--check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.dest.rglob('*')})

    def test_missing_source_does_not_replace_any_file(self):
        (self.src / 'image.ub').unlink()
        result = self.run_deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.dest / 'BOOT.BIN').read_bytes(), b'old BOOT.BIN')

    def test_backup_failure_does_not_replace_any_file(self):
        backup = self.dest / 'backup'
        backup.chmod(0o555)
        self.addCleanup(backup.chmod, 0o755)
        result = self.run_deploy()
        self.assertNotEqual(result.returncode, 0)
        for name in FILES:
            self.assertEqual((self.dest / name).read_bytes(), ('old ' + name).encode())

    def test_missing_destination_file_is_deployed_without_fake_backup(self):
        (self.dest / 'image.ub').unlink()
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.dest / 'image.ub').read_bytes(), b'new image.ub')
        self.assertFalse(list((self.dest / 'backup').glob('*/image.ub')))

    def test_partial_backup_failure_preserves_all_active_files(self):
        cp = Path(self.tmp.name) / 'bin' / 'cp'
        cp.write_text('#!/bin/sh\ncase "$3" in */image.ub) exit 1;; esac\nexec /bin/cp "$@"\n')
        cp.chmod(0o755)
        result = self.run_deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(list((self.dest / 'backup').glob('*/BOOT.BIN')))
        for name in FILES:
            self.assertEqual((self.dest / name).read_bytes(), ('old ' + name).encode())

    def test_final_mismatch_cannot_report_success(self):
        self.env['CHANGE_AFTER_APPLY'] = '1'
        result = self.run_deploy()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
