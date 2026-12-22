#!/usr/bin/env python3
"""Package and publish filtmall-shopping release artifacts to S3-compatible Aliyun OSS."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

VERSION_RE = re.compile(r"^v?(\d+\.\d+\.\d+)$")
BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
REGION_RE = re.compile(r"^[A-Za-z0-9-]+$")
HEX64_RE = re.compile(r"^[a-f0-9]{64}$")
SAFE_HEADER_VALUE_RE = re.compile(r"^[^\r\n]+$")

ARCHIVE_ROOT = "filtmall-shopping"
INCLUDED_ROOT_FILES = ("LICENSE.txt", "README.md", "README_en.md", "SKILL.md", "defaults.json")
INCLUDED_DIRS = ("agents", "assets", "data", "references", "scripts", "third_party")
REQUIRED_ARCHIVE_ENTRIES = (
    f"{ARCHIVE_ROOT}/SKILL.md",
    f"{ARCHIVE_ROOT}/LICENSE.txt",
)
REQUIRED_ARCHIVE_DIRS = ("scripts", "data", "third_party")
EXCLUDED_DIR_NAMES = {"__pycache__", ".git", ".github"}
EXCLUDED_FILE_NAMES = {".DS_Store"}
EXCLUDED_SUFFIXES = (".pyc", ".pyo")
FIXED_ZIP_DT = (2026, 1, 1, 0, 0, 0)
DEFAULT_PUBLIC_BASE_URL = "https://www.filtalgo.com"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DEFAULT_GITHUB_API_BASE = "https://api.github.com"


def normalize_version(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("version must be a string")
    match = VERSION_RE.fullmatch(raw.strip())
    if not match:
        raise ValueError(f"invalid version {raw!r}; expected X.Y.Z or vX.Y.Z")
    return match.group(1)


def normalize_prefix(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("SKILL_OSS_PREFIX must be a string")
    cleaned = raw.strip().strip("/")
    if not cleaned or ".." in cleaned.split("/") or re.search(r"[\s\\]", cleaned):
        raise ValueError(f"invalid OSS prefix: {raw!r}")
    return cleaned


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def md5_hex_and_b64(data: bytes) -> tuple[str, str]:
    digest = hashlib.md5(data).digest()
    return digest.hex(), base64.b64encode(digest).decode("ascii")


def collect_skill_files(source_dir: Path) -> list[tuple[str, Path]]:
    source_root = source_dir.resolve()
    collected: list[tuple[str, Path]] = []

    for filename in INCLUDED_ROOT_FILES:
        file_path = source_root / filename
        if file_path.is_symlink():
            raise ValueError(f"refusing symlink in skill package: {file_path}")
        if file_path.is_file():
            collected.append((f"{ARCHIVE_ROOT}/{filename}", file_path))

    for dirname in INCLUDED_DIRS:
        dir_path = source_root / dirname
        if not dir_path.exists():
            continue
        if dir_path.is_symlink() or not dir_path.is_dir():
            raise ValueError(f"invalid skill directory: {dir_path}")
        for current_root, dirnames, filenames in os.walk(dir_path, followlinks=False):
            current_path = Path(current_root)
            dirnames[:] = sorted(
                d for d in dirnames if d not in EXCLUDED_DIR_NAMES and not (current_path / d).is_symlink()
            )
            for fname in sorted(filenames):
                if fname in EXCLUDED_FILE_NAMES or fname.endswith(EXCLUDED_SUFFIXES):
                    continue
                item_path = current_path / fname
                if item_path.is_symlink():
                    raise ValueError(f"refusing symlink in skill package: {item_path}")
                if item_path.is_file():
                    rel = item_path.relative_to(source_root).as_posix()
                    collected.append((f"{ARCHIVE_ROOT}/{rel}", item_path))

    collected.sort(key=lambda pair: pair[0])
    entry_names = {arcname for arcname, _ in collected}
    for required in REQUIRED_ARCHIVE_ENTRIES:
        if required not in entry_names:
            raise ValueError(f"missing required archive entry: {required}")
    for req_dir in REQUIRED_ARCHIVE_DIRS:
        prefix = f"{ARCHIVE_ROOT}/{req_dir}/"
        if not any(name.startswith(prefix) for name in entry_names):
            raise ValueError(f"missing required archive directory contents: {req_dir}/")

    return collected


def build_skill_zip(source_dir: Path) -> bytes:
    files = collect_skill_files(source_dir)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname, file_path in files:
            data = file_path.read_bytes()
            info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return buf.getvalue()


def build_latest_manifest(version: str, zip_bytes: bytes, published_at: str | None = None) -> dict[str, object]:
    filename = f"filtmall-shopping-v{version}.zip"
    timestamp = published_at or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {
        "schemaVersion": 1,
        "version": version,
        "filename": filename,
        "url": f"/downloads/{filename}",
        "sha256": sha256_hex(zip_bytes),
        "sizeBytes": len(zip_bytes),
        "publishedAt": timestamp,
    }


def parse_http_origin(raw: str, label: str) -> tuple[str, str, int | None]:
    url = urlsplit(raw.strip())
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or re.search(r"[\s\\]", raw)
    ):
        raise ValueError(f"{label} must be an HTTP(S) origin")
    return url.scheme, url.hostname, url.port


def fetch_latest_github_release(
    repo: str,
    *,
    token: str | None = None,
    exclude_tag: str | None = None,
    api_base: str = DEFAULT_GITHUB_API_BASE,
    max_attempts: int = 3,
    retry_delay: float = 2.0,
) -> tuple[str, str]:
    if not isinstance(repo, str) or not REPO_RE.fullmatch(repo.strip()):
        raise ValueError(f"invalid GitHub repository: {repo!r}")
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    clean_repo = repo.strip()
    parse_http_origin(api_base, "GITHUB_API_URL")
    url = f"{api_base.rstrip('/')}/repos/{clean_repo}/releases/latest"

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Filtmall-Skill-Publish/1.0",
    }
    if token and token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"

    clean_exclude = exclude_tag.strip() if isinstance(exclude_tag, str) and exclude_tag.strip() else None

    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise RuntimeError(
                    "no published non-prerelease GitHub release found (HTTP 404); refusing to modify OSS"
                ) from exc
            raise RuntimeError(f"GET {url} failed with HTTP {exc.code}") from exc
        except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            raise RuntimeError(f"failed to fetch {url}: {exc}") from exc

        if not isinstance(data, dict):
            raise RuntimeError(f"unexpected GitHub release payload type from {url}")
        if data.get("draft") or data.get("prerelease"):
            raise RuntimeError("GitHub releases/latest returned a draft or prerelease; refusing to modify OSS")

        tag_name = str(data.get("tag_name") or "").strip()
        if clean_exclude and tag_name == clean_exclude:
            if attempt < max_attempts:
                time.sleep(retry_delay)
                continue
            raise RuntimeError(
                f"GitHub releases/latest still points to removed/excluded tag {tag_name!r} after {max_attempts} attempts"
            )

        version = normalize_version(tag_name)
        return tag_name, version

    raise RuntimeError("failed to resolve latest GitHub release")


def read_remote_manifest(cfg: dict[str, object], manifest_key: str) -> dict[str, object] | None:
    origin, req_path, headers = build_s3_request_plan(
        method="GET",
        bucket=str(cfg["bucket"]),
        object_key=manifest_key,
        endpoint=str(cfg["endpoint"]),
        region=str(cfg["region"]),
        access_key_id=str(cfg["access_key_id"]),
        secret_access_key=str(cfg["secret_access_key"]),
        force_path_style=bool(cfg["force_path_style"]),
        bucket_domain=bool(cfg["bucket_domain"]),
    )
    status, _, body = send_s3_request(origin, "GET", req_path, headers)
    if status == 404:
        return None
    if not 200 <= status < 300:
        raise RuntimeError(f"GET {manifest_key} failed with HTTP {status}")
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"GET {manifest_key} returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"GET {manifest_key} returned non-object JSON")
    return parsed


def build_s3_request_plan(
    *,
    method: str,
    bucket: str,
    object_key: str,
    endpoint: str,
    region: str,
    access_key_id: str,
    secret_access_key: str,
    payload: bytes = b"",
    extra_headers: dict[str, str] | None = None,
    force_path_style: bool = False,
    bucket_domain: bool = False,
    now: datetime | None = None,
) -> tuple[tuple[str, str, int | None], str, dict[str, str]]:
    if not BUCKET_RE.fullmatch(bucket) or ".." in bucket or re.fullmatch(r"(?:\d+\.){3}\d+", bucket):
        raise ValueError(f"invalid bucket name: {bucket!r}")
    if not REGION_RE.fullmatch(region):
        raise ValueError(f"invalid region: {region!r}")
    if not access_key_id or not secret_access_key:
        raise ValueError("missing SKILL_OSS_ACCESS_KEY_ID or SKILL_OSS_SECRET_ACCESS_KEY")

    scheme, host, port = parse_http_origin(endpoint, "SKILL_OSS_ENDPOINT")
    clean_key = object_key.lstrip("/")
    if bucket_domain:
        if force_path_style:
            raise ValueError("bucket_domain cannot be combined with force_path_style")
        path = f"/{clean_key}"
    elif force_path_style:
        path = f"/{bucket}/{clean_key}"
    else:
        host = f"{bucket}.{host}"
        path = f"/{clean_key}"

    authority = f"[{host}]" if ":" in host else host
    if port is not None:
        authority = f"{authority}:{port}"
    encoded_path = quote(path, safe="/")

    timestamp_dt = now or datetime.now(timezone.utc)
    amz_date = timestamp_dt.strftime("%Y%m%dT%H%M%SZ")
    day = amz_date[:8]
    payload_hash = sha256_hex(payload)

    headers_to_sign: dict[str, str] = {
        "host": authority,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    passthrough_headers: dict[str, str] = {}
    for k, v in (extra_headers or {}).items():
        if not SAFE_HEADER_VALUE_RE.fullmatch(v):
            raise ValueError(f"unsafe header value for {k}")
        lower = k.lower()
        if lower.startswith("x-amz-") or lower in ("content-md5", "content-type", "cache-control", "content-disposition"):
            headers_to_sign[lower] = v.strip()
        else:
            passthrough_headers[k] = v.strip()

    sorted_names = sorted(headers_to_sign)
    signed_headers = ";".join(sorted_names)
    canonical_headers = "".join(f"{name}:{headers_to_sign[name]}\n" for name in sorted_names)
    canonical_request = f"{method.upper()}\n{encoded_path}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"

    scope = f"{day}/{region}/s3/aws4_request"
    algorithm = "AWS4-HMAC-SHA256"
    string_to_sign = "\n".join((algorithm, amz_date, scope, sha256_hex(canonical_request.encode("utf-8"))))

    signing_key = ("AWS4" + secret_access_key).encode("utf-8")
    for part in (day, region, "s3", "aws4_request"):
        signing_key = hmac.digest(signing_key, part.encode("utf-8"), "sha256")
    signature = hmac.digest(signing_key, string_to_sign.encode("utf-8"), "sha256").hex()

    final_headers = {**headers_to_sign, **passthrough_headers}
    final_headers["authorization"] = (
        f"{algorithm} Credential={access_key_id}/{scope},SignedHeaders={signed_headers},Signature={signature}"
    )
    return (scheme, host, port), encoded_path, final_headers


def send_s3_request(
    origin: tuple[str, str, int | None],
    method: str,
    path: str,
    headers: dict[str, str],
    payload: bytes = b"",
    timeout: int = 30,
) -> tuple[int, dict[str, str], bytes]:
    scheme, host, port = origin
    conn_cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(host, port=port, timeout=timeout)
    try:
        conn.request(method, path, body=payload if method in ("PUT", "POST") else None, headers=headers)
        resp = conn.getresponse()
        body = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, body
    finally:
        conn.close()


def existing_object_matches(resp_headers: dict[str, str], expected_sha256: str, expected_md5_hex: str) -> bool:
    meta_sha = (resp_headers.get("x-amz-meta-sha256") or resp_headers.get("x-oss-meta-sha256") or "").strip().lower()
    if meta_sha:
        return meta_sha == expected_sha256
    etag = (resp_headers.get("etag") or "").strip().strip('"').lower()
    if etag and "-" not in etag:
        return etag == expected_md5_hex
    return False


def verify_public_endpoint(public_base_url: str, expected_version: str, expected_sha256: str) -> None:
    base = public_base_url.rstrip("/")
    manifest_url = f"{base}/downloads/latest.json"
    req = urllib.request.Request(manifest_url, headers={"Cache-Control": "no-cache", "User-Agent": "Filtmall-Skill-Publish/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status != 200:
                raise RuntimeError(f"GET {manifest_url} returned HTTP {resp.status}")
            manifest = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"failed to fetch {manifest_url}: {exc}") from exc

    if manifest.get("version") != expected_version or manifest.get("sha256") != expected_sha256:
        raise RuntimeError(
            f"public manifest mismatch: got version={manifest.get('version')} sha256={manifest.get('sha256')}, "
            f"expected version={expected_version} sha256={expected_sha256}"
        )

    rel_url = manifest.get("url")
    expected_url = f"/downloads/filtmall-shopping-v{expected_version}.zip"
    if rel_url != expected_url:
        raise RuntimeError(f"public manifest url mismatch: got {rel_url!r}, expected {expected_url!r}")

    zip_url = f"{base}{rel_url}"
    zip_req = urllib.request.Request(zip_url, headers={"User-Agent": "Filtmall-Skill-Publish/1.0"})
    try:
        with urllib.request.urlopen(zip_req, timeout=30) as resp:
            if resp.status != 200:
                raise RuntimeError(f"GET {zip_url} returned HTTP {resp.status}")
            actual_sha = sha256_hex(resp.read())
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"failed to download {zip_url}: {exc}") from exc

    if actual_sha != expected_sha256:
        raise RuntimeError(f"public archive SHA-256 mismatch: got {actual_sha}, expected {expected_sha256}")


def load_oss_config_from_env() -> dict[str, object]:
    bucket = os.environ.get("SKILL_OSS_BUCKET", "").strip()
    region = os.environ.get("SKILL_OSS_REGION", "").strip()
    endpoint = os.environ.get("SKILL_OSS_ENDPOINT", "").strip()
    prefix = normalize_prefix(os.environ.get("SKILL_OSS_PREFIX", ""))
    access_key_id = os.environ.get("SKILL_OSS_ACCESS_KEY_ID", "").strip()
    secret_access_key = os.environ.get("SKILL_OSS_SECRET_ACCESS_KEY", "").strip()
    force_path_style = os.environ.get("SKILL_OSS_FORCE_PATH_STYLE", "false").strip().lower() == "true"
    bucket_domain = os.environ.get("SKILL_OSS_BUCKET_DOMAIN", "false").strip().lower() == "true"

    if not bucket or not region or not endpoint:
        raise ValueError("SKILL_OSS_BUCKET, SKILL_OSS_REGION, and SKILL_OSS_ENDPOINT are required")
    return {
        "bucket": bucket,
        "region": region,
        "endpoint": endpoint,
        "prefix": prefix,
        "access_key_id": access_key_id,
        "secret_access_key": secret_access_key,
        "force_path_style": force_path_style,
        "bucket_domain": bucket_domain,
    }


def publish(
    *,
    source_dir: Path,
    version: str,
    output_dir: Path,
    dry_run: bool = False,
    skip_verify_public: bool = False,
    skip_if_current: bool = False,
    public_base_url: str = DEFAULT_PUBLIC_BASE_URL,
) -> dict[str, object]:
    norm_version = normalize_version(version)
    zip_bytes = build_skill_zip(source_dir)
    manifest = build_latest_manifest(norm_version, zip_bytes)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    output_dir.mkdir(parents=True, exist_ok=True)
    zip_filename = str(manifest["filename"])
    local_zip = output_dir / zip_filename
    local_manifest = output_dir / "latest.json"
    local_zip.write_bytes(zip_bytes)
    local_manifest.write_bytes(manifest_bytes)

    result: dict[str, object] = {
        "dryRun": dry_run,
        "archivePath": str(local_zip),
        "manifestPath": str(local_manifest),
        "manifest": manifest,
        "uploaded": False,
    }
    if dry_run:
        return result

    cfg = load_oss_config_from_env()
    bucket = str(cfg["bucket"])
    region = str(cfg["region"])
    endpoint = str(cfg["endpoint"])
    prefix = str(cfg["prefix"])
    access_key_id = str(cfg["access_key_id"])
    secret_access_key = str(cfg["secret_access_key"])
    force_path_style = bool(cfg["force_path_style"])
    bucket_domain = bool(cfg["bucket_domain"])

    zip_key = f"{prefix}/{zip_filename}"
    manifest_key = f"{prefix}/latest.json"
    latest_zip_key = f"{prefix}/filtmall-shopping-latest.zip"
    zip_sha = str(manifest["sha256"])
    zip_md5_hex, zip_md5_b64 = md5_hex_and_b64(zip_bytes)
    _, manifest_md5_b64 = md5_hex_and_b64(manifest_bytes)

    # Step 1: Immutable versioned archive check + upload
    origin, req_path, headers = build_s3_request_plan(
        method="HEAD",
        bucket=bucket,
        object_key=zip_key,
        endpoint=endpoint,
        region=region,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        force_path_style=force_path_style,
        bucket_domain=bucket_domain,
    )
    head_status, head_headers, _ = send_s3_request(origin, "HEAD", req_path, headers)
    if head_status == 404:
        origin, req_path, headers = build_s3_request_plan(
            method="PUT",
            bucket=bucket,
            object_key=zip_key,
            endpoint=endpoint,
            region=region,
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            payload=zip_bytes,
            extra_headers={
                "content-type": "application/zip",
                "cache-control": "public, max-age=86400, immutable",
                "content-md5": zip_md5_b64,
                "x-amz-meta-sha256": zip_sha,
            },
            force_path_style=force_path_style,
            bucket_domain=bucket_domain,
        )
        put_status, _, _ = send_s3_request(origin, "PUT", req_path, headers, payload=zip_bytes, timeout=60)
        if not 200 <= put_status < 300:
            raise RuntimeError(f"PUT {zip_key} failed with HTTP {put_status}")
        result["archiveAction"] = "uploaded"
    elif 200 <= head_status < 300:
        if not existing_object_matches(head_headers, zip_sha, zip_md5_hex):
            raise RuntimeError(f"{zip_key} already exists with a different checksum; refusing to overwrite")
        result["archiveAction"] = "reused_idempotent"
        if skip_if_current:
            remote_manifest = read_remote_manifest(cfg, manifest_key)
            manifest_matches = (
                remote_manifest is not None
                and remote_manifest.get("version") == norm_version
                and remote_manifest.get("sha256") == zip_sha
                and remote_manifest.get("filename") == zip_filename
                and remote_manifest.get("url") == manifest["url"]
                and remote_manifest.get("sizeBytes") == manifest["sizeBytes"]
            )
            if manifest_matches:
                origin, req_path, headers = build_s3_request_plan(
                    method="HEAD",
                    bucket=bucket,
                    object_key=latest_zip_key,
                    endpoint=endpoint,
                    region=region,
                    access_key_id=access_key_id,
                    secret_access_key=secret_access_key,
                    force_path_style=force_path_style,
                    bucket_domain=bucket_domain,
                )
                latest_status, latest_headers, _ = send_s3_request(origin, "HEAD", req_path, headers)
                if 200 <= latest_status < 300 and existing_object_matches(latest_headers, zip_sha, zip_md5_hex):
                    result["skipped"] = True
                    result["reason"] = "already_current"
                    result["uploaded"] = False
                    return result
                if latest_status != 404 and not (200 <= latest_status < 300):
                    raise RuntimeError(f"HEAD {latest_zip_key} failed with HTTP {latest_status}")
    else:
        raise RuntimeError(f"HEAD {zip_key} failed with HTTP {head_status}")

    # Step 2: Update latest.json after versioned archive is safely present
    origin, req_path, headers = build_s3_request_plan(
        method="PUT",
        bucket=bucket,
        object_key=manifest_key,
        endpoint=endpoint,
        region=region,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        payload=manifest_bytes,
        extra_headers={
            "content-type": "application/json; charset=utf-8",
            "cache-control": "no-store, max-age=0",
            "content-md5": manifest_md5_b64,
        },
        force_path_style=force_path_style,
        bucket_domain=bucket_domain,
    )
    manifest_status, _, _ = send_s3_request(origin, "PUT", req_path, headers, payload=manifest_bytes)
    if not 200 <= manifest_status < 300:
        raise RuntimeError(f"PUT {manifest_key} failed with HTTP {manifest_status}")

    # Step 3: Server-side CopyObject to filtmall-shopping-latest.zip
    copy_source = quote(f"/{bucket}/{zip_key}", safe="/")
    origin, req_path, headers = build_s3_request_plan(
        method="PUT",
        bucket=bucket,
        object_key=latest_zip_key,
        endpoint=endpoint,
        region=region,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        payload=b"",
        extra_headers={
            "x-amz-copy-source": copy_source,
            "x-amz-metadata-directive": "REPLACE",
            "content-type": "application/zip",
            "cache-control": "no-cache, max-age=60",
            "content-disposition": f'attachment; filename="{zip_filename}"',
            "x-amz-meta-sha256": zip_sha,
        },
        force_path_style=force_path_style,
        bucket_domain=bucket_domain,
    )
    copy_status, _, _ = send_s3_request(origin, "PUT", req_path, headers)
    if not 200 <= copy_status < 300:
        raise RuntimeError(f"CopyObject {latest_zip_key} failed with HTTP {copy_status}")

    result["uploaded"] = True
    if skip_if_current:
        result["skipped"] = False
    if not skip_verify_public:
        verify_public_endpoint(public_base_url, norm_version, zip_sha)
        result["publicVerified"] = True
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=False, default=None, help="Release version (X.Y.Z or vX.Y.Z)")
    parser.add_argument("--source-dir", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    parser.add_argument("--dry-run", action="store_true", help="Package locally without uploading to OSS")
    parser.add_argument("--skip-verify-public", action="store_true", help="Skip post-upload public website verification")
    parser.add_argument(
        "--skip-if-current",
        action="store_true",
        help="Skip updating latest.json and latest.zip when remote OSS already matches target version and checksum",
    )
    parser.add_argument("--public-base-url", default=DEFAULT_PUBLIC_BASE_URL)
    parser.add_argument(
        "--resolve-github-latest",
        default=None,
        help="Resolve latest formal GitHub release (owner/repo) as JSON and exit",
    )
    parser.add_argument(
        "--exclude-tag",
        default=None,
        help="Exclude tag when resolving latest GitHub release",
    )
    args = parser.parse_args(argv)

    try:
        if args.resolve_github_latest:
            token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip() or None
            tag, version = fetch_latest_github_release(
                args.resolve_github_latest,
                token=token,
                exclude_tag=args.exclude_tag,
            )
            print(json.dumps({"tag": tag, "version": version}, ensure_ascii=False))
            return 0

        if not args.version:
            parser.error("--version is required unless --resolve-github-latest is specified")

        output = publish(
            source_dir=args.source_dir,
            version=args.version,
            output_dir=args.output_dir,
            dry_run=args.dry_run,
            skip_verify_public=args.skip_verify_public,
            skip_if_current=args.skip_if_current,
            public_base_url=args.public_base_url,
        )
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
