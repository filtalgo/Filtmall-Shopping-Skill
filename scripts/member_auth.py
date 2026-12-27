#!/usr/bin/env python3
"""RFC 8628 Member OAuth Device Flow directly against `{auth_origin}/oauth2/*`.

Key invariants:
- Direct `/oauth2/device_authorization`, `/oauth2/device/status`, `/oauth2/token`,
  `/oauth2/revoke` (NEVER `/agent-auth/device/*` which drops `refresh_token`).
- Strict `(auth_origin, gateway_origin, client_id)` triple isolation on read.
- Cross-platform file locking (`msvcrt` / `fcntl`), atomic `os.replace`, symlink
  rejection, and `0o600` POSIX permissions.
- Single-flight token refresh with 60s expiry skew; ANY HTTP 4xx on
  `grant_type="refresh_token"` (including AS `code: 402`) immediately clears
  `member-auth.json` and raises `AuthError('AUTH_REQUIRED', ...)`.
- Public response DTOs NEVER expose `access_token`, `refresh_token`, or `device_code`.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from typing import Any, Callable
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

import env_origin
import mcp_gateway

DEFAULT_SCOPES: tuple[str, ...] = (
    'openid',
    'profile',
    'cart:read',
    'cart:write',
    'order:read',
    'order:create',
    'order:write',
    'address:read',
    'address:write',
    'payment:write',
    'shopping.memory:read',
)

DEVICE_PATH = '/oauth2/device_authorization'
STATUS_PATH = '/oauth2/device/status'
TOKEN_PATH = '/oauth2/token'
REVOKE_PATH = '/oauth2/revoke'

ACCESS_SKEW_SECONDS = 60.0
DEFAULT_TIMEOUT = 15.0
MAX_RESPONSE_BYTES = 1024 * 1024
SOURCE_PLATFORM = 'filtmall-skill'


class AuthError(Exception):
    """Structured member authentication error."""

    def __init__(
        self,
        code: str,
        message: str,
        detail: str = '',
        status: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = str(code or 'AUTH_UNAVAILABLE')
        self.message = str(message or '会员认证失败')
        self.detail = str(detail or '')
        self.status = status
        self.retryable = bool(retryable)


def _normalize_origin(origin: str, label: str) -> str:
    raw = str(origin or '').strip()
    try:
        parts = urllib_parse.urlsplit(raw)
        parts.port
    except ValueError:
        raise AuthError('AUTH_CLIENT_REJECTED', '%s 格式无效' % label) from None
    if (
        parts.scheme != 'https'
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in ('', '/')
        or any(ch.isspace() or ord(ch) < 32 for ch in raw)
    ):
        raise AuthError('AUTH_CLIENT_REJECTED', '%s 必须是合法的 HTTPS 根域名' % label)
    return raw.rstrip('/')


def verification_urls(
    user_code: str,
    buyer_mobile_origin: str,
    buyer_pc_origin: str,
) -> tuple[str, str]:
    """Return `(h5_verification_url, pc_verification_url)` for a device `user_code`."""
    code = urllib_parse.quote(str(user_code or '').strip(), safe='')
    if not code:
        return '', ''
    mobile = buyer_mobile_origin.rstrip('/')
    pc = buyer_pc_origin.rstrip('/')
    return (
        '%s/pages/oauth/device?user_code=%s' % (mobile, code),
        '%s/oauth/device?user_code=%s' % (pc, code),
    )


def member_tail(member_id: Any) -> str:
    """Return only the last 4 characters of member_id for display."""
    text = str(member_id or '').strip()
    return text[-4:] if text else ''


def _map_as_error(code: str, message: str, *, is_refresh: bool = False, status: int | None = None) -> AuthError:
    normalized = str(code or '').strip().lower()
    if normalized in ('authorization_pending', 'slow_down'):
        return AuthError('AUTH_PENDING', message or '登录还在等待确认', detail=normalized, status=status)
    if normalized == 'access_denied':
        return AuthError('AUTH_DENIED', '已拒绝授权，请重新发起登录', detail=normalized, status=status)
    if normalized == 'expired_token':
        return AuthError('AUTH_EXPIRED', '登录码已过期，请重新获取', detail=normalized, status=status)
    if normalized == 'invalid_grant':
        if is_refresh:
            return AuthError('AUTH_REQUIRED', '会员登录已失效，请重新登录', detail=normalized, status=status)
        return AuthError('AUTH_EXPIRED', '登录码已失效，请重新获取', detail=normalized, status=status)
    if normalized in ('invalid_client', 'invalid_scope', 'unsupported_grant_type'):
        return AuthError('AUTH_CLIENT_REJECTED', '授权客户端配置不被接受', detail=normalized, status=status)
    return AuthError('AUTH_UNAVAILABLE', message or '筛电授权服务暂时不可用', detail=normalized, status=status, retryable=(status is None or status >= 500))


class LockedJsonFile:
    """Cross-platform locked, symlink-safe, atomic JSON file storage."""

    def __init__(self, directory: str | Path, filename: str, lockname: str) -> None:
        self.directory = Path(directory)
        self.path = self.directory / filename
        self.lockpath = self.directory / lockname

    def _ensure_dir(self) -> None:
        if self.directory.is_symlink():
            raise AuthError('UNSAFE_STATE', '状态目录不能是符号链接')
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.is_symlink():
            raise AuthError('UNSAFE_STATE', '状态目录不能是符号链接')
        if os.name != 'nt':
            try:
                self.directory.chmod(0o700)
            except OSError:
                pass

    def _check_symlinks(self) -> None:
        if self.directory.is_symlink() or self.lockpath.is_symlink() or self.path.is_symlink():
            raise AuthError('UNSAFE_STATE', '状态文件不能是符号链接')

    @contextmanager
    def locked(self):
        self._ensure_dir()
        self._check_symlinks()
        with open(self.lockpath, 'a+b') as lock_file:
            if os.name == 'nt':
                import msvcrt
                lock_file.seek(0)
                lock_file.write(b'0')
                lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                try:
                    os.chmod(self.lockpath, 0o600)
                except OSError:
                    pass
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                self._check_symlinks()
                yield
            finally:
                if os.name == 'nt':
                    import msvcrt
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def read_unlocked(self) -> dict[str, Any] | None:
        self._check_symlinks()
        if not self.path.exists():
            return None
        if os.name != 'nt':
            try:
                self.path.chmod(0o600)
            except OSError:
                pass
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def write_unlocked(self, data: dict[str, Any]) -> None:
        self._ensure_dir()
        self._check_symlinks()
        fd, tmp_name = tempfile.mkstemp(dir=self.directory, prefix='.' + self.path.name + '-')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(data, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name != 'nt':
                os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, self.path)
            if os.name != 'nt':
                try:
                    self.path.chmod(0o600)
                except OSError:
                    pass
        finally:
            Path(tmp_name).unlink(missing_ok=True)

    def clear_unlocked(self) -> None:
        self._check_symlinks()
        self.path.unlink(missing_ok=True)

    def read(self) -> dict[str, Any] | None:
        with self.locked():
            return self.read_unlocked()

    def write(self, data: dict[str, Any]) -> None:
        with self.locked():
            self.write_unlocked(data)

    def clear(self) -> None:
        with self.locked():
            self.clear_unlocked()


class MemberAuth:
    """RFC 8628 Device Flow & Member Token manager isolated by `(auth_origin, gateway_origin, client_id)`."""

    def __init__(
        self,
        *,
        state_dir: str | Path,
        auth_origin: str = env_origin.PROD_AUTH_ORIGIN,
        gateway_origin: str = env_origin.PROD_GATEWAY_ORIGIN,
        client_id: str,
        buyer_mobile_origin: str | None = None,
        buyer_pc_origin: str | None = None,
        scopes: tuple[str, ...] | list[str] = DEFAULT_SCOPES,
        resource: str | None = None,
        opener: urllib_request.OpenerDirector | None = None,
        transport: Callable[[str, bytes, dict[str, str], float], tuple[int, bytes]] | None = None,
        now: Callable[[], float] | None = None,
        access_skew: float = ACCESS_SKEW_SECONDS,
        timeout: float = DEFAULT_TIMEOUT,
        source_platform: str = SOURCE_PLATFORM,
    ) -> None:
        if not isinstance(client_id, str) or not client_id.strip():
            raise AuthError('AUTH_CLIENT_REJECTED', '缺少客户端标识 client_id')
        self.auth_origin = _normalize_origin(auth_origin, 'auth_origin')
        self.gateway_origin = _normalize_origin(gateway_origin, 'gateway_origin')
        self.client_id = client_id.strip()
        self.buyer_mobile_origin = _normalize_origin(
            buyer_mobile_origin or env_origin.resolve_buyer_mobile_origin(self.auth_origin, self.gateway_origin),
            'buyer_mobile_origin',
        )
        self.buyer_pc_origin = _normalize_origin(
            buyer_pc_origin or env_origin.resolve_buyer_pc_origin(self.auth_origin, self.gateway_origin),
            'buyer_pc_origin',
        )
        self.scopes = tuple(str(s).strip() for s in scopes if str(s).strip())
        self.resource = resource or (self.gateway_origin + '/gateway/mcp')
        self.source_platform = str(source_platform or SOURCE_PLATFORM)
        self.access_skew = float(access_skew)
        self.timeout = float(timeout)
        self._now = now or time.time
        self._opener = opener or urllib_request.build_opener(
            urllib_request.ProxyHandler(),
            mcp_gateway.NoRedirect(),
        )
        self._transport = transport
        self._refresh_lock = threading.Lock()
        self.member_store = LockedJsonFile(state_dir, 'member-auth.json', 'member-auth.lock')
        self.device_store = LockedJsonFile(state_dir, 'device-auth.json', 'device-auth.lock')

        self._device_url = self.auth_origin + DEVICE_PATH
        self._status_url = self.auth_origin + STATUS_PATH
        self._token_url = self.auth_origin + TOKEN_PATH
        self._revoke_url = self.auth_origin + REVOKE_PATH

    @property
    def isolation_triple(self) -> tuple[str, str, str]:
        return (self.auth_origin, self.gateway_origin, self.client_id)

    def _matches_triple(self, record: dict[str, Any] | None) -> bool:
        if not isinstance(record, dict):
            return False
        return (
            record.get('auth_origin') == self.auth_origin
            and record.get('gateway_origin') == self.gateway_origin
            and record.get('client_id') == self.client_id
        )

    def _read_scoped_member(self) -> dict[str, Any] | None:
        rec = self.member_store.read()
        if not self._matches_triple(rec):
            return None
        if not isinstance(rec.get('access_token'), str) or not rec['access_token']:
            return None
        if not isinstance(rec.get('refresh_token'), str) or not rec['refresh_token']:
            return None
        return rec

    def _read_scoped_device(self) -> dict[str, Any] | None:
        rec = self.device_store.read()
        if not self._matches_triple(rec):
            return None
        if not isinstance(rec.get('device_code'), str) or not rec['device_code']:
            return None
        if not isinstance(rec.get('user_code'), str) or not rec['user_code']:
            return None
        return rec

    def _send(self, url: str, body: bytes, headers: dict[str, str]) -> tuple[int, bytes]:
        if self._transport is not None:
            return self._transport(url, body, headers, self.timeout)
        req = urllib_request.Request(url, data=body, headers=headers, method='POST')
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                status = getattr(resp, 'status', 200)
                return status, resp.read(MAX_RESPONSE_BYTES)
        except urllib_error.HTTPError as exc:
            try:
                raw = exc.read(MAX_RESPONSE_BYTES)
            except (OSError, AttributeError):
                raw = b''
            return exc.code, raw
        except (socket.timeout, TimeoutError, urllib_error.URLError, OSError):
            raise AuthError('AUTH_UNAVAILABLE', '无法连接筛电授权服务', retryable=True) from None

    def _post_json(self, url: str, payload: dict[str, Any], *, is_refresh: bool = False) -> dict[str, Any]:
        headers = {
            'Accept': 'application/json',
            'Content-Type': 'application/json',
        }
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        status, raw = self._send(url, body, headers)
        data: Any = None
        if raw:
            try:
                data = json.loads(raw.decode('utf-8'))
            except (UnicodeDecodeError, ValueError):
                if is_refresh and 400 <= status < 500:
                    raise AuthError('AUTH_REQUIRED', '会员登录已失效，请重新登录', detail='http_%d' % status, status=status) from None
                raise AuthError('AUTH_BAD_RESPONSE', '授权服务返回了无法解析的内容', status=status) from None

        if status < 200 or status >= 300:
            err_code = ''
            err_msg = ''
            if isinstance(data, dict):
                if isinstance(data.get('error'), str) and data['error'].strip():
                    err_code = data['error'].strip()
                elif data.get('code') is not None:
                    err_code = 'code_%s' % data['code']
                err_msg = str(data.get('error_description') or data.get('message') or '').strip()
            if not err_code:
                err_code = 'http_%d' % status
            # AS returns HTTP 4xx (including {"code": 402}) for rotated/invalid refresh_token.
            if is_refresh and 400 <= status < 500:
                raise AuthError('AUTH_REQUIRED', '会员登录已失效，请重新登录', detail=err_code, status=status)
            raise _map_as_error(err_code, err_msg, is_refresh=is_refresh, status=status)

        if not isinstance(data, dict):
            raise AuthError('AUTH_BAD_RESPONSE', '授权服务返回格式无效', status=status)
        return data

    def _require_str(self, payload: dict[str, Any], key: str) -> str:
        val = payload.get(key)
        if not isinstance(val, str) or not val.strip():
            raise AuthError('AUTH_BAD_RESPONSE', '授权服务缺少有效的 %s' % key)
        return val.strip()

    def _require_pos_num(self, payload: dict[str, Any], key: str) -> float:
        val = payload.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
            raise AuthError('AUTH_BAD_RESPONSE', '授权服务缺少有效的 %s' % key)
        return float(val)

    def _adopt_tokens(self, payload: dict[str, Any], previous: dict[str, Any] | None = None) -> dict[str, Any]:
        access_token = self._require_str(payload, 'access_token')
        raw_refresh = payload.get('refresh_token')
        refresh_token = raw_refresh.strip() if isinstance(raw_refresh, str) and raw_refresh.strip() else (
            previous.get('refresh_token', '') if isinstance(previous, dict) else ''
        )
        if not refresh_token:
            raise AuthError('AUTH_BAD_RESPONSE', '授权服务没有返回 refresh_token')
        expires_in = self._require_pos_num(payload, 'expires_in')
        now = self._now()
        member = {
            'auth_origin': self.auth_origin,
            'gateway_origin': self.gateway_origin,
            'client_id': self.client_id,
            'access_token': access_token,
            'refresh_token': refresh_token,
            'expires_at': now + expires_in,
            'member_id': str(payload.get('member_id') or (previous or {}).get('member_id') or '').strip(),
            'scope': str(payload.get('scope') or (previous or {}).get('scope') or '').strip(),
            'delegation_id': str(payload.get('delegation_id') or (previous or {}).get('delegation_id') or '').strip(),
            'agent_session_id': str(payload.get('agent_session_id') or (previous or {}).get('agent_session_id') or '').strip(),
            'updated_at': now,
        }
        return member

    def _public_dto(
        self,
        *,
        signed: bool,
        status: str,
        member: dict[str, Any] | None = None,
        pending: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Sanitized public DTO; guaranteed never to include tokens or device_code."""
        now = self._now()
        if pending:
            h5_url, pc_url = verification_urls(
                pending['user_code'],
                self.buyer_mobile_origin,
                self.buyer_pc_origin,
            )
            expires_in = max(0, int(round(float(pending.get('expires_at', 0)) - now)))
            interval = int(pending.get('interval') or 5)
            user_code = str(pending['user_code'])
        else:
            h5_url = ''
            pc_url = ''
            expires_in = 0
            interval = 0
            user_code = ''
        return {
            'signed': bool(signed),
            'status': status,
            'member_tail': member_tail(member.get('member_id')) if signed and member else '',
            'user_code': user_code,
            'verification_url': h5_url,
            'pc_url': pc_url,
            'expires_in': expires_in,
            'interval': interval,
        }

    def is_signed(self) -> bool:
        """True if a valid scoped member token record exists."""
        return self._read_scoped_member() is not None

    def granted_scopes(self) -> set[str]:
        """Return granted scopes for the active scoped member (internal use only)."""
        member = self._read_scoped_member()
        if not member:
            return set()
        raw = str(member.get('scope') or '').strip()
        if not raw:
            return set()
        return {part for part in raw.replace(',', ' ').split() if part}

    def status(self) -> dict[str, Any]:
        """Return sanitized auth status without contacting the AS."""
        member = self._read_scoped_member()
        if member is not None:
            return self._public_dto(signed=True, status='authorized', member=member)
        pending = self._read_scoped_device()
        if pending is not None and float(pending.get('expires_at', 0)) > self._now():
            return self._public_dto(signed=False, status='pending', pending=pending)
        return self._public_dto(signed=False, status='signed_out')

    def start(self, *, reuse_pending: bool = False) -> dict[str, Any]:
        """Initiate RFC 8628 Device Flow against `{auth_origin}/oauth2/device_authorization`."""
        if reuse_pending:
            existing = self._read_scoped_device()
            if existing is not None and float(existing.get('expires_at', 0)) - self._now() > 10:
                return self._public_dto(signed=False, status='pending', pending=existing)

        payload = self._post_json(
            self._device_url,
            {
                'client_id': self.client_id,
                'scope': ' '.join(self.scopes),
                'resource': self.resource,
                'source_platform': self.source_platform,
            },
        )
        device_code = self._require_str(payload, 'device_code')
        user_code = self._require_str(payload, 'user_code')
        expires_in = self._require_pos_num(payload, 'expires_in')
        raw_interval = payload.get('interval')
        interval = int(raw_interval) if isinstance(raw_interval, (int, float)) and not isinstance(raw_interval, bool) and raw_interval >= 1 else 5
        h5_url, pc_url = verification_urls(user_code, self.buyer_mobile_origin, self.buyer_pc_origin)
        now = self._now()
        pending = {
            'auth_origin': self.auth_origin,
            'gateway_origin': self.gateway_origin,
            'client_id': self.client_id,
            'device_code': device_code,
            'user_code': user_code,
            'verification_url': h5_url,
            'pc_url': pc_url,
            'interval': interval,
            'expires_at': now + expires_in,
            'started_at': now,
        }
        self.device_store.write(pending)
        return self._public_dto(signed=False, status='pending', pending=pending)

    def poll(self) -> dict[str, Any]:
        """Poll `{auth_origin}/oauth2/device/status` and exchange authorized device_code for tokens."""
        current = self._read_scoped_device()
        if current is None:
            raise AuthError('AUTH_REQUIRED', '还没有进行中的登录，请先发起登录')
        if float(current.get('expires_at', 0)) <= self._now():
            self.device_store.clear()
            raise AuthError('AUTH_EXPIRED', '登录码已过期，请重新获取')

        try:
            status_payload = self._post_json(self._status_url, {'device_code': current['device_code']})
        except AuthError as exc:
            if exc.code in ('AUTH_DENIED', 'AUTH_EXPIRED'):
                self.device_store.clear()
            raise

        state = str(status_payload.get('status') or '').strip().upper()
        if state == 'AUTHORIZED':
            token_payload = self._post_json(
                self._token_url,
                {
                    'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
                    'client_id': self.client_id,
                    'device_code': current['device_code'],
                    'resource': self.resource,
                },
            )
            member = self._adopt_tokens(token_payload)
            self.member_store.write(member)
            self.device_store.clear()
            return self._public_dto(signed=True, status='authorized', member=member)

        if state == 'PENDING':
            raw_interval = status_payload.get('interval')
            interval = int(raw_interval) if isinstance(raw_interval, (int, float)) and not isinstance(raw_interval, bool) and raw_interval >= 1 else int(current.get('interval') or 5)
            h5_url, pc_url = verification_urls(current['user_code'], self.buyer_mobile_origin, self.buyer_pc_origin)
            updated = dict(current)
            updated['interval'] = interval
            updated['verification_url'] = h5_url
            updated['pc_url'] = pc_url
            if updated != current:
                self.device_store.write(updated)
            return self._public_dto(signed=False, status='pending', pending=updated)

        self.device_store.clear()
        err_code = str(status_payload.get('error') or state or 'expired_token').strip().lower()
        raise _map_as_error(err_code, str(status_payload.get('error_description') or ''))

    def cancel(self) -> dict[str, Any]:
        """Cancel any pending device authorization flow."""
        self.device_store.clear()
        member = self._read_scoped_member()
        if member is not None:
            return self._public_dto(signed=True, status='authorized', member=member)
        return self._public_dto(signed=False, status='cancelled')

    def logout(self) -> dict[str, Any]:
        """Revoke refresh token best-effort and remove local member & device files."""
        member = self._read_scoped_member()
        if member is not None:
            token_to_revoke = member.get('refresh_token') or member.get('access_token')
            if token_to_revoke:
                try:
                    self._post_json(
                        self._revoke_url,
                        {
                            'client_id': self.client_id,
                            'token': token_to_revoke,
                            'token_type_hint': 'refresh_token' if member.get('refresh_token') else 'access_token',
                        },
                    )
                except AuthError:
                    pass
        self.member_store.clear()
        self.device_store.clear()
        return self._public_dto(signed=False, status='signed_out')

    def access_token(self) -> str:
        """Return a valid member access_token, refreshing single-flight within 60s of expiry."""
        member = self._read_scoped_member()
        if member is None:
            raise AuthError('AUTH_REQUIRED', '需要先完成筛电商城会员登录')
        expires_at = member.get('expires_at')
        if isinstance(expires_at, (int, float)) and not isinstance(expires_at, bool):
            if float(expires_at) - self.access_skew > self._now():
                return member['access_token']
        return self.force_refresh(failed_token=None)

    def force_refresh(self, failed_token: str | None = None) -> str:
        """Single-flight refresh; any HTTP 4xx immediately clears `member-auth.json`."""
        with self._refresh_lock:
            with self.member_store.locked():
                member = self.member_store.read_unlocked()
                if not self._matches_triple(member) or not member or not member.get('refresh_token'):
                    raise AuthError('AUTH_REQUIRED', '需要先完成筛电商城会员登录')
                current_token = str(member.get('access_token') or '')
                expires_at = float(member.get('expires_at') or 0)
                if expires_at - self.access_skew > self._now():
                    if failed_token is None or (current_token and current_token != failed_token):
                        return current_token

                try:
                    payload = self._post_json(
                        self._token_url,
                        {
                            'grant_type': 'refresh_token',
                            'client_id': self.client_id,
                            'refresh_token': member['refresh_token'],
                            'resource': self.resource,
                        },
                        is_refresh=True,
                    )
                except AuthError as exc:
                    if exc.code == 'AUTH_REQUIRED':
                        self.member_store.clear_unlocked()
                    raise

                rotated = self._adopt_tokens(payload, previous=member)
                self.member_store.write_unlocked(rotated)
                return rotated['access_token']
