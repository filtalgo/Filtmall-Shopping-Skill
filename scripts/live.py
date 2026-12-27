#!/usr/bin/env python3
"""WorkBuddy multi-card shared local daemon (127.0.0.1 only, SSE ready + Direct MCP API).

Run as a host background task:
    python scripts/live.py --conversation <conversation_id> [--user-key <user_key>]

Endpoints under http://127.0.0.1:<port>/<key>/:
  - GET  /<key>/ping           Daemon health & auth status
  - GET  /<key>/state?since=N  Latest state snapshot (diagnostic / poll fallback)
  - GET  /<key>/events?since=N Server-Sent Events stream (<= 4 clients, event: ready + 20s heartbeat)
  - POST /<key>/internal/push  Reload live/<conv_hash>.state.json & broadcast SSE (legacy compat)
  - POST /<key>/api/<action>   Direct MCP ShopActions dispatch (plus inline study_candidate)
  - OPTIONS /<key>/*           Strict CORS preflight (no wildcard '*')
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import queue
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import card_kit
import env_origin
import member_auth
import runtime_env
import shop_actions

IDLE = 30 * 60.0       # Idle auto-exit after 30 minutes without client activity
LONGEST = 3 * 3600.0   # Hard upper lifetime of 3 hours
MAX_BODY = 65_536      # 64 KB request body cap (413 if exceeded)
MAX_SSE_CLIENTS = 4    # Cap concurrent SSE streams per conversation (evict oldest)
SSE_HEARTBEAT = 20.0   # SSE comment heartbeat interval in seconds
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Wrong(Exception):
    """Validation error safe to display directly to the user."""


def conv_hash(conversation: str) -> str:
    return hashlib.sha256(str(conversation).encode('utf-8')).hexdigest()[:32]


def _live_dir(directory: str | Path) -> Path:
    return Path(directory) / 'live'


def _conf_store(directory: str | Path, conversation: str) -> member_auth.LockedJsonFile:
    return member_auth.LockedJsonFile(_live_dir(directory), conv_hash(conversation) + '.json', 'live.lock')


def _state_store(directory: str | Path, conversation: str) -> member_auth.LockedJsonFile:
    ch = conv_hash(conversation)
    return member_auth.LockedJsonFile(_live_dir(directory), ch + '.state.json', 'live-' + ch + '.lock')


def conf_file(directory: str | Path, conversation: str) -> Path:
    return _live_dir(directory) / (conv_hash(conversation) + '.json')


def state_file(directory: str | Path, conversation: str) -> Path:
    return _live_dir(directory) / (conv_hash(conversation) + '.state.json')


def base(conf: dict[str, Any]) -> str:
    return 'http://127.0.0.1:%d/%s/' % (int(conf['port']), conf['key'])


def running(conf: dict[str, Any], timeout: float = 0.4) -> bool:
    try:
        port = int(conf.get('port') or 0)
        key = str(conf.get('key') or '')
        if not 1 <= port <= 65535 or not re.fullmatch(r'[\w-]{20,64}', key):
            return False
        with OPENER.open(base(conf) + 'ping', timeout=timeout) as resp:
            data = json.load(resp)
            return isinstance(data, dict) and bool(data.get('ok'))
    except (OSError, ValueError, TypeError):
        return False


def push_state(conf: dict[str, Any], rev: int, turn_id: str = '', timeout: float = 0.5) -> bool:
    """Notify a running live daemon to reload live/<conv_hash>.state.json and broadcast SSE."""
    try:
        body = json.dumps({'rev': int(rev), 'turn_id': str(turn_id or '')}, ensure_ascii=False).encode('utf-8')
        req = urllib.request.Request(
            base(conf) + 'internal/push',
            data=body,
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
            method='POST',
        )
        with OPENER.open(req, timeout=timeout) as resp:
            data = json.load(resp)
            return isinstance(data, dict) and bool(data.get('ok'))
    except (OSError, ValueError, TypeError):
        return False


def _free(port: int = 0) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if os.name != 'nt':
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(('127.0.0.1', int(port or 0)))
        return int(probe.getsockname()[1])


def sweep_stale(directory: str | Path, *, now: float | None = None, max_age: float = LONGEST,
                keep_hash: str = '') -> int:
    """Remove orphan live/*.json files older than max_age whose /ping no longer responds."""
    folder = _live_dir(directory)
    if not folder.is_dir() or folder.is_symlink():
        return 0
    current = time.time() if now is None else float(now)
    removed = 0
    for entry in list(folder.glob('*.json')):
        name = entry.name
        if name.endswith('.state.json') or entry.is_symlink():
            continue
        stem = name[:-5]
        if keep_hash and stem == keep_hash:
            continue
        try:
            raw = json.loads(entry.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raw = {}
        started_at = raw.get('started_at') if isinstance(raw, dict) else None
        try:
            age = current - float(started_at) if isinstance(started_at, (int, float)) else (current - entry.stat().st_mtime)
        except OSError:
            continue
        if age < max_age:
            continue
        if isinstance(raw, dict) and running(raw, timeout=0.25):
            continue
        try:
            entry.unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return removed


def _valid_conf(conf: Any) -> bool:
    return (
        isinstance(conf, dict)
        and type(conf.get('port')) is int
        and 1 <= conf['port'] <= 65535
        and isinstance(conf.get('key'), str)
        and bool(re.fullmatch(r'[\w-]{20,64}', conf['key']))
    )


def reserve(directory: str | Path, conversation: str, *, environment: str = '',
            card_path: str = '') -> tuple[dict[str, Any], bool]:
    """Reserve a localhost port + 192-bit secret key for a conversation.

    Returns (conf, is_already_running). Sweeps stale >3h orphan confs on entry.
    """
    ch = conv_hash(conversation)
    sweep_stale(directory, keep_hash=ch)
    store = _conf_store(directory, conversation)
    with store.locked():
        existing = store.read_unlocked()
        if not _valid_conf(existing):
            existing = {}
        if existing and running(existing):
            if card_path and existing.get('card_path') != card_path:
                updated = dict(existing, card_path=card_path)
                store.write_unlocked(updated)
                return updated, True
            return existing, True
        try:
            port = _free(existing.get('port', 0))
        except OSError:
            port = _free(0)
            existing = {}
        conf = {
            'port': port,
            'key': existing.get('key') or secrets.token_urlsafe(24),
            'pid': os.getpid(),
            'environment': environment or existing.get('environment') or 'prod',
            'started_at': time.time(),
            'card_path': card_path or existing.get('card_path') or '',
        }
        store.write_unlocked(conf)
        return conf, False


def read_state(directory: str | Path, conversation: str) -> dict[str, Any] | None:
    store = _state_store(directory, conversation)
    try:
        data = store.read()
    except (OSError, member_auth.AuthError):
        return None
    return data if isinstance(data, dict) else None


def write_state(directory: str | Path, conversation: str, state: dict[str, Any]) -> dict[str, Any]:
    """Atomically write live/<conv_hash>.state.json with monotonically increasing rev."""
    store = _state_store(directory, conversation)
    with store.locked():
        prev = store.read_unlocked() or {}
        prev_rev = int(prev.get('rev') or 0) if isinstance(prev.get('rev'), int) else 0
        req_rev = int(state.get('rev') or 0) if isinstance(state.get('rev'), int) else 0
        next_rev = max(req_rev, prev_rev + 1)
        clean = card_kit.sanitize_state_value(dict(state))
        clean['rev'] = next_rev
        clean['updated_at'] = time.time()
        store.write_unlocked(clean)
        return clean


def command(conversation: str, user_key: str = 'local') -> str:
    """Build a platform-safe background launch command (Windows list2cmdline / POSIX shlex)."""
    py = sys.executable or ('python' if os.name == 'nt' else 'python3')
    words = [py, str(Path(__file__).resolve()), '--conversation', str(conversation)]
    if user_key and user_key != 'local':
        words += ['--user-key', str(user_key)]
    return subprocess.list2cmdline(words) if os.name == 'nt' else shlex.join(words)


def _fallback_target(client: Any) -> Any:
    target = getattr(client, 'target', None)
    if target is not None:
        return target
    env_name = getattr(client, 'environment', None)
    env_name = env_name if isinstance(env_name, str) and env_name in ('prod', 'pre') else 'prod'
    origins = env_origin.derive_origins(env_name)
    return SimpleNamespace(
        environment=env_name,
        control_url=getattr(client, 'control_url', env_origin.PROD_CONTROL_ORIGIN),
        agent_id=getattr(client, 'agent_id', 'filtmall-shopping-skill'),
        buyer_mobile_origin=getattr(client, 'buyer_mobile_origin', origins['buyer_mobile_origin']),
        buyer_pc_origin=getattr(client, 'buyer_pc_origin', origins['buyer_pc_origin']),
        gateway_origin=getattr(client, 'gateway_origin', origins['gateway_origin']),
        auth_origin=getattr(client, 'auth_origin', origins['auth_origin']),
        device_client_id=getattr(client, 'device_client_id', runtime_env.DEFAULT_DEVICE_CLIENT_ID),
        regions_file=runtime_env.DATA_DIR / ('regions-%s.json' % env_name),
    )


def _clean_title(value: Any) -> str:
    return re.sub(r'[\x00-\x1f\x7f「」“”"\'`<>{}\[\]]+', ' ', str(value or '')).strip()[:80] or '商品'


class Desk:
    """Per-conversation single-card controller: direct MCP ShopActions + SSE fan-out + async A2A study."""

    def __init__(
        self,
        client: Any,
        conversation: str,
        state_dir: str | Path,
        *,
        target: Any = None,
        shop: shop_actions.ShopActions | None = None,
        out_dir: str | Path | None = None,
        pace: float = 1.0,
    ) -> None:
        self.client = client
        self.conversation = str(conversation)
        self.state_dir = Path(state_dir)
        self.target = target or _fallback_target(client)
        self.shop = shop or shop_actions.ShopActions(self.target, self.state_dir, a2a_client=client)
        self.out_dir = str(Path(out_dir or (self.state_dir / 'live')) / ('job-' + secrets.token_hex(6)))
        self.pace = float(pace)
        self.lock = threading.Lock()
        self.touched = time.time()
        self._sse_clients: list[queue.Queue[str | None]] = []
        self._busy_jobs: dict[str, dict[str, Any]] = {}
        self._latest_state: dict[str, Any] = read_state(self.state_dir, self.conversation) or {}

    def a2a_signed(self) -> bool:
        try:
            value = self.client.conversation(self.conversation)
        except Exception:
            return False
        return isinstance(value, dict) and bool(value.get('delegation_id') or value.get('oauth_revoke_path'))

    def mcp_status(self) -> dict[str, Any]:
        try:
            status = self.shop.auth.status()
            return status if isinstance(status, dict) else {}
        except Exception:
            return {'signed': False, 'status': 'signed_out', 'member_tail': ''}

    def has_busy_jobs(self) -> bool:
        with self.lock:
            return bool(self._busy_jobs)

    def _open_trades(self) -> list[dict[str, Any]]:
        snaps = getattr(self.shop, '_checkout_snapshots', None)
        if not isinstance(snaps, dict):
            return []
        out = []
        with self.shop._lock:
            for sid, snap in list(snaps.items())[:5]:
                if isinstance(snap, dict):
                    out.append(card_kit.sanitize_state_value({
                        'checkout_session_id': str(sid),
                        'order_sn': str(snap.get('order_sn') or ''),
                        'amount_cents': snap.get('amount_cents'),
                    }))
        return out

    def _reload_state(self) -> dict[str, Any]:
        disk = read_state(self.state_dir, self.conversation)
        with self.lock:
            if isinstance(disk, dict):
                disk_rev = int(disk.get('rev') or 0) if isinstance(disk.get('rev'), int) else 0
                cur_rev = int(self._latest_state.get('rev') or 0) if isinstance(self._latest_state.get('rev'), int) else 0
                if disk_rev >= cur_rev:
                    self._latest_state = disk
            return dict(self._latest_state)

    def _enriched_state(self, state: dict[str, Any]) -> dict[str, Any]:
        ms = self.mcp_status()
        clean = card_kit.sanitize_state_value(dict(state or {}))
        rev = int(clean.get('rev') or 0) if isinstance(clean.get('rev'), int) else 0
        mcp_signed = bool(ms.get('signed'))
        a2a_signed = self.a2a_signed()
        member_tail = str(ms.get('member_tail') or clean.get('memberTail') or '')
        clean.update({
            'changed': True,
            'rev': rev,
            'environment': str(getattr(self.target, 'environment', None) or clean.get('environment') or 'prod'),
            'mcp_signed': mcp_signed,
            'mcpSigned': mcp_signed,
            'a2a_signed': a2a_signed,
            'a2aSigned': a2a_signed,
            'member_tail': member_tail,
            'memberTail': member_tail,
            'open_trades': self._open_trades(),
            'auth_pending': ms.get('status') == 'pending',
        })
        return clean

    def ping_payload(self) -> dict[str, Any]:
        state = self._reload_state()
        ms = self.mcp_status()
        with self.lock:
            busy_jobs = [dict(v) for v in self._busy_jobs.values()]
        return {
            'ok': True,
            'rev': int(state.get('rev') or 0) if isinstance(state.get('rev'), int) else 0,
            'environment': str(getattr(self.target, 'environment', 'prod') or 'prod'),
            'mcp_signed': bool(ms.get('signed')),
            'a2a_signed': self.a2a_signed(),
            'member_tail': str(ms.get('member_tail') or ''),
            'busy_jobs': busy_jobs,
        }

    def state_payload(self, since: int = 0) -> dict[str, Any]:
        state = self._reload_state()
        rev = int(state.get('rev') or 0) if isinstance(state.get('rev'), int) else 0
        if since > 0 and rev <= since:
            return {'changed': False, 'rev': rev}
        return self._enriched_state(state)

    def subscribe_sse(self) -> queue.Queue[str | None]:
        q: queue.Queue[str | None] = queue.Queue(maxsize=32)
        with self.lock:
            while len(self._sse_clients) >= MAX_SSE_CLIENTS:
                oldest = self._sse_clients.pop(0)
                try:
                    oldest.put_nowait(None)
                except queue.Full:
                    pass
            self._sse_clients.append(q)
        return q

    def unsubscribe_sse(self, q: queue.Queue[str | None]) -> None:
        with self.lock:
            if q in self._sse_clients:
                self._sse_clients.remove(q)

    def close_all_sse(self) -> None:
        with self.lock:
            clients = list(self._sse_clients)
            self._sse_clients.clear()
        for q in clients:
            try:
                q.put_nowait(None)
            except queue.Full:
                pass

    def _format_sse_state(self, enriched: dict[str, Any]) -> str:
        rev = int(enriched.get('rev') or 0)
        data = json.dumps(enriched, ensure_ascii=False, separators=(',', ':'))
        return 'event: state\nid: %d\ndata: %s\n\n' % (rev, data)

    def broadcast_state(self, state: dict[str, Any] | None = None) -> int:
        current = state if isinstance(state, dict) else self._reload_state()
        enriched = self._enriched_state(current)
        frame = self._format_sse_state(enriched)
        with self.lock:
            clients = list(self._sse_clients)
        sent = 0
        for q in clients:
            try:
                q.put_nowait(frame)
                sent += 1
            except queue.Full:
                pass
        return sent

    def handle_push(self, body: dict[str, Any]) -> dict[str, Any]:
        state = self._reload_state()
        clients = self.broadcast_state(state)
        rev = int(state.get('rev') or 0) if isinstance(state.get('rev'), int) else 0
        return {'ok': True, 'clients': clients, 'rev': rev}

    def _start_study_candidate(self, body: dict[str, Any]) -> dict[str, Any]:
        """Run outside-candidate analysis inline and return data.state directly (no cross-card SSE overwrite)."""
        import outside
        import service

        number = str(body.get('no') or '').strip()
        title = _clean_title(body.get('title'))
        if number and not re.fullmatch(r'[1-6]', number):
            return {
                'ok': False,
                'action': 'study_candidate',
                'code': 'INVALID_PARAM',
                'message': '请重新选择要分析的商品',
                'retryable': False,
                'auth_required': False,
                'mcp_signed': bool(self.mcp_status().get('signed')),
            }
        job_id = 'study-' + secrets.token_hex(6)
        candidate = {
            'title': title,
            'shop': _clean_title(body.get('shop') or '') if body.get('shop') else '',
            'price': re.sub(r'[^\d.]', '', str(body.get('price') or ''))[:12],
            'url': str(body.get('url') or '').strip(),
            'open': '打开商品页' if str(body.get('url') or '').strip().startswith('https://') else '',
            'code': str(body.get('code') or '').strip()[:80],
        }
        tmp_out = Path(self.out_dir) / job_id
        with self.lock:
            self._busy_jobs[job_id] = {'job_id': job_id, 'action': 'study_candidate', 'started_at': time.time()}
        try:
            saved = service.load_offers(self.client, self.conversation)
            picked = outside.picked((saved or {}).get('offers'), '就看第 %s 个：%s' % (number, title)) if number else None
            text = outside.ask_about(picked or candidate, (saved or {}).get('question') or '')
            out = service.handle(
                self.client,
                {
                    'op': 'send',
                    'conversation': self.conversation,
                    'text': text,
                    'host': 'workbuddy',
                    '_from_live': True,
                },
                'html',
                str(tmp_out),
            )
            prev = self._reload_state()
            next_state = out.get('_single_card_state')
            if isinstance(next_state, dict):
                merged = dict(next_state)
                if not merged.get('liveBase') and prev.get('liveBase'):
                    merged['liveBase'] = prev['liveBase']
                merged['cardMode'] = 'multi'
                clean_state = card_kit.sanitize_state_value(merged)
                return {
                    'ok': True,
                    'action': 'study_candidate',
                    'data': {
                        'accepted': True,
                        'job_id': job_id,
                        'state': clean_state,
                    },
                    'mcp_signed': bool(self.mcp_status().get('signed')),
                }
            if out.get('authorization_url'):
                return {
                    'ok': True,
                    'action': 'study_candidate',
                    'data': {
                        'accepted': True,
                        'job_id': job_id,
                        'a2a_auth_url': str(out['authorization_url']),
                    },
                    'auth_required': True,
                    'mcp_signed': bool(self.mcp_status().get('signed')),
                }
            return {
                'ok': False,
                'action': 'study_candidate',
                'code': 'STUDY_EMPTY',
                'message': str(out.get('message') or '暂未生成商品分析，请稍后重试'),
                'retryable': True,
                'auth_required': False,
                'mcp_signed': bool(self.mcp_status().get('signed')),
            }
        except service.ClientError as exc:
            return {
                'ok': False,
                'action': 'study_candidate',
                'code': exc.code,
                'message': str(exc),
                'retryable': True,
                'auth_required': False,
                'mcp_signed': bool(self.mcp_status().get('signed')),
            }
        except Exception as exc:
            print('live study_candidate: %s' % type(exc).__name__, file=sys.stderr)
            return {
                'ok': False,
                'action': 'study_candidate',
                'code': 'STUDY_FAILED',
                'message': '站外深度分析暂时失败，请稍后重试',
                'retryable': True,
                'auth_required': False,
                'mcp_signed': bool(self.mcp_status().get('signed')),
            }
        finally:
            shutil.rmtree(tmp_out, ignore_errors=True)
            with self.lock:
                self._busy_jobs.pop(job_id, None)

    def dispatch_action(self, action: str, body: dict[str, Any]) -> dict[str, Any]:
        canonical = str(action or '').strip().replace('-', '_')
        if canonical in ('study_candidate', 'study'):
            return self._start_study_candidate(body)
        result = self.shop.dispatch(canonical, body, self.conversation)
        return card_kit.sanitize_state_value(result)


class LocalHTTPServer(ThreadingHTTPServer):
    """127.0.0.1 HTTP server with Windows SO_REUSEADDR protection."""
    allow_reuse_address = (os.name != 'nt')
    daemon_threads = True


def _is_addr_in_use(exc: OSError) -> bool:
    return exc.errno == errno.EADDRINUSE or getattr(exc, 'winerror', None) == 10048


_LOOPBACK_ORIGIN_RE = re.compile(r'^http://(?:127\.0\.0\.1|localhost):\d+$')


def _origin_allowed(origin: str | None) -> bool:
    if origin is None or origin in ('null', 'file://'):
        return True
    return bool(_LOOPBACK_ORIGIN_RE.fullmatch(origin))


def _effective_cors_origin(origin: str | None, referer: str | None) -> str:
    """Return safe Access-Control-Allow-Origin for an already-authorized request (never '*').

    WorkBuddy Electron onBeforeSendHeaders strips `Origin` on `http://127.0.0.1*`, leaving
    `origin is None` even though its `about:srcdoc` iframe enforces CORS. Fall back to a
    validated loopback `Referer` origin, or `'null'` (opaque srcdoc / file:// origin).
    """
    if origin is not None:
        return origin
    if referer:
        try:
            rp = urlsplit(referer.strip())
            if rp.scheme == 'http' and rp.netloc and not rp.username and not rp.password:
                candidate = 'http://%s' % rp.netloc
                if _LOOPBACK_ORIGIN_RE.fullmatch(candidate):
                    return candidate
        except ValueError:
            pass
    return 'null'


def _create_handler(desk: Desk, conf: dict[str, Any], actual_port: int, stop_event: threading.Event):
    expected_host = '127.0.0.1:%d' % actual_port
    secret_key = str(conf['key'])

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *args: Any) -> None:
            pass

        def _write_cors(self, cors_origin: str | None) -> None:
            if cors_origin:
                self.send_header('Access-Control-Allow-Origin', cors_origin)
                self.send_header('Vary', 'Origin')

        def _send_json(self, status: int, value: dict[str, Any], origin: str | None) -> None:
            body = json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self._write_cors(origin)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            if self.close_connection:
                self.send_header('Connection', 'close')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_status(self, status: int, message: str = '', origin: str | None = None, *, include_cors: bool = False) -> None:
            body = json.dumps({'ok': False, 'message': message or str(status)}, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            if include_cors:
                self._write_cors(origin)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            if self.close_connection:
                self.send_header('Connection', 'close')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _authorize(self) -> tuple[list[str], dict[str, list[str]], str] | None:
            parsed = urlsplit(self.path)
            parts = [p for p in parsed.path.split('/') if p]
            host_hdr = self.headers.get('Host')
            origin = self.headers.get('Origin')
            if (
                host_hdr != expected_host
                or not _origin_allowed(origin)
                or len(parts) < 2
                or not secrets.compare_digest(parts[0], secret_key)
            ):
                # Reject strictly BEFORE writing any CORS header.
                self._send_status(403, 'Forbidden', include_cors=False)
                return None
            cors_origin = _effective_cors_origin(origin, self.headers.get('Referer'))
            return parts, parse_qs(parsed.query), cors_origin

        def do_OPTIONS(self) -> None:
            auth = self._authorize()
            if auth is None:
                return
            _parts, _query, origin = auth
            desk.touched = time.time()
            self.send_response(204)
            self._write_cors(origin)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Max-Age', '600')
            self.send_header('Content-Length', '0')
            self.end_headers()

        def do_GET(self) -> None:
            auth = self._authorize()
            if auth is None:
                return
            parts, query, origin = auth
            desk.touched = time.time()
            endpoint = parts[1]
            if endpoint == 'ping' and len(parts) == 2:
                return self._send_json(200, desk.ping_payload(), origin)
            if endpoint == 'state' and len(parts) == 2:
                raw_since = (query.get('since') or ['0'])[0]
                try:
                    since = max(0, int(raw_since))
                except ValueError:
                    since = 0
                return self._send_json(200, desk.state_payload(since), origin)
            if endpoint == 'events' and len(parts) == 2:
                return self._handle_sse(query, origin)
            self._send_status(404, 'Not Found', origin, include_cors=True)

        def _handle_sse(self, query: dict[str, list[str]], origin: str | None) -> None:
            raw_since = (query.get('since') or [self.headers.get('Last-Event-ID') or '0'])[0]
            try:
                since = max(0, int(raw_since))
            except ValueError:
                since = 0
            self.send_response(200)
            self._write_cors(origin)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Connection', 'keep-alive')
            self.send_header('X-Accel-Buffering', 'no')
            self.end_headers()
            self.close_connection = True
            q = desk.subscribe_sse()
            try:
                ready_json = json.dumps(desk.ping_payload(), ensure_ascii=False, separators=(',', ':'))
                self.wfile.write(('event: ready\ndata: %s\n\n' % ready_json).encode('utf-8'))
                self.wfile.flush()
                initial = desk.state_payload(since)
                if initial.get('changed'):
                    frame = desk._format_sse_state(initial)
                    self.wfile.write(frame.encode('utf-8'))
                    self.wfile.flush()
                while not stop_event.is_set():
                    try:
                        item = q.get(timeout=SSE_HEARTBEAT)
                    except queue.Empty:
                        self.wfile.write(b': ping\n\n')
                        self.wfile.flush()
                        continue
                    if item is None:
                        break
                    self.wfile.write(item.encode('utf-8'))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                desk.unsubscribe_sse(q)

        def do_POST(self) -> None:
            auth = self._authorize()
            if auth is None:
                return
            parts, _query, origin = auth
            desk.touched = time.time()
            raw_len = self.headers.get('Content-Length')
            try:
                size = int(raw_len) if raw_len is not None else 0
            except ValueError:
                return self._send_status(400, 'Invalid Content-Length', origin, include_cors=True)
            if size < 0:
                return self._send_status(400, 'Invalid Content-Length', origin, include_cors=True)
            if size > MAX_BODY:
                # Bounded drain so Windows closesocket() delivers 413 cleanly without TCP RST.
                remaining = min(size, MAX_BODY * 2)
                while remaining > 0:
                    try:
                        chunk = self.rfile.read(min(remaining, 8192))
                    except OSError:
                        break
                    if not chunk:
                        break
                    remaining -= len(chunk)
                self.close_connection = True
                return self._send_status(413, 'Payload Too Large', origin, include_cors=True)
            raw = self.rfile.read(size) if size > 0 else b'{}'
            if len(raw) > MAX_BODY:
                return self._send_status(413, 'Payload Too Large', origin, include_cors=True)
            try:
                body = json.loads(raw.decode('utf-8')) if raw.strip() else {}
            except (UnicodeDecodeError, ValueError):
                return self._send_status(400, 'Invalid JSON', origin, include_cors=True)
            if not isinstance(body, dict):
                return self._send_status(400, 'JSON object required', origin, include_cors=True)

            endpoint = parts[1]
            if endpoint == 'internal' and len(parts) == 3 and parts[2] == 'push':
                return self._send_json(200, desk.handle_push(body), origin)
            if endpoint == 'api' and len(parts) == 3:
                return self._send_json(200, desk.dispatch_action(parts[2], body), origin)
            self._send_status(404, 'Not Found', origin, include_cors=True)

    return Handler


def bind_server(desk: Desk, conf: dict[str, Any], *, directory: str | Path | None = None,
                conversation: str = '', stop_event: threading.Event | None = None) -> tuple[LocalHTTPServer | None, dict[str, Any]]:
    """Bind 127.0.0.1 HTTP server with EADDRINUSE recovery."""
    stop = stop_event or threading.Event()
    port = int(conf['port'])
    try:
        server = LocalHTTPServer(('127.0.0.1', port), _create_handler(desk, conf, port, stop))
    except OSError as exc:
        if not _is_addr_in_use(exc):
            raise
        if running(conf):
            return None, conf
        # Port grabbed by another process: rebind ephemeral port and update live conf atomically.
        server = LocalHTTPServer(('127.0.0.1', 0), _create_handler(desk, conf, 0, stop))
        actual_port = int(server.server_address[1])
        conf = dict(conf, port=actual_port, pid=os.getpid(), started_at=time.time())
        server.RequestHandlerClass = _create_handler(desk, conf, actual_port, stop)
        if directory is not None and conversation:
            store = _conf_store(directory, conversation)
            store.write(conf)
    actual_port = int(server.server_address[1])
    if actual_port != conf['port']:
        conf = dict(conf, port=actual_port)
        server.RequestHandlerClass = _create_handler(desk, conf, actual_port, stop)
    return server, conf


def serve(desk: Desk, conf: dict[str, Any], *, directory: str | Path | None = None,
          conversation: str = '', idle: float = IDLE, longest: float = LONGEST,
          on_ready: Any = None) -> None:
    """Run the localhost daemon until idle timeout, hard ceiling, or shutdown."""
    stop_event = threading.Event()
    server, active_conf = bind_server(desk, conf, directory=directory, conversation=conversation, stop_event=stop_event)
    if server is None:
        return
    conf.update(active_conf)
    if callable(on_ready):
        on_ready(server, active_conf)
    began = time.time()

    def leave() -> None:
        step = min(5.0, max(0.05, min(idle, longest) / 4.0))
        while not stop_event.is_set():
            now = time.time()
            if not desk.has_busy_jobs() and ((now - desk.touched) >= idle or (now - began) >= longest):
                break
            stop_event.wait(step)
        stop_event.set()
        desk.close_all_sse()
        try:
            server.shutdown()
        except Exception:
            pass

    threading.Thread(target=leave, daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        stop_event.set()
        desk.close_all_sse()
        server.server_close()
        shutil.rmtree(desk.out_dir, ignore_errors=True)


def main() -> None:
    import service
    parser = argparse.ArgumentParser(description='右侧单卡的本机服务，放在后台任务里运行。')
    parser.add_argument('--conversation', required=True)
    parser.add_argument('--user-key', default='local')
    parser.set_defaults(control_url=None, agent_id=None, state_dir=None)
    args = parser.parse_args()
    target, directory = service.state_directory(args)
    conf, on = reserve(directory, args.conversation, environment=target.environment)
    if on:
        print('右侧卡片已经接通，不用再启动。')
        return
    print('右侧卡片已接通。', flush=True)
    desk = Desk(service.build_client(args), args.conversation, directory, target=target)
    serve(desk, conf, directory=directory, conversation=args.conversation)
    print('右侧卡片已停用。不用告诉用户，也不用重新启动。')


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
