#!/usr/bin/env python3
"""Regenerate the bundled pure-Python phone metadata component.

Maintainer tool. The skill never imports this script; it only ships its output.

Component: phonenumberslite 9.0.43 (Python port of Google libphonenumber,
Apache-2.0, see ../third_party/PHONENUMBERS-LICENSE). The wheel is pinned by
name and SHA-256.

Only packaging-level changes are applied, never recognition logic:
  1. extract ``phonenumbers/**.py`` from the wheel (typing stubs and wheel
     metadata are not shipped);
  2. merge the per-region metadata modules into ``REGION_BUNDLES`` modules and
     the per-region short-number modules into ``SHORT_BUNDLES`` modules;
     merge the ``alt_format_*`` modules into one ``alt_formats.py``;
  3. patch nothing else besides the loader functions in the two generated
     ``__init__.py`` files (and the alt-format import line), so upstream's
     lazy per-region loading keeps working with bundled modules;
  4. rewrite ``third_party/MANIFEST.sha256``, which ``scripts/phone_privacy.py``
     verifies at startup.

The result is ~27 files / ~1 MB instead of ~558 files for the same data and
behavior (validated against tests/fixtures/phone-privacy.json).

Usage:
    python tooling/vendor_phonenumbers.py --wheel <phonenumberslite-9.0.43-*.whl>
    python tooling/vendor_phonenumbers.py   # downloads the pinned wheel from PyPI

Run from anywhere; paths are resolved from this file.
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
THIRD_PARTY = REPO / 'third_party'
TARGET = THIRD_PARTY / 'phonenumbers'
MANIFEST = THIRD_PARTY / 'MANIFEST.sha256'

PACKAGE = 'phonenumberslite'
VERSION = '9.0.43'
WHEEL_NAME = 'phonenumberslite-%s-py2.py3-none-any.whl' % VERSION
WHEEL_SHA256 = '986de6a460e9f67215b00d5ec68e7b909eb7f7830581e54269d413756033913e'

REGION_BUNDLES = 6
SHORT_BUNDLES = 4

METADATA_IMPORT = 'from ..phonemetadata import NumberFormat, PhoneNumberDesc, PhoneMetadata'
LOADER_OLD = ('def _load_region(code):\n'
              '    __import__("region_%s" % code, globals(), locals(),\n'
              '               fromlist=["PHONE_METADATA_%s" % code], level=1)\n')


def fetch_wheel(destination):
    url = 'https://pypi.org/pypi/%s/%s/json' % (PACKAGE, VERSION)
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.load(response)
    for entry in payload.get('urls', []):
        if entry.get('filename') == WHEEL_NAME:
            with urllib.request.urlopen(entry['url'], timeout=60) as response:
                destination.write_bytes(response.read())
            return
    raise SystemExit('PyPI does not offer %s' % WHEEL_NAME)


def check_wheel(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != WHEEL_SHA256:
        raise SystemExit('%s is not the pinned wheel (sha256 %s)' % (path.name, digest))


def module_body(path):
    lines = path.read_text(encoding='utf-8').splitlines()
    if not lines or not lines[0].startswith('"""'):
        raise SystemExit('unexpected module preamble in %s' % path)
    body = [line for line in lines[1:] if not line.startswith('from ..phonemetadata import')]
    return '\n'.join(body).strip('\n')


def split_chunks(items, count):
    size = (len(items) + count - 1) // count
    return [items[index:index + size] for index in range(0, len(items), size)]


def merge_modules(files, groups, directory, prefix):
    mapping = {}
    for number, chunk in enumerate(split_chunks(files, groups)):
        name = '%s_bundle_%02d' % (prefix, number)
        parts = [METADATA_IMPORT, '']
        for path in chunk:
            mapping[path.stem.split('_', 1)[1]] = name
            parts.append('# ---- %s ----' % path.name)
            parts.append(module_body(path))
        (directory / (name + '.py')).write_text('\n\n'.join(parts) + '\n', encoding='utf-8', newline='\n')
        for path in chunk:
            path.unlink()
    return mapping


