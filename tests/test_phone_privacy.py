from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PROBE = ('from phone_privacy import contains_phone\n'
         "assert contains_phone('+8613812345678')\n"
         "assert not contains_phone('测试路12号1202室')\n"
         "print('offline passed')\n")


class OfflinePhonePrivacyTests(unittest.TestCase):
    def test_copied_skill_works_without_site_packages_and_rejects_missing_or_corrupt_component(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            ignore = shutil.ignore_patterns('__pycache__', '*.pyc')
            shutil.copytree(root / 'scripts', target / 'scripts', ignore=ignore)
            shutil.copytree(root / 'third_party', target / 'third_party', ignore=ignore)
            script = target / 'scripts/probe.py'
            script.write_text(PROBE, encoding='utf-8')
            self.assertEqual(self.run_probe(script), 'offline passed')

            bundle = target / 'third_party/phonenumbers/data/region_bundle_00.py'
            original = bundle.read_bytes()
            bundle.write_bytes(original + b'\n# corrupted\n')
            self.assert_rejected(script)
            bundle.write_bytes(original)

            manifest = target / 'third_party/MANIFEST.sha256'
            manifest_text = manifest.read_text(encoding='ascii')
            manifest.unlink()
            self.assert_rejected(script)
            manifest.write_text(manifest_text, encoding='ascii')

            bundle.unlink()
            self.assert_rejected(script)

    def run_probe(self, script):
        result = subprocess.run([sys.executable, '-S', str(script)], capture_output=True,
                                text=True, encoding='utf-8', errors='replace')
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def assert_rejected(self, script):
        result = subprocess.run([sys.executable, '-S', str(script)], capture_output=True,
                                text=True, encoding='utf-8', errors='replace')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('missing or corrupt', result.stderr)
        self.assertNotIn('+8613812345678', result.stdout)


if __name__ == '__main__':
    unittest.main()
