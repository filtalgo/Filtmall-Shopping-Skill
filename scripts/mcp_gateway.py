#!/usr/bin/env python3
"""Pure-stdlib JSON-RPC 2.0 MCP Gateway client with TTL caching and auth retry.

Speaks MCP protocol revision 2026-07-28 to `{gateway_origin}/gateway/mcp`,
injecting the mandatory `_meta` envelope on every request (`tools/list` and
`tools/call`), respecting environment proxy settings, blocking silent redirects,
and preserving the exact `idempotency_key` across a single auth-refresh retry.
"""
from __future__ import annotations

from collections import OrderedDict
import copy
import json
import socket
import threading
import time
from typing import Any, Callable
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit
import uuid

import env_origin

GATEWAY_PROTOCOL_VERSION = '2026-07-28'
CLIENT_NAME = 'filtmall-shopping'
CLIENT_VERSION = '3.1.2'
DEFAULT_TIMEOUT = 8.0
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_ERROR_BODY_BYTES = 64 * 1024

TOOL_TIMEOUTS: dict[str, float] = {
    'get_spu_detail': 10.0,
    'get_product_details': 12.0,
    'get_product_trust': 10.0,
    'get_product_evidence': 10.0,
    'get_brand_knowledge': 10.0,
    'shopping.logistics.get': 10.0,
    'shopping.after_sale.list': 10.0,
    'shopping.after_sale.get': 10.0,
    'shopping.after_sale.list_reasons': 10.0,
    'shopping.after_sale.get_apply_info': 10.0,
    'shopping.after_sale.create': 10.0,
    'shopping.after_sale.cancel': 10.0,
    'shopping.after_sale.submit_return_logistics': 10.0,
    'shopping.after_sale.get_return_traces': 10.0,
    'shopping.after_sale.get_store_return_address': 10.0,
    'shopping.customer_service.open': 10.0,
    'shopping.address.region_selector': 15.0,
    'shopping.checkout.preview_total': 15.0,
    'shopping.checkout.create_from_cart': 15.0,
    'shopping.checkout.select_address': 15.0,
    'shopping.checkout.prepare_payment': 15.0,
    'shopping.checkout.refresh_payment_status': 15.0,
    'product_feedback_get': 20.0,
    'search_makeup_components': 20.0,
    'platform_knowledge_search': 20.0,
    'external_product_search': 25.0,
    'web_search': 25.0,
    'product_research_collect': 45.0,
}

AUTH_RETRY_CODES = frozenset({
    'missing_token',
    'invalid_token',
    'expired_token',
})


class GatewayError(Exception):
    """Structured error raised by MCP Gateway transport or tool execution."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int | None = None,
        retryable: bool = False,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = str(code or 'MCP_ERROR')
        self.message = str(message or '网关请求失败')
        self.status = status
        self.retryable = bool(retryable)
        self.details = details


class NoRedirect(urllib_request.HTTPRedirectHandler):
    """Reject HTTP redirects so bearer tokens never leak to unexpected hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_gateway_origin(origin: str | None) -> str:
    """Validate that `origin` is a bare HTTPS origin with no path/query/credentials."""
    raw = (origin if origin is not None else env_origin.PROD_GATEWAY_ORIGIN).strip()
    try:
        parts = urlsplit(raw)
        parts.port
    except ValueError:
        raise GatewayError('BAD_CONFIG', '网关地址格式无效') from None
    if (
        parts.scheme != 'https'
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or parts.path not in ('', '/')
        or '#' in raw
        or '?' in raw
        or any(ch.isspace() or ord(ch) < 32 for ch in raw)
    ):
        raise GatewayError('BAD_CONFIG', '网关地址必须是合法的 HTTPS 根域名')
    return raw.rstrip('/')