def bundle_table(mapping):
    return ',\n    '.join('%r: %r' % (code, group) for code, group in sorted(mapping.items()))


def patch_loader(init, mapping):
    new = ('_REGION_BUNDLES = {\n    %s,\n}\n\n'
           'def _load_region(code):\n'
           '    __import__(_REGION_BUNDLES[str(code)], globals(), locals(), [], level=1)\n') % bundle_table(mapping)
    text = init.read_text(encoding='utf-8')
    if LOADER_OLD not in text:
        raise SystemExit('unexpected loader in %s' % init)
    init.write_text(text.replace(LOADER_OLD, new), encoding='utf-8', newline='\n')


def merge_alt_formats(data_dir):
    alt = sorted(data_dir.glob('alt_format_*.py'))
    parts = ['from ..phonemetadata import NumberFormat', '']
    for path in alt:
        parts.append('# ---- %s ----' % path.name)
        parts.append(module_body(path))
    (data_dir / 'alt_formats.py').write_text('\n\n'.join(parts) + '\n', encoding='utf-8', newline='\n')
    for path in alt:
        path.unlink()

    init = data_dir / '__init__.py'
    lines = init.read_text(encoding='utf-8').splitlines()
    merged = []
    inserted = False
    for line in lines:
        if line.startswith('from .alt_format_'):
            if not inserted:
                merged.append('from .alt_formats import *  # noqa: F401,F403')
                inserted = True
            continue
        merged.append(line)
    if not inserted:
        raise SystemExit('alt-format imports not found in %s' % init)
    init.write_text('\n'.join(merged) + '\n', encoding='utf-8', newline='\n')


def digest(path):
    # Keep line endings out of the hash so a checkout cannot break verification.
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def build(wheel):
    if TARGET.exists():
        shutil.rmtree(TARGET)
    TARGET.mkdir(parents=True)
    with zipfile.ZipFile(wheel) as archive:
        for info in archive.infolist():
            name = info.filename
            if not name.startswith('phonenumbers/') or not name.endswith('.py'):
                continue
            destination = TARGET / name[len('phonenumbers/'):]
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Fixed LF output keeps the tree byte-identical on every platform.
            text = archive.read(info).decode('utf-8').replace('\r\n', '\n')
            destination.write_text(text, encoding='utf-8', newline='\n')

    data_dir = TARGET / 'data'
    short_dir = TARGET / 'shortdata'
    merge_alt_formats(data_dir)
    patch_loader(data_dir / '__init__.py',
                 merge_modules(sorted(data_dir.glob('region_*.py')), REGION_BUNDLES, data_dir, 'region'))
    patch_loader(short_dir / '__init__.py',
                 merge_modules(sorted(short_dir.glob('region_*.py')), SHORT_BUNDLES, short_dir, 'region'))

    files = sorted(path for path in TARGET.rglob('*.py'))
    lines = ['%s  %s' % (digest(path), path.relative_to(THIRD_PARTY).as_posix()) for path in files]
    MANIFEST.write_text('\n'.join(lines) + '\n', encoding='ascii', newline='\n')
    total = sum(path.stat().st_size for path in TARGET.rglob('*') if path.is_file())
    print('%s: %d files, %.0f KB, manifest %d entries'
          % (TARGET.relative_to(REPO), len(files), total / 1024, len(lines)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--wheel', type=Path, help='pinned %s (default: download from PyPI)' % WHEEL_NAME)
    args = parser.parse_args()
    if args.wheel is not None:
        wheel = args.wheel
    else:
        handle = tempfile.NamedTemporaryFile(suffix='.whl', delete=False)
        handle.close()
        wheel = Path(handle.name)
        try:
            fetch_wheel(wheel)
        except BaseException:
            wheel.unlink(missing_ok=True)
            raise
    try:
        check_wheel(wheel)
        build(wheel)
    finally:
        if args.wheel is None:
            wheel.unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
