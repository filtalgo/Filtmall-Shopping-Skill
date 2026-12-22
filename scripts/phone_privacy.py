"""Offline libphonenumber recognition; never fall back to format-specific regexes."""
import hashlib
import importlib.abc
import importlib.machinery
import json
from pathlib import Path
import sys
import unicodedata

THIRD_PARTY = Path(__file__).resolve().parents[1] / 'third_party'
MANIFEST = THIRD_PARTY / 'manifest.json'
BUNDLE_NAME = 'phonenumbers_bundle.json'
VERSION = '9.0.43'
ERROR = 'Bundled phone privacy component is missing or corrupt'


def _digest(path):
    # Line endings are not part of the component; a checkout may rewrite them.
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def _verify_and_load_bundle():
    try:
        manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError):
        raise RuntimeError(ERROR) from None
    if not isinstance(manifest, dict) or manifest.get('version') != VERSION:
        raise RuntimeError(ERROR)
    files = manifest.get('files')
    if not isinstance(files, dict) or BUNDLE_NAME not in files:
        raise RuntimeError(ERROR)
    expected = files.get(BUNDLE_NAME)
    if not isinstance(expected, str) or len(expected) != 64:
        raise RuntimeError(ERROR)
    bundle_path = THIRD_PARTY / BUNDLE_NAME
    try:
        if not bundle_path.is_file() or _digest(bundle_path) != expected:
            raise RuntimeError(ERROR)
        payload = json.loads(bundle_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError):
        raise RuntimeError(ERROR) from None
    if not isinstance(payload, dict) or payload.get('version') != VERSION:
        raise RuntimeError(ERROR)
    modules = payload.get('modules')
    if not isinstance(modules, dict) or 'phonenumbers' not in modules:
        raise RuntimeError(ERROR)
    return modules


class _BundledPhoneLoader(importlib.abc.Loader):
    def __init__(self, fullname, code, is_pkg):
        self._fullname = fullname
        self._code = code
        self._is_pkg = is_pkg

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        module.__file__ = '<bundled:%s>' % self._fullname
        if self._is_pkg:
            module.__path__ = []
            module.__package__ = self._fullname
        else:
            module.__package__ = self._fullname.rpartition('.')[0]
        exec(compile(self._code, module.__file__, 'exec'), module.__dict__)


class _BundledPhoneFinder(importlib.abc.MetaPathFinder):
    def __init__(self, modules):
        self._modules = modules

    def find_spec(self, fullname, path, target=None):
        if fullname != 'phonenumbers' and not fullname.startswith('phonenumbers.'):
            return None
        entry = self._modules.get(fullname)
        if not isinstance(entry, dict):
            return None
        code = entry.get('code')
        is_pkg = bool(entry.get('is_pkg'))
        if not isinstance(code, str):
            return None
        return importlib.machinery.ModuleSpec(
            fullname,
            _BundledPhoneLoader(fullname, code, is_pkg),
            is_package=is_pkg,
        )


_modules = _verify_and_load_bundle()
sys.meta_path.insert(0, _BundledPhoneFinder(_modules))
import phonenumbers  # noqa: E402

if getattr(phonenumbers, '__version__', None) != VERSION:
    raise RuntimeError('Unexpected phone privacy component version')


def contains_phone(value):
    normalized = ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char
                         for char in unicodedata.normalize('NFKC', value))
    return next(iter(phonenumbers.PhoneNumberMatcher(
        normalized, 'CN', leniency=phonenumbers.Leniency.POSSIBLE, max_tries=1000,
    )), None) is not None
