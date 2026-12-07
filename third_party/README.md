# Offline phone recognition

- Component: phonenumberslite 9.0.43 (pure Python port of Google libphonenumber). No pip install, network lookup or OS package is needed.
- Upstream: https://github.com/daviddrysdale/python-phonenumbers
- License: Apache-2.0; full text in [PHONENUMBERS-LICENSE](PHONENUMBERS-LICENSE).
- Layout: `phonenumbers/` is the upstream runtime source; the generated per-region modules are bundled into a few files. `MANIFEST.sha256` pins every shipped file.
- Do not edit these files by hand. `scripts/phone_privacy.py` verifies the manifest on import, and a missing or modified file stops the skill instead of silently degrading phone detection.
- Rebuild from the pinned wheel: `python tooling/vendor_phonenumbers.py --wheel <phonenumberslite-9.0.43-py2.py3-none-any.whl>`.
