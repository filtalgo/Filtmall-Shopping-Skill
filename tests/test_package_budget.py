"""Keep the shipped skill folder inside the SkillHub publishing budget.

The generated region snapshot and the bundled phone component are the two large
directories; this test fails when either grows back over the limits instead of
discovering it at upload time.

Notes:
- ``__pycache__`` and ``.git`` are excluded from the size/file count because they
  are local artifacts; delete ``__pycache__`` before uploading a package.
- Binary extensions are rejected outright (the phone component used to be a
  wheel and was refused by SkillHub).
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKIPPED_DIRS = {'.git', '__pycache__', 'node_modules', '.venv'}
FORBIDDEN_SUFFIXES = {'.whl', '.zip', '.pyc', '.pyd', '.so', '.dll', '.dylib', '.exe', '.pkl'}
LIMIT_BYTES = 3 * 1024 * 1024
LIMIT_FILES = 100


def package_files():
    for path in ROOT.rglob('*'):
        relative = path.relative_to(ROOT)
        if path.is_file() and not any(part in SKIPPED_DIRS for part in relative.parts):
            yield path, relative


class PackageBudgetTests(unittest.TestCase):
    def test_total_size_fits_publishing_budget(self):
        files = list(package_files())
        total = sum(path.stat().st_size for path, _ in files)
        self.assertLessEqual(
            total, LIMIT_BYTES,
            'skill folder is %.2f MB, budget is %.0f MB' % (total / 1024 / 1024, LIMIT_BYTES / 1024 / 1024))

    def test_no_packaged_binary_artifacts(self):
        files = list(package_files())
        offending = sorted(str(relative) for path, relative in files
                           if path.suffix.lower() in FORBIDDEN_SUFFIXES)
        self.assertEqual(offending, [], 'binary files cannot be published: %s' % offending)
        stray = sorted(str(path.relative_to(ROOT)) for path in ROOT.rglob('*.pyc')
                       if '__pycache__' not in path.parts)
        self.assertEqual(stray, [])

    def test_file_count_fits_publishing_budget(self):
        count = len(list(package_files()))
        self.assertLessEqual(count, LIMIT_FILES,
                             'skill folder has %d files, budget is %d' % (count, LIMIT_FILES))


if __name__ == '__main__':
    unittest.main()