def build_meta(client_version: str = CLIENT_VERSION) -> dict[str, Any]:
    """Build mandatory MCP `_meta` envelope required by both prod and pre gateways."""
    return {
        'io.modelcontextprotocol/protocolVersion': GATEWAY_PROTOCOL_VERSION,
        'io.modelcontextprotocol/clientCapabilities': {},
        'io.modelcontextprotocol/clientInfo': {
            'name': CLIENT_NAME,
            'version': client_version,
        },
    }


def stable_json(value: Any) -> str:
    """Deterministic JSON serialization for cache keys."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def is_auth_retryable_error(exc: Exception) -> bool:
    """True when a GatewayError indicates a stale/invalid bearer token worth one refresh."""
    if not isinstance(exc, GatewayError):
        return False
    if exc.status == 401:
        return True
    return exc.code.strip().lower() in AUTH_RETRY_CODES


def _first_text_content(result: dict[str, Any]) -> str | None:
    content = result.get('content')
    if not isinstance(content, list):
        return None
    for item in content:
        if isinstance(item, dict) and item.get('type') == 'text' and isinstance(item.get('text'), str):
            return item['text']
    return None


def unwrap_tool_result(result: dict[str, Any]) -> Any:
    """Extract structuredContent or first JSON text payload from an MCP tool result."""
    structured = result.get('structuredContent')
    if isinstance(structured, dict):
        return structured
    text = _first_text_content(result)
    if text is None:
        return result
    try:
        parsed = json.loads(text)
    except ValueError:
        return result
    return parsed if isinstance(parsed, (dict, list)) else result


def _parse_tool_error(result: dict[str, Any], status: int | None) -> GatewayError:
    text = _first_text_content(result)
    code = 'MCP_TOOL_ERROR'
    message = '网关工具执行失败'
    details: Any = result
    if text:
        message = text[:300]
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            raw_code = parsed.get('code') or parsed.get('error')
            if isinstance(raw_code, str) and raw_code.strip():
                code = raw_code.strip()
            raw_msg = parsed.get('message') or parsed.get('error_description')
            if isinstance(raw_msg, str) and raw_msg.strip():
                message = raw_msg.strip()[:300]
            details = parsed
    return GatewayError(code, message, status=status, retryable=False, details=details)


class BoundedTTLCache:
    """Thread-safe bounded LRU+TTL in-memory cache."""

    def __init__(self, max_entries: int = 200, now: Callable[[], float] | None = None) -> None:
        self.max_entries = max(1, int(max_entries))
        self._now = now or time.monotonic
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str, str], tuple[float, Any]] = OrderedDict()

    def get(self, key: tuple[str, str, str]) -> tuple[bool, Any]:
        current = self._now()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False, None
            expires_at, value = entry
            if expires_at <= current:
                del self._entries[key]
                return False, None
            self._entries.move_to_end(key)
            return True, copy.deepcopy(value)

    def set(self, key: tuple[str, str, str], value: Any, ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            return
        current = self._now()
        expires_at = current + float(ttl_seconds)
        stored = copy.deepcopy(value)
        with self._lock:
            self._entries[key] = (expires_at, stored)
            self._entries.move_to_end(key)
            expired = [k for k, (exp, _) in self._entries.items() if exp <= current]
            for k in expired:
                del self._entries[k]
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def invalidate(self, tool: str | None = None, origin: str | None = None) -> None:
        with self._lock:
            if tool is None and origin is None:
                self._entries.clear()
                return
            to_drop = [
                k for k in self._entries
                if (tool is None or k[1] == tool) and (origin is None or k[0] == origin)
            ]
            for k in to_drop:
                del self._entries[k]

    def clear(self) -> None:
        self.invalidate()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


class McpGateway:
    """JSON-RPC 2.0 MCP Gateway client."""

    def __init__(
        self,
        gateway_origin: str | None = None,
        *,
        opener: urllib_request.OpenerDirector | None = None,
        transport: Callable[[str, bytes, dict[str, str], float], tuple[int, bytes]] | None = None,
        client_version: str = CLIENT_VERSION,
        default_timeout: float = DEFAULT_TIMEOUT,
        max_cache_entries: int = 200,
        now: Callable[[], float] | None = None,
    ) -> None:
        self.gateway_origin = validate_gateway_origin(gateway_origin)
        self.endpoint = self.gateway_origin + '/gateway/mcp'
        self.client_version = client_version
        self.default_timeout = float(default_timeout)
        self._opener = opener or urllib_request.build_opener(
            urllib_request.ProxyHandler(),
            NoRedirect(),
        )
        self._transport = transport
        self.cache = BoundedTTLCache(max_entries=max_cache_entries, now=now)

    def timeout_for(self, tool: str, override: float | None = None) -> float:
        if override is not None:
            return float(override)
        return TOOL_TIMEOUTS.get(tool, self.default_timeout)

    def _send(self, url: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        if self._transport is not None:
            return self._transport(url, body, headers, timeout)
        req = urllib_request.Request(url, data=body, headers=headers, method='POST')
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                status = getattr(resp, 'status', 200)
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise GatewayError('INVALID_GATEWAY_RESPONSE', '网关响应体积超出上限', status=status)
                return status, raw
        except urllib_error.HTTPError as exc:
            status = exc.code
            try:
                raw = exc.read(MAX_ERROR_BODY_BYTES)
            except (OSError, AttributeError):
                raw = b''
            return status, raw
        except (socket.timeout, TimeoutError):
            raise GatewayError('UPSTREAM_TIMEOUT', '筛电网关请求超时，请稍后重试', retryable=True) from None
        except urllib_error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise GatewayError('UPSTREAM_TIMEOUT', '筛电网关请求超时，请稍后重试', retryable=True) from None
            raise GatewayError('UPSTREAM_UNAVAILABLE', '无法连接筛电网关', retryable=True) from None
        except OSError:
            raise GatewayError('UPSTREAM_UNAVAILABLE', '筛电网关连接异常', retryable=True) from None

    def _post_rpc(
        self,
        method: str,
        params: dict[str, Any],
        *,
        tool_name: str | None = None,
        access_token: str | None = None,
        anonymous: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if not anonymous and (not isinstance(access_token, str) or not access_token):
            raise GatewayError('MISSING_TOKEN', '缺少会员凭据，需要先完成筛电商城登录')

        request_id = str(uuid.uuid4())
        enriched_params = dict(params)
        enriched_params['_meta'] = build_meta(self.client_version)
        envelope = {
            'jsonrpc': '2.0',
            'id': request_id,
            'method': method,
            'params': enriched_params,
        }
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
            'Mcp-Protocol-Version': GATEWAY_PROTOCOL_VERSION,
            'Mcp-Method': method,
        }
        if tool_name:
            headers['Mcp-Name'] = tool_name
        if access_token:
            headers['Authorization'] = 'Bearer ' + access_token

        effective_timeout = float(timeout) if timeout is not None else (
            self.timeout_for(tool_name) if tool_name else self.default_timeout
        )
        body = json.dumps(envelope, ensure_ascii=False).encode('utf-8')
        status, raw = self._send(self.endpoint, body, headers, effective_timeout)

        payload: Any = None
        if raw:
            try:
                payload = json.loads(raw.decode('utf-8'))
            except (UnicodeDecodeError, ValueError):
                raise GatewayError(
                    'INVALID_GATEWAY_RESPONSE',
                    '网关返回了无法解析的内容',
                    status=status,
                    retryable=status >= 500,
                ) from None

        if isinstance(payload, dict) and isinstance(payload.get('error'), dict):
            err = payload['error']
            data = err.get('data') if isinstance(err.get('data'), dict) else {}
            raw_code = data.get('code')
            if not isinstance(raw_code, str) or not raw_code.strip():
                err_code = err.get('code')
                raw_code = err_code if isinstance(err_code, str) and err_code.strip() else 'MCP_ERROR'
            message = err.get('message') if isinstance(err.get('message'), str) and err['message'].strip() else '网关返回错误'
            raise GatewayError(
                raw_code.strip(),
                message.strip(),
                status=status,
                retryable=status >= 500,
                details=data or err,
            )

        if status < 200 or status >= 300:
            code = 'UPSTREAM_UNAVAILABLE' if status >= 500 else 'GATEWAY_HTTP_ERROR'
            if status == 401:
                code = 'invalid_token'
            elif status == 429:
                code = 'RATE_LIMITED'
            raise GatewayError(
                code,
                '网关请求失败（HTTP %d）' % status,
                status=status,
                retryable=status >= 500 or status == 429,
                details=payload,
            )

        if (
            not isinstance(payload, dict)
            or payload.get('jsonrpc') != '2.0'
            or payload.get('id') != request_id
            or not isinstance(payload.get('result'), dict)
        ):
            raise GatewayError('INVALID_GATEWAY_RESPONSE', '网关返回的 JSON-RPC 信封不合法', status=status)

        return payload['result']

    def list_tools(
        self,
        *,
        access_token: str | None = None,
        anonymous: bool = True,
        timeout: float | None = None,
    ) -> list[dict[str, Any]]:
        """List MCP tools available for the current identity (carries mandatory `_meta`)."""
        result = self._post_rpc(
            'tools/list',
            {},
            access_token=access_token,
            anonymous=anonymous,
            timeout=timeout,
        )
        tools = result.get('tools')
        return tools if isinstance(tools, list) else []

    def call_tool(
        self,
        tool: str,
        args: dict[str, Any] | None = None,
        *,
        access_token: str | None = None,
        anonymous: bool = False,
        timeout: float | None = None,
        cache_ttl: float = 0.0,
        bypass_cache: bool = False,
    ) -> Any:
        """Call one MCP tool, optionally using the bounded TTL cache on success."""
        call_args = dict(args or {})
        use_cache = cache_ttl > 0 and not bypass_cache
        cache_key = (self.gateway_origin, tool, stable_json(call_args)) if use_cache else None
        if cache_key is not None:
            hit, cached_value = self.cache.get(cache_key)
            if hit:
                return cached_value

        result = self._post_rpc(
            'tools/call',
            {'name': tool, 'arguments': call_args},
            tool_name=tool,
            access_token=access_token,
            anonymous=anonymous,
            timeout=timeout,
        )
        if result.get('isError') is True:
            raise _parse_tool_error(result, status=200)

        unwrapped = unwrap_tool_result(result)
        if cache_key is not None:
            self.cache.set(cache_key, unwrapped, cache_ttl)
        return unwrapped

    def call_with_auth(
        self,
        auth: Any,
        tool: str,
        args: dict[str, Any] | None = None,
        *,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        cache_ttl: float = 0.0,
        bypass_cache: bool = False,
    ) -> Any:
        """Call an authenticated MCP tool with single-flight refresh and exact-key retry.

        If the gateway rejects the bearer token with HTTP 401 or
        `missing_token`/`invalid_token`/`expired_token`, refreshes the member token
        once via `auth` and replays the call ONCE using the exact same
        `idempotency_key`. Transport/5xx errors are never replayed.
        """
        call_args = dict(args or {})
        if idempotency_key:
            ctx = dict(call_args.get('context')) if isinstance(call_args.get('context'), dict) else {}
            ctx['idempotency_key'] = idempotency_key
            call_args['context'] = ctx

        token = auth.access_token()
        try:
            return self.call_tool(
                tool,
                call_args,
                access_token=token,
                anonymous=False,
                timeout=timeout,
                cache_ttl=cache_ttl,
                bypass_cache=bypass_cache,
            )
        except GatewayError as exc:
            if not is_auth_retryable_error(exc):
                raise
            fresh_token = auth.force_refresh(failed_token=token)
            return self.call_tool(
                tool,
                call_args,
                access_token=fresh_token,
                anonymous=False,
                timeout=timeout,
                cache_ttl=cache_ttl,
                bypass_cache=bypass_cache,
            )
