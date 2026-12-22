#!/usr/bin/env python3
"""Build clean distributable Skill zips for SkillHub, WorkBuddy, and ClawHub.

Packaging rules enforced automatically:
1. Runtime allowlist only (excludes .git, .github, tests, tooling, __pycache__, etc.).
2. Maximum 2-level layout inside skill root: <file> or <subdir>/<file>.
3. Strict file extension allowlist compatible with SkillHub / WorkBuddy security policies.
4. Package budget: <= 100 runtime files and <= 3 MB uncompressed.
"""

import argparse
from pathlib import Path
import re
import sys
import zipfile

REPO = Path(__file__).resolve().parents[1]
ARCHIVE_ROOT = 'filtmall-shopping'
RUNTIME_ROOT_FILES = ('SKILL.md', 'README.md', 'README_en.md', 'LICENSE.txt', 'defaults.json')
RUNTIME_SUBDIRS = ('agents', 'assets', 'data', 'references', 'scripts', 'third_party')
ALLOWED_EXTENSIONS = {'.md', '.py', '.json', '.txt', '.yaml', '.yml', '.png'}
SKIPPED_NAMES = {'__pycache__', '.DS_Store', 'Thumbs.db'}
SKIPPED_SUFFIXES = {'.pyc', '.pyo'}
MAX_FILES = 100
MAX_BYTES = 3 * 1024 * 1024

TARGETS = {
    'standard': {
        'filename': 'filtmall-shopping-v{version}.zip',
        'root': 'filtmall-shopping',
        'description': '标准合规发布包（顶层目录 filtmall-shopping/，兼容 SkillHub、WorkBuddy 及标准解压安装；<=2 层目录、无 .sha256/无扩展名文件、<=100 文件、<=3MB、校验 WorkBuddy frontmatter）',
    },
    'clawhub': {
        'filename': 'filtmall-shopping-clawhub-v{version}.zip',
        'root': '',
        'description': 'ClawHub / 扁平根目录上传包（SKILL.md 直接位于 zip 根目录）',
    },
}


REQUIRED_FRONTMATTER_KEYS = ('version', 'display_name', 'display_name_en', 'description_zh', 'description_en')


def read_skill_version(repo_root=REPO):
    text = (Path(repo_root) / 'SKILL.md').read_text(encoding='utf-8')
    match = re.search(r'(?m)^\s*version:\s*"([^"]+)"', text)
    return match.group(1) if match else '0.0.0'


def validate_frontmatter(repo_root=REPO):
    text = (Path(repo_root) / 'SKILL.md').read_text(encoding='utf-8')
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        raise ValueError('SKILL.md missing YAML frontmatter opening ---')
    try:
        end_idx = lines.index('---', 1)
    except ValueError:
        raise ValueError('SKILL.md missing YAML frontmatter closing ---') from None
    fm_lines = lines[1:end_idx]
    top_values = {}
    meta_version = None
    in_metadata = False
    for line in fm_lines:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if not line.startswith((' ', '\t')):
            in_metadata = line.strip() == 'metadata:'
            if ':' in line:
                key, val = line.split(':', 1)
                top_values[key.strip()] = val.strip().strip('"').strip("'")
        elif in_metadata:
            stripped = line.strip()
            if stripped.startswith('version:'):
                meta_version = stripped.split(':', 1)[1].strip().strip('"').strip("'")

    missing = [k for k in REQUIRED_FRONTMATTER_KEYS if not top_values.get(k)]
    if missing:
        raise ValueError('SKILL.md frontmatter missing required top-level fields: %s' % ', '.join(missing))
    if meta_version and top_values.get('version') != meta_version:
        raise ValueError(
            'SKILL.md version mismatch: top-level %r != metadata.version %r'
            % (top_values.get('version'), meta_version)
        )


def collect_runtime_files(repo_root=REPO):
    root = Path(repo_root).resolve()
    validate_frontmatter(root)
    files = []
    for name in RUNTIME_ROOT_FILES:
        path = root / name
        if not path.is_file():
            raise ValueError('Missing required root file: %s' % name)
        files.append((path, Path(name)))

    for subdir in RUNTIME_SUBDIRS:
        base = root / subdir
        if not base.is_dir():
            raise ValueError('Missing required runtime directory: %s' % subdir)
        for path in sorted(base.rglob('*')):
            if not path.is_file():
                continue
            rel = path.relative_to(root)
            if any(part in SKIPPED_NAMES for part in rel.parts) or path.suffix.lower() in SKIPPED_SUFFIXES:
                continue
            files.append((path, rel))

    validate_runtime_files(files)
    return files


