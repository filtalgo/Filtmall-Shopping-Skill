import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "tooling" / "publish_skill_oss.py"
REPO_ROOT = Path(__file__).resolve().parents[1]


class PublishSkillOssTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("publish_skill_oss", SCRIPT)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def test_normalize_version_and_prefix(self):
        self.assertEqual(self.mod.normalize_version("v2.5.5"), "2.5.5")
        self.assertEqual(self.mod.normalize_version("3.0.2"), "3.0.2")
        for bad in ("2.5.5-rc.1", "latest", "../2.5.5", ""):
            with self.assertRaises(ValueError):
                self.mod.normalize_version(bad)

        self.assertEqual(self.mod.normalize_prefix("/official-go/downloads/"), "official-go/downloads")
        for bad_prefix in ("", "/", "a/../b", "a b"):
            with self.assertRaises(ValueError):
                self.mod.normalize_prefix(bad_prefix)

    def test_dry_run_packages_real_repo_and_validates_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            result = self.mod.publish(
                source_dir=REPO_ROOT,
                version="v3.0.2",
                output_dir=out_dir,
                dry_run=True,
            )
            self.assertTrue(result["dryRun"])
            self.assertFalse(result["uploaded"])
            zip_path = Path(result["archivePath"])
            manifest_path = Path(result["manifestPath"])
            self.assertTrue(zip_path.is_file())
            self.assertTrue(manifest_path.is_file())

            zip_bytes = zip_path.read_bytes()
            expected_sha = hashlib.sha256(zip_bytes).hexdigest()
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["schemaVersion"], 1)
            self.assertEqual(manifest["version"], "3.0.2")
            self.assertEqual(manifest["filename"], "filtmall-shopping-v3.0.2.zip")
            self.assertEqual(manifest["url"], "/downloads/filtmall-shopping-v3.0.2.zip")
            self.assertEqual(manifest["sha256"], expected_sha)
            self.assertEqual(manifest["sizeBytes"], len(zip_bytes))

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("filtmall-shopping/SKILL.md", names)
                self.assertIn("filtmall-shopping/LICENSE.txt", names)
                self.assertTrue(any(n.startswith("filtmall-shopping/scripts/") for n in names))
                self.assertTrue(any(n.startswith("filtmall-shopping/data/") for n in names))
                self.assertTrue(any(n.startswith("filtmall-shopping/third_party/") for n in names))
                self.assertFalse(
                    any(
                        "__pycache__" in n
                        or n.startswith("filtmall-shopping/tests/")
                        or n.startswith("filtmall-shopping/tooling/")
                        or n.startswith("filtmall-shopping/.github/")
                        or n.endswith("publish_skill_oss.py")
                        for n in names
                    )
                )

    def test_s3_request_plan_and_existing_object_matches(self):
        common = dict(
            method="PUT",
            bucket="my-bucket",
            object_key="official-go/downloads/latest.json",
            endpoint="https://s3.oss-cn-beijing.aliyuncs.com",
            region="cn-beijing",
            access_key_id="ak-test",
            secret_access_key="sk-test",
            payload=b"{}",
        )
        origin_vh, path_vh, headers_vh = self.mod.build_s3_request_plan(**common)
        self.assertEqual(origin_vh, ("https", "my-bucket.s3.oss-cn-beijing.aliyuncs.com", None))
        self.assertEqual(path_vh, "/official-go/downloads/latest.json")
        self.assertEqual(headers_vh["host"], "my-bucket.s3.oss-cn-beijing.aliyuncs.com")
        self.assertTrue(headers_vh["authorization"].startswith("AWS4-HMAC-SHA256 "))
        self.assertIn("SignedHeaders=host;x-amz-content-sha256;x-amz-date", headers_vh["authorization"])

        origin_ps, path_ps, _ = self.mod.build_s3_request_plan(**common, force_path_style=True)
        self.assertEqual(origin_ps, ("https", "s3.oss-cn-beijing.aliyuncs.com", None))
        self.assertEqual(path_ps, "/my-bucket/official-go/downloads/latest.json")

        origin_bd, path_bd, _ = self.mod.build_s3_request_plan(
            **{**common, "endpoint": "https://static.example.com"},
            bucket_domain=True,
        )
        self.assertEqual(origin_bd, ("https", "static.example.com", None))
        self.assertEqual(path_bd, "/official-go/downloads/latest.json")

        self.assertTrue(self.mod.existing_object_matches({"x-oss-meta-sha256": "a" * 64}, "a" * 64, "b" * 32))
        self.assertFalse(self.mod.existing_object_matches({"x-oss-meta-sha256": "0" * 64}, "a" * 64, "b" * 32))
        self.assertTrue(self.mod.existing_object_matches({"etag": '"' + "b" * 32 + '"'}, "a" * 64, "b" * 32))
        self.assertFalse(self.mod.existing_object_matches({"etag": '"' + "b" * 32 + '-2"'}, "a" * 64, "b" * 32))

    def test_upload_sequence_idempotency_and_overwrite_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            storage = {}
            call_log = []

            def fake_send(origin, method, path, headers, payload=b"", timeout=30):
                if method == "HEAD":
                    call_log.append(("HEAD", path, dict(headers)))
                    obj = storage.get(path)
                    if obj is None:
                        return 404, {}, b""
                    resp_headers = {"etag": f'"{obj["md5"]}"'}
                    if obj.get("sha256"):
                        resp_headers["x-amz-meta-sha256"] = obj["sha256"]
                    return 200, resp_headers, b""
                if method == "GET":
                    call_log.append(("GET", path, dict(headers)))
                    obj = storage.get(path)
                    if obj is None:
                        return 404, {}, b""
                    resp_headers = {"etag": f'"{obj["md5"]}"'}
                    if obj.get("sha256"):
                        resp_headers["x-amz-meta-sha256"] = obj["sha256"]
                    return 200, resp_headers, obj["body"]
                if method == "PUT":
                    copy_src = headers.get("x-amz-copy-source")
                    op = "COPY" if copy_src else "PUT"
                    call_log.append((op, path, dict(headers)))
                    if copy_src:
                        copied = storage[copy_src]
                        storage[path] = {
                            "body": copied["body"],
                            "md5": copied["md5"],
                            "sha256": headers.get("x-amz-meta-sha256", ""),
                        }
                    else:
                        storage[path] = {
                            "body": payload,
                            "md5": hashlib.md5(payload).hexdigest(),
                            "sha256": headers.get("x-amz-meta-sha256", ""),
                        }
                    return 200, {}, b""
                raise AssertionError(f"unexpected method: {method}")

            env = {
                "SKILL_OSS_BUCKET": "test-bucket",
                "SKILL_OSS_REGION": "cn-beijing",
                "SKILL_OSS_ENDPOINT": "https://s3.oss-cn-beijing.aliyuncs.com",
                "SKILL_OSS_PREFIX": "official-go/downloads",
                "SKILL_OSS_ACCESS_KEY_ID": "test-ak",
                "SKILL_OSS_SECRET_ACCESS_KEY": "test-sk",
                "SKILL_OSS_FORCE_PATH_STYLE": "true",
            }
            with patch.dict(os.environ, env, clear=False), patch.object(
                self.mod, "send_s3_request", side_effect=fake_send
            ):
                first = self.mod.publish(
                    source_dir=REPO_ROOT,
                    version="3.0.2",
                    output_dir=out_dir,
                    skip_verify_public=True,
                )
                self.assertTrue(first["uploaded"])
                self.assertEqual(first["archiveAction"], "uploaded")
                self.assertEqual(
                    [(op, p) for op, p, _ in call_log],
                    [
                        ("HEAD", "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"),
                        ("PUT", "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"),
                        ("PUT", "/test-bucket/official-go/downloads/latest.json"),
                        ("COPY", "/test-bucket/official-go/downloads/filtmall-shopping-latest.zip"),
                    ],
                )
                for _, _, hdrs in call_log:
                    auth = hdrs["authorization"]
                    self.assertTrue(auth.startswith("AWS4-HMAC-SHA256 "))
                    signed_part = auth.split("SignedHeaders=", 1)[1].split(",", 1)[0]
                    signed = set(signed_part.split(";"))
                    self.assertTrue({"host", "x-amz-content-sha256", "x-amz-date"}.issubset(signed))

                zip_hdrs = call_log[1][2]
                self.assertEqual(zip_hdrs["cache-control"], "public, max-age=86400, immutable")
                self.assertEqual(zip_hdrs["x-amz-meta-sha256"], first["manifest"]["sha256"])
                self.assertTrue(zip_hdrs["content-md5"])

                manifest_hdrs = call_log[2][2]
                self.assertEqual(manifest_hdrs["cache-control"], "no-store, max-age=0")
                self.assertTrue(manifest_hdrs["content-md5"])

                copy_hdrs = call_log[3][2]
                self.assertEqual(copy_hdrs["cache-control"], "no-cache, max-age=60")
                self.assertEqual(copy_hdrs["content-disposition"], 'attachment; filename="filtmall-shopping-v3.0.2.zip"')
                self.assertEqual(copy_hdrs["x-amz-copy-source"], "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip")
                self.assertEqual(copy_hdrs["x-amz-metadata-directive"], "REPLACE")
                self.assertEqual(copy_hdrs["x-amz-meta-sha256"], first["manifest"]["sha256"])

                # Idempotent retry skips re-uploading the immutable ZIP
                call_log.clear()
                second = self.mod.publish(
                    source_dir=REPO_ROOT,
                    version="3.0.2",
                    output_dir=out_dir,
                    skip_verify_public=True,
                )
                self.assertEqual(second["archiveAction"], "reused_idempotent")
                self.assertEqual(
                    [(op, p) for op, p, _ in call_log],
                    [
                        ("HEAD", "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"),
                        ("PUT", "/test-bucket/official-go/downloads/latest.json"),
                        ("COPY", "/test-bucket/official-go/downloads/filtmall-shopping-latest.zip"),
                    ],
                )

                # Mismatched remote hash refuses to overwrite
                storage["/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"]["sha256"] = "0" * 64
                with self.assertRaises(RuntimeError):
                    self.mod.publish(
                        source_dir=REPO_ROOT,
                        version="3.0.2",
                        output_dir=out_dir,
                        skip_verify_public=True,
                    )

    def test_skip_if_current_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            storage = {}
            call_log = []

            def fake_send(origin, method, path, headers, payload=b"", timeout=30):
                if method == "HEAD":
                    call_log.append(("HEAD", path, dict(headers)))
                    obj = storage.get(path)
                    if obj is None:
                        return 404, {}, b""
                    resp_headers = {"etag": f'"{obj["md5"]}"'}
                    if obj.get("sha256"):
                        resp_headers["x-amz-meta-sha256"] = obj["sha256"]
                    return 200, resp_headers, b""
                if method == "GET":
                    call_log.append(("GET", path, dict(headers)))
                    obj = storage.get(path)
                    if obj is None:
                        return 404, {}, b""
                    return 200, {"etag": f'"{obj["md5"]}"'}, obj["body"]
                if method == "PUT":
                    copy_src = headers.get("x-amz-copy-source")
                    op = "COPY" if copy_src else "PUT"
                    call_log.append((op, path, dict(headers)))
                    if copy_src:
                        copied = storage[copy_src]
                        storage[path] = {
                            "body": copied["body"],
                            "md5": copied["md5"],
                            "sha256": headers.get("x-amz-meta-sha256", ""),
                        }
                    else:
                        storage[path] = {
                            "body": payload,
                            "md5": hashlib.md5(payload).hexdigest(),
                            "sha256": headers.get("x-amz-meta-sha256", ""),
                        }
                    return 200, {}, b""
                raise AssertionError(f"unexpected method: {method}")

            env = {
                "SKILL_OSS_BUCKET": "test-bucket",
                "SKILL_OSS_REGION": "cn-beijing",
                "SKILL_OSS_ENDPOINT": "https://s3.oss-cn-beijing.aliyuncs.com",
                "SKILL_OSS_PREFIX": "official-go/downloads",
                "SKILL_OSS_ACCESS_KEY_ID": "test-ak",
                "SKILL_OSS_SECRET_ACCESS_KEY": "test-sk",
                "SKILL_OSS_FORCE_PATH_STYLE": "true",
            }
            manifest_path = "/test-bucket/official-go/downloads/latest.json"
            latest_zip_path = "/test-bucket/official-go/downloads/filtmall-shopping-latest.zip"

            with patch.dict(os.environ, env, clear=False), patch.object(
                self.mod, "send_s3_request", side_effect=fake_send
            ):
                self.mod.publish(
                    source_dir=REPO_ROOT,
                    version="3.0.2",
                    output_dir=out_dir,
                    skip_verify_public=True,
                )

                # 1. All 3 objects match -> skip writes (no-op)
                call_log.clear()
                noop = self.mod.publish(
                    source_dir=REPO_ROOT,
                    version="3.0.2",
                    output_dir=out_dir,
                    skip_verify_public=True,
                    skip_if_current=True,
                )
                self.assertFalse(noop["uploaded"])
                self.assertTrue(noop["skipped"])
                self.assertEqual(noop["reason"], "already_current")
                self.assertEqual(
                    [(op, p) for op, p, _ in call_log],
                    [
                        ("HEAD", "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"),
                        ("GET", manifest_path),
                        ("HEAD", latest_zip_path),
                    ],
                )

                # 2. latest.json points to 3.0.3 (rollback to 3.0.2) -> reuse zip and rewrite latest.json + latest.zip
                saved_manifest = json.loads(storage[manifest_path]["body"].decode("utf-8"))
                drifted_manifest = {**saved_manifest, "version": "3.0.3", "filename": "filtmall-shopping-v3.0.3.zip"}
                storage[manifest_path]["body"] = json.dumps(drifted_manifest).encode("utf-8")
                call_log.clear()
                rollback = self.mod.publish(
                    source_dir=REPO_ROOT,
                    version="3.0.2",
                    output_dir=out_dir,
                    skip_verify_public=True,
                    skip_if_current=True,
                )
                self.assertTrue(rollback["uploaded"])
                self.assertFalse(rollback["skipped"])
                self.assertEqual(rollback["archiveAction"], "reused_idempotent")
                self.assertEqual(
                    [(op, p) for op, p, _ in call_log],
                    [
                        ("HEAD", "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"),
                        ("GET", manifest_path),
                        ("PUT", manifest_path),
                        ("COPY", latest_zip_path),
                    ],
                )

                # 3. latest.zip sha256 mismatch -> repair drift
                storage[latest_zip_path]["sha256"] = "0" * 64
                call_log.clear()
                repaired = self.mod.publish(
                    source_dir=REPO_ROOT,
                    version="3.0.2",
                    output_dir=out_dir,
                    skip_verify_public=True,
                    skip_if_current=True,
                )
                self.assertTrue(repaired["uploaded"])
                self.assertFalse(repaired["skipped"])
                self.assertEqual(
                    [(op, p) for op, p, _ in call_log],
                    [
                        ("HEAD", "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"),
                        ("GET", manifest_path),
                        ("HEAD", latest_zip_path),
                        ("PUT", manifest_path),
                        ("COPY", latest_zip_path),
                    ],
                )

                # 4. latest.json missing (404) -> write normally
                del storage[manifest_path]
                call_log.clear()
                recreated = self.mod.publish(
                    source_dir=REPO_ROOT,
                    version="3.0.2",
                    output_dir=out_dir,
                    skip_verify_public=True,
                    skip_if_current=True,
                )
                self.assertTrue(recreated["uploaded"])
                self.assertFalse(recreated["skipped"])
                self.assertEqual(
                    [(op, p) for op, p, _ in call_log],
                    [
                        ("HEAD", "/test-bucket/official-go/downloads/filtmall-shopping-v3.0.2.zip"),
                        ("GET", manifest_path),
                        ("PUT", manifest_path),
                        ("COPY", latest_zip_path),
                    ],
                )

    def test_fetch_latest_github_release(self):
        class FakeResponse:
            def __init__(self, payload: dict[str, object]):
                self._raw = json.dumps(payload).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        # Normal 200
        with patch.object(
            self.mod.urllib.request,
            "urlopen",
            return_value=FakeResponse({"tag_name": "v3.0.2", "draft": False, "prerelease": False}),
        ):
            self.assertEqual(
                self.mod.fetch_latest_github_release("filtalgo/Filtmall-Shopping-Skill"),
                ("v3.0.2", "3.0.2"),
            )

        # 404 refuses to modify OSS
        http_404 = urllib.error.HTTPError(
            "https://api.github.com/repos/filtalgo/Filtmall-Shopping-Skill/releases/latest",
            404,
            "Not Found",
            {},
            io.BytesIO(b""),
        )
        with patch.object(self.mod.urllib.request, "urlopen", side_effect=http_404):
            with self.assertRaises(RuntimeError):
                self.mod.fetch_latest_github_release("filtalgo/Filtmall-Shopping-Skill")

        # Eventual consistency retry on exclude_tag -> succeeds on second attempt
        responses = [
            FakeResponse({"tag_name": "v3.0.3", "draft": False, "prerelease": False}),
            FakeResponse({"tag_name": "v3.0.2", "draft": False, "prerelease": False}),
        ]
        with patch.object(self.mod.urllib.request, "urlopen", side_effect=responses), patch.object(
            self.mod.time, "sleep"
        ) as mock_sleep:
            self.assertEqual(
                self.mod.fetch_latest_github_release(
                    "filtalgo/Filtmall-Shopping-Skill",
                    exclude_tag="v3.0.3",
                    max_attempts=3,
                    retry_delay=0.1,
                ),
                ("v3.0.2", "3.0.2"),
            )
            mock_sleep.assert_called_once_with(0.1)

        # Stuck on excluded tag -> raises RuntimeError
        always_303 = [
            FakeResponse({"tag_name": "v3.0.3", "draft": False, "prerelease": False}),
            FakeResponse({"tag_name": "v3.0.3", "draft": False, "prerelease": False}),
        ]
        with patch.object(self.mod.urllib.request, "urlopen", side_effect=always_303), patch.object(
            self.mod.time, "sleep"
        ):
            with self.assertRaises(RuntimeError):
                self.mod.fetch_latest_github_release(
                    "filtalgo/Filtmall-Shopping-Skill",
                    exclude_tag="v3.0.3",
                    max_attempts=2,
                    retry_delay=0.1,
                )

        # Invalid repo name or invalid tag -> ValueError
        with self.assertRaises(ValueError):
            self.mod.fetch_latest_github_release("bad/repo/x")
        with patch.object(
            self.mod.urllib.request,
            "urlopen",
            return_value=FakeResponse({"tag_name": "beta-1", "draft": False, "prerelease": False}),
        ):
            with self.assertRaises(ValueError):
                self.mod.fetch_latest_github_release("filtalgo/Filtmall-Shopping-Skill")


if __name__ == "__main__":
    unittest.main()
