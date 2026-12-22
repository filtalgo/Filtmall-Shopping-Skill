# Offline phone recognition

- Component: phonenumberslite 9.0.43 (pure Python port of Google libphonenumber). No pip install, network lookup or OS package is needed.
- Upstream: https://github.com/daviddrysdale/python-phonenumbers
- License: Apache-2.0; full text in [PHONENUMBERS-LICENSE.txt](PHONENUMBERS-LICENSE.txt).
- Layout: `phonenumbers_bundle.json` stores the upstream Python modules as plain UTF-8 JSON (keeping directory depth <= 2 levels and extensions within standard allowlists). `manifest.json` pins the SHA-256 digest of the shipped bundle.
- Do not edit these files by hand. `scripts/phone_privacy.py` verifies `manifest.json` on import and loads the modules in memory via `importlib.abc`, stopping the skill instead of silently degrading if missing or modified.
- Rebuild from the pinned wheel: `python tooling/vendor_phonenumbers.py --wheel <phonenumberslite-9.0.43-py2.py3-none-any.whl>`.
