#!/usr/bin/env python3
"""Package the current working code, excluding credentials and local data."""
import argparse
import hashlib
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    files = [ROOT / name for name in (
        'requirements.txt', 'requirements-dev.txt', 'pytest.ini',
        '.env.example', 'README.md', 'lab3/README.md',
        'lab3/MIGRATION.md', 'lab3/package_release.py',
        'm2/m2-tools/load_baseline.py',
    )]
    for directory, suffixes in (
        ('app', {'.py', '.html', '.css', '.js'}),
        ('tests', {'.py'}),
        ('lab3/deploy', {'.service', '.conf', '.sh'}),
    ):
        files.extend(p for p in (ROOT / directory).rglob('*')
                     if p.is_file() and p.suffix in suffixes and '__pycache__' not in p.parts)
    for path in files:
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise SystemExit(f'Refusing symlink or external file: {path.name}')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(args.out, 'x:gz') as archive:
        for path in sorted(files):
            archive.add(path, arcname=str(path.relative_to(ROOT)), recursive=False)
    digest = hashlib.sha256(args.out.read_bytes()).hexdigest()
    checksum = args.out.with_name(args.out.name + '.sha256')
    checksum.write_text(f'{digest}  {args.out.name}\n')
    print(f'Archive: {args.out.resolve()} ({len(files)} files)')
    print(f'SHA256: {digest}')


if __name__ == '__main__':
    main()
