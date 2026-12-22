from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tooling'))

import pack_skill  # noqa: E402


class PackagingComplianceTests(unittest.TestCase):
    def test_runtime_layout_satisfies_two_level_depth_and_extension_allowlist(self):
        pack_skill.validate_frontmatter(ROOT)
        files = pack_skill.collect_runtime_files(ROOT)
        self.assertGreater(len(files), 10)
        for _, rel in files:
            self.assertLessEqual(len(rel.parts), 2, f'exceeds 2-level layout: {rel}')
            self.assertIn(rel.suffix.lower(), pack_skill.ALLOWED_EXTENSIONS, f'disallowed extension: {rel}')

    def test_pack_skill_builds_clean_archive_without_dev_directories(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_zip = Path(tmpdir) / 'dist.zip'
            packed_path, files = pack_skill.pack_skill(out_zip, ROOT)
            self.assertTrue(packed_path.is_file())
            with zipfile.ZipFile(packed_path) as archive:
                names = archive.namelist()
            self.assertEqual(len(names), len(files))
            self.assertFalse(any('/tests/' in n or '/.github/' in n or '/tooling/' in n for n in names))
            self.assertTrue(all(len(Path(n).parts) <= 3 for n in names))
            self.assertIn('filtmall-shopping/SKILL.md', names)
            self.assertIn('filtmall-shopping/LICENSE.txt', names)
            self.assertIn('filtmall-shopping/third_party/manifest.json', names)
            self.assertIn('filtmall-shopping/third_party/phonenumbers_bundle.json', names)
            self.assertIn('filtmall-shopping/third_party/PHONENUMBERS-LICENSE.txt', names)

    def test_pack_all_targets_creates_platform_specific_archives(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            results = pack_skill.pack_all_targets(tmpdir, ROOT, version='v3.0.3')
            by_target = {target: path for target, path, _ in results}
            self.assertEqual(set(by_target), {'standard', 'clawhub'})
            self.assertEqual(by_target['standard'].name, 'filtmall-shopping-v3.0.3.zip')
            self.assertEqual(by_target['clawhub'].name, 'filtmall-shopping-clawhub-v3.0.3.zip')

            with zipfile.ZipFile(by_target['standard']) as zf:
                names = zf.namelist()
                self.assertIn('filtmall-shopping/SKILL.md', names)
                self.assertTrue(all(n.startswith('filtmall-shopping/') for n in names))
                self.assertTrue(all(len(Path(n).parts) <= 3 for n in names))
                self.assertFalse(any(n.endswith('.sha256') for n in names))

            with zipfile.ZipFile(by_target['clawhub']) as zf:
                names = zf.namelist()
                self.assertIn('SKILL.md', names)
                self.assertTrue(all(len(Path(n).parts) <= 2 for n in names))


if __name__ == '__main__':
    unittest.main()
