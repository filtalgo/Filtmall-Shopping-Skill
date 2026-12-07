"""Offline libphonenumber recognition; never fall back to format-specific regexes."""
import hashlib
from pathlib import Path
import sys
import unicodedata

THIRD_PARTY = Path(__file__).resolve().parents[1] / 'third_party'
MANIFEST = THIRD_PARTY / 'MANIFEST.sha256'
VERSION = '9.0.43'
ERROR = 'Bundled phone privacy component is missing or corrupt'


def _digest(path):
    # Line endings are not part of the component; a checkout may rewrite them.
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def _verify_component():
    try:
        lines = MANIFEST.read_text(encoding='ascii').splitlines()
    except OSError:
        raise RuntimeError(ERROR) from None
    if not lines:
        raise RuntimeError(ERROR)
    for line in lines:
        digest, separator, relative = line.partition('  ')
        path = THIRD_PARTY / relative
        if (separator != '  ' or len(digest) != 64 or not relative.startswith('phonenumbers/')
                or not path.is_file() or _digest(path) != digest):
            raise RuntimeError(ERROR)


_verify_component()
sys.path.insert(0, str(THIRD_PARTY))
import phonenumbers

if phonenumbers.__version__ != VERSION:
    raise RuntimeError('Unexpected phone privacy component version')


def contains_phone(value):
    normalized = ''.join(str(unicodedata.decimal(char)) if char.isdecimal() else char
                         for char in unicodedata.normalize('NFKC', value))
    return next(iter(phonenumbers.PhoneNumberMatcher(
        normalized, 'CN', leniency=phonenumbers.Leniency.POSSIBLE, max_tries=1000,
    )), None) is not None