def validate_runtime_files(files):
    errors = []
    total_bytes = 0
    for src, rel in files:
        parts = rel.parts
        # Relative path inside <skill-root>/ must be <file> (len=1) or <dir>/<file> (len=2).
        if len(parts) < 1 or len(parts) > 2:
            errors.append('Directory depth exceeds 2 levels (%d): %s' % (len(parts) + 1, rel.as_posix()))
        ext = rel.suffix.lower()
        if not ext or ext not in ALLOWED_EXTENSIONS:
            errors.append('Disallowed or missing extension (%s): %s' % (ext or '<none>', rel.as_posix()))
        total_bytes += src.stat().st_size
    if len(files) > MAX_FILES:
        errors.append('Runtime file count exceeds budget (%d > %d)' % (len(files), MAX_FILES))
    if total_bytes > MAX_BYTES:
        errors.append('Runtime size exceeds budget (%.2f MB > %.0f MB)' % (total_bytes / 1024 / 1024, MAX_BYTES / 1024 / 1024))
    if errors:
        raise ValueError('Packaging compliance check failed:\n- ' + '\n- '.join(errors))


def _write_archive(output_path, root, files, archive_root):
    output_path = Path(output_path).resolve()
    if output_path.parent == root or root in output_path.parents:
        raise ValueError('Refusing to write archive inside repository root: %s' % output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for src, rel in files:
            arcname = ('%s/%s' % (archive_root, rel.as_posix())) if archive_root else rel.as_posix()
            info = zipfile.ZipInfo(arcname, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, src.read_bytes())
    return output_path


def pack_skill(output_path=None, repo_root=REPO, target='standard', version=None):
    if target not in TARGETS:
        raise ValueError('Unknown packaging target %r (expected one of: %s)' % (target, ', '.join(TARGETS)))
    root = Path(repo_root).resolve()
    files = collect_runtime_files(root)
    spec = TARGETS[target]
    ver = (version or read_skill_version(root)).lstrip('v')
    if output_path is None:
        output_path = root.parent / spec['filename'].format(version=ver)
    packed = _write_archive(output_path, root, files, spec['root'])
    return packed, files


def pack_all_targets(out_dir, repo_root=REPO, version=None):
    root = Path(repo_root).resolve()
    files = collect_runtime_files(root)
    ver = (version or read_skill_version(root)).lstrip('v')
    dest = Path(out_dir).resolve()
    if dest == root or root in dest.parents:
        raise ValueError('Refusing to write release archives inside repository root: %s' % dest)
    results = []
    for target, spec in TARGETS.items():
        packed = _write_archive(dest / spec['filename'].format(version=ver), root, files, spec['root'])
        results.append((target, packed, files))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Destination .zip path (must be outside the repo)')
    parser.add_argument('--target', choices=tuple(TARGETS), default='standard', help='Distribution target layout')
    parser.add_argument('--all', action='store_true', help='Build all platform release zips into --out-dir')
    parser.add_argument('--out-dir', type=Path, help='Output directory for --all (must be outside the repo)')
    parser.add_argument('--version', help='Override version string used in archive filenames (leading v stripped)')
    parser.add_argument('--check-only', action='store_true', help='Validate layout without writing a zip')
    args = parser.parse_args()
    if args.check_only:
        files = collect_runtime_files(REPO)
        total_kb = sum(src.stat().st_size for src, _ in files) / 1024.0
        print('Compliance OK: %d runtime files (%.1f KB) verified' % (len(files), total_kb))
        return 0
    if args.all:
        out_dir = args.out_dir or (REPO.parent / 'filtmall-release-assets')
        for target, out, files in pack_all_targets(out_dir, REPO, version=args.version):
            size_kb = out.stat().st_size / 1024.0
            print('[%s] Packed %d files (%.1f KB) -> %s' % (target, len(files), size_kb, out))
        return 0
    out, files = pack_skill(args.output, REPO, target=args.target, version=args.version)
    size_kb = out.stat().st_size / 1024.0
    print('[%s] Packed %d files (%.1f KB) -> %s' % (args.target, len(files), size_kb, out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
