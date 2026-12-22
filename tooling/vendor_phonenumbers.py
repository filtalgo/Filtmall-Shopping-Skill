#!/usr/bin/env python3
"""Regenerate the bundled pure-Python phone metadata component.

Maintainer tool. The skill never imports this script; it only ships its output.

Component: phonenumberslite 9.0.43 (Python port of Google libphonenumber,
Apache-2.0, see ../third_party/PHONENUMBERS-LICENSE.txt). The wheel is pinned by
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
  4. serialize the merged modules into ``third_party/phonenumbers_bundle.json``
     (plain UTF-8 JSON, keeping runtime directories <= 2 levels) and write
     ``third_party/manifest.json``, which ``scripts/phone_privacy.py`` verifies
     at startup.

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
BUNDLE = THIRD_PARTY / 'phonenumbers_bundle.json'
MANIFEST = THIRD_PARTY / 'manifest.json'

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
    with tempfile.TemporaryDirectory() as tmpdir:
        target = Path(tmpdir) / 'phonenumbers'
        target.mkdir(parents=True)
        with zipfile.ZipFile(wheel) as archive:
            for info in archive.infolist():
                name = info.filename
                if not name.startswith('phonenumbers/') or not name.endswith('.py'):
                    continue
                destination = target / name[len('phonenumbers/'):]
                destination.parent.mkdir(parents=True, exist_ok=True)
                # Fixed LF output keeps the tree byte-identical on every platform.
                text = archive.read(info).decode('utf-8').replace('\r\n', '\n')
                destination.write_text(text, encoding='utf-8', newline='\n')

        data_dir = target / 'data'
        short_dir = target / 'shortdata'
        merge_alt_formats(data_dir)
        patch_loader(data_dir / '__init__.py',
                     merge_modules(sorted(data_dir.glob('region_*.py')), REGION_BUNDLES, data_dir, 'region'))
        patch_loader(short_dir / '__init__.py',
                     merge_modules(sorted(short_dir.glob('region_*.py')), SHORT_BUNDLES, short_dir, 'region'))

        modules = {}
        files = sorted(path for path in target.rglob('*.py'))
        for path in files:
            rel = path.relative_to(target).as_posix()
            if rel == '__init__.py':
                mod_name = 'phonenumbers'
                is_pkg = True
            elif rel.endswith('/__init__.py'):
                mod_name = 'phonenumbers.' + rel[:-len('/__init__.py')].replace('/', '.')
                is_pkg = True
            else:
                mod_name = 'phonenumbers.' + rel[:-3].replace('/', '.')
                is_pkg = False
            modules[mod_name] = {'is_pkg': is_pkg, 'code': path.read_text(encoding='utf-8').replace('\r\n', '\n')}

    bundle_obj = {'component': PACKAGE, 'version': VERSION, 'modules': modules}
    BUNDLE.write_text(json.dumps(bundle_obj, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n',
                      encoding='utf-8', newline='\n')
    sha = digest(BUNDLE)
    manifest_obj = {'component': PACKAGE, 'version': VERSION, 'files': {BUNDLE.name: sha}}
    MANIFEST.write_text(json.dumps(manifest_obj, ensure_ascii=False, indent=2) + '\n',
                        encoding='utf-8', newline='\n')
    print('%s: %d modules, %.0f KB, sha256 %s'
          % (BUNDLE.relative_to(REPO), len(modules), BUNDLE.stat().st_size / 1024, sha))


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
