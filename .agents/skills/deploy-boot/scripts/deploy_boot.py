#!/usr/bin/env python3
"""Deploy three boot artifacts over SSH; no flash writes or reboot."""
import argparse
from datetime import datetime
import hashlib
import io
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile

FILES = ('BOOT.BIN', 'boot.scr', 'image.ub')

# POSIX sh and utilities available on the PetaLinux board (no Python required).
REMOTE_SH = r'''
set -eu
mode=$1; dest=$2; stamp=$3
shift 3
fail() { echo "ERROR: $*" >&2; exit 1; }
digest() { sha256sum "$1" | awk '{print $1}'; }
[ -d "$dest" ] && [ -w "$dest" ] && [ -x "$dest" ] || fail "Destination is not writable: $dest"
stage=''
locked=0
cleanup() {
    [ -z "$stage" ] || rm -rf "$stage"
    [ "$locked" = 0 ] || rmdir "$dest/.deploy-boot.lock"
    :
}
if [ "$mode" = apply ]; then
    mkdir "$dest/.deploy-boot.lock" || fail "Deployment lock exists; inspect it before retrying"
    locked=1
    trap cleanup 0
    trap 'exit 130' 1 2 15
else
    [ ! -e "$dest/.deploy-boot.lock" ] || fail "Deployment lock exists"
fi
changes=''
backups=''
checks=''
for name in BOOT.BIN boot.scr image.ub; do
    expected=$1; baseline=$2
    shift 2
    file="$dest/$name"
    [ ! -L "$file" ] || fail "Refusing symlink: $file"
    if [ -e "$file" ]; then
        [ -f "$file" ] && [ -r "$file" ] || fail "Not a readable regular file: $file"
        old=$(digest "$file")
    else
        old=MISSING
    fi
    [ "$baseline" = ANY ] || [ "$baseline" = "$old" ] || fail "$name changed since inspection; inspect again"
    checks="${checks}${expected}  ${name}
"
    if [ "$expected" = "$old" ]; then
        printf 'SAME\t%s\t%s\n' "$name" "$old"
    else
        printf 'CHANGE\t%s\t%s\n' "$name" "$old"
        changes="$changes $name"
        [ "$old" = MISSING ] || backups="$backups $name"
    fi
done
if [ -n "$backups" ]; then
    [ ! -L "$dest/backup" ] || fail "Refusing symlink: $dest/backup"
    if [ -e "$dest/backup" ]; then
        [ -d "$dest/backup" ] && [ -w "$dest/backup" ] && [ -x "$dest/backup" ] || fail "Backup directory is not writable: $dest/backup; no boot files replaced"
    fi
    [ ! -e "$dest/backup/$stamp" ] || fail "Backup timestamp already exists: $stamp"
fi
[ "$mode" = apply ] || exit 0
[ -n "$changes" ] || exit 0
stage=$(mktemp -d "$dest/.deploy-boot.XXXXXX")
tar -xf - -C "$stage"
# Verify all staged files before backing up or replacing any active file.
for name in $changes; do
    [ -f "$stage/$name" ] && [ ! -L "$stage/$name" ] || fail "Missing staged file: $name"
    expected=$(printf '%s' "$checks" | awk -v n="$name" '$2 == n {print $1}')
    [ "$(digest "$stage/$name")" = "$expected" ] || fail "Staged checksum mismatch: $name"
    chmod 0644 "$stage/$name"
done
# Finish and verify every required backup before the first replacement.
if [ -n "$backups" ]; then
    mkdir -p "$dest/backup"
    mkdir "$dest/backup/$stamp"
    echo "BACKUP_DIR $dest/backup/$stamp"
    for name in $backups; do
        cp -p "$dest/$name" "$dest/backup/$stamp/$name"
        [ "$(digest "$dest/$name")" = "$(digest "$dest/backup/$stamp/$name")" ] || fail "Backup checksum mismatch: $name"
        echo "BACKUP $name"
    done
fi
for name in $changes; do
    mv -f "$stage/$name" "$dest/$name"
    echo "DEPLOY $name"
done
cd "$dest"
printf '%s' "$checks" | sha256sum -c -
sync
'''


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('/home/chang/pocketut/iso/images/linux'))
    parser.add_argument('--host', default='petalinux@192.168.10.2')
    parser.add_argument('--destination', default='/home/petalinux/boot')
    parser.add_argument('--check', action='store_true', help='Only compare files and check backup permissions; no remote writes')
    args = parser.parse_args()
    if args.host.startswith('-') or not args.destination.startswith('/'):
        parser.error('Host must not start with -; destination must be absolute')
    for name in FILES:
        path = args.source / name
        if not path.is_file() or path.stat().st_size == 0:
            parser.error(f'Missing or empty artifact: {path}')
    # Snapshot local files so the uploaded archive matches the hashes inspected.
    with tempfile.TemporaryDirectory(prefix='deploy-boot-') as temp:
        snapshot = Path(temp)
        for name in FILES:
            shutil.copyfile(args.source / name, snapshot / name)
        hashes = {name: sha256(snapshot / name) for name in FILES}
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')

        def remote(mode, baselines, payload=None):
            params = [mode, args.destination, stamp]
            for name in FILES:
                params.extend([hashes[name], baselines[name]])
            command = shlex.join(['sh', '-c', REMOTE_SH, 'deploy-boot', *params])
            result = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                                     '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3',
                                     args.host, command], input=payload, capture_output=True)
            output = result.stdout.decode(errors='replace')
            print(output, end='', flush=True)
            if result.stderr:
                print(result.stderr.decode(errors='replace'), end='', file=sys.stderr)
            if result.returncode:
                raise RuntimeError(f'SSH {mode} failed (exit {result.returncode}); stopped without automatic retry')
            return output

        output = remote('check', dict.fromkeys(FILES, 'ANY'))
        baselines = {}
        changed = []
        for line in output.splitlines():
            fields = line.split('\t')
            if len(fields) == 3 and fields[0] in ('SAME', 'CHANGE') and fields[1] in FILES:
                status, name, old = fields
                baselines[name] = old
                if status == 'CHANGE':
                    changed.append(name)
        if set(baselines) != set(FILES):
            raise RuntimeError('Incomplete remote inspection; no files uploaded')
        if args.check:
            print('CHECK complete; no remote files changed.')
        elif not changed:
            print('All three artifacts match; nothing to deploy.')
        else:
            archive = io.BytesIO()
            with tarfile.open(fileobj=archive, mode='w') as tar:
                for name in changed:
                    tar.add(snapshot / name, arcname=name, recursive=False)
            remote('apply', baselines, archive.getvalue())
            # Fresh comparison also covers a failed/incomplete final verification.
            remote('check', hashes)
            print('Deployment complete; all three SHA-256 hashes verified.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        sys.exit(1)
