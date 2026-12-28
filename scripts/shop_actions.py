#!/usr/bin/env python3
"""Direct MCP Gateway action executor for Filtmall Skill v3.1.0 single-card UI.

Pure Python 3.10+ stdlib. Implements product (SPU/SKU/wantAdd price check),
member OAuth, immediate cart mutations, address & region selector, lossless
yuan/cents checkout with single-use preview lock & reconciliation recovery,
orders/logistics, after-sale, and 3-tier customer service cascade.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, wait as wait_futures
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, quote, urlsplit
import zlib

import env_origin
import mcp_gateway
import member_auth

SHIPPING_SCOPE_META = {
    'VIRTUAL_NO_SHIPPING': ('虚拟商品免物流', True),
    'DEFAULT_FREE': ('包邮', True),
    'NATIONWIDE_FREE': ('包邮', True),
    'AREA_LIMITED_FREE': ('指定地区包邮，其余以结算为准', False),
    'CHARGED': ('运费以结算为准', False),
    'NOT_SUPPORTED': ('暂不支持配送', False),
    'UNKNOWN': ('运费以结算为准', None),
}

ORDER_STATUS_GROUPS = {
    'all': (),
    'unpaid': ('UNPAID',),
    'paid': ('PAID', 'WAIT_CONFIRM', 'UNDELIVERED'),
    'delivered': ('DELIVERED',),
    'completed': ('COMPLETED',),
    'cancelled': ('CANCELLED',),
}

ORDER_STATUS_LABELS = {
    'UNPAID': '待付款', 'PAID': '已付款', 'WAIT_CONFIRM': '待确认',
    'UNDELIVERED': '待发货', 'DELIVERED': '已发货', 'COMPLETED': '已完成',
    'STAY_PICKED_UP': '待取货', 'PARTS_DELIVERED': '部分发货', 'TAKE': '已收货',
    'CANCELLED': '已取消', 'PROCURE_UNPAID': '采购待付款', 'AFTER_SALE': '售后中',
}

ORDER_PHASES = {
    'UNPAID': 'unpaid', 'PAID': 'preparing', 'WAIT_CONFIRM': 'preparing',
    'UNDELIVERED': 'preparing', 'DELIVERED': 'shipping', 'PARTS_DELIVERED': 'shipping',
    'STAY_PICKED_UP': 'pickup', 'TAKE': 'received', 'COMPLETED': 'received',
    'CANCELLED': 'cancelled',
}

SALE_STATES = {
    'APPLY': ('applied', '已提交申请'), 'PASS': ('agreed', '商家已同意'),
    'BUYER_RETURN': ('returning', '待寄回商品'), 'SELLER_CONFIRM': ('checking', '商家验收中'),
    'WAIT_REFUND': ('refunding', '退款处理中'), 'COMPLETE': ('refunded', '退款完成'),
    'REFUSE': ('refused', '商家已拒绝'), 'SELLER_TERMINATION': ('ended', '售后已终止'),
    'BUYER_CANCEL': ('withdrawn', '已撤销'),
}

NOISE_PARAM_KEYS = frozenset({
    '吊牌价（元）', '有无夹层', '是否为有机食品', '箱包外袋种类', '包装类型', '适用场景',
    '货号', '商品条形码', '条形码', '产品标准号', '执行标准号', '产品执行的标准编号',
    '注册人/备案人的名称', '注册人/备案人的地址', '生产企业地址', '规格类型',
    '是否为特殊用途化妆品', '使用注意事项',
    'barcode', 'bar_code', 'standard_no', 'product_standard_no', 'evidence_id', 'internal_id',
})

SYSTEM_DEFAULT_REVIEW_RE = re.compile(
    r'^(?:系统默认好评|默认好评|此用户没有填写评价|该用户没有填写评价|用户未填写评价)[。！!.、\s]*$'
)
SPEC_TAIL_RE = re.compile(r'\s*\d+(?:\.\d+)?\s*(?:kg|g|ml|l|克|千克|公斤|毫升|升)(?:\s*[/*×xX][^\s]*)?$', re.I)
AMOUNT_RE = re.compile(r'\d+(?:\.\d+)?\s*(?:kg|g|ml|l|克|千克|公斤|毫升|升)(?![a-z])', re.I)
UNEASY_RE = re.compile(r'刺痛|刺激|疼|泛红|发红|红肿|爆痘|长痘|闷痘|过敏|起疹|发痒|拉肚子|变质|异味|发霉')
NEGATED_UNEASY_RE = re.compile(r'(?:没有?|不会?|无|未)[^，。；！\n]{0,16}')
COMPARISON_HOST_RE = re.compile(r'(?:^|\.)(jd|tmall|taobao|1688|douyin)\.com$', re.I)
OFFICIAL_EVIDENCE_HOST_RE = re.compile(r'(?:^|\.)(nmpa\.gov\.cn|samr\.gov\.cn|gov\.cn|filtalgo\.com)$', re.I)
MUNICIPALITIES = frozenset({'北京市', '上海市', '天津市', '重庆市', '北京', '上海', '天津', '重庆'})
RECONCILIATION_RE = re.compile(r'checkout_reconciliation_required|checkout_projection_reconciliation_required', re.I)

NINETY_DAYS_S = 90 * 86400
SERVICE_CACHE_TTL_S = 86400
SERVICE_CACHE_MAX = 200
ORDER_PAY_CACHE_MAX = 50
REGION_CACHE_TTL_S = 1800
PREVIEW_LOCK_TTL_S = 1800
PREVIEW_LOCK_MAX = 200
ENRICH_TIMEOUT_S = 3.5

CS_RELATIONS = ('customer_service', 'customerService', 'customer-service')
CS_CONTAINERS = ('buyer_link_targets', 'buyer_links', 'selected_buyer_links')
CS_DIRECT_KEYS = ('customer_service_url', 'customerServiceUrl')
CS_CHANNELS = ('pc_web', 'mobile_h5')


class ActionValidationError(ValueError):
    """Validation or precondition error returned as `{ok: False}`."""

    def __init__(self, code: str, message: str, *, details: Any = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details
        self.retryable = retryable


def _as_dict(val: Any) -> dict[str, Any] | None:
    return val if isinstance(val, dict) else None


def _clean(val: Any) -> str:
    if isinstance(val, str):
        return re.sub(r'[\s\x00-\x1f\x7f]+', ' ', val).strip()
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return str(val)
    return ''


def _first(*vals: Any) -> str:
    for v in vals:
        t = _clean(v)
        if t:
            return t
    return ''


def _pick(body: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for k in keys:
        if k in body and body[k] is not None:
            return body[k]
    return default


def _to_float(*vals: Any) -> float | None:
    for v in vals:
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            s = v.strip().lstrip('¥￥').strip()
            if s:
                try:
                    return float(s)
                except ValueError:
                    pass
    return None


def _to_int(*vals: Any) -> int | None:
    n = _to_float(*vals)
    return int(round(n)) if n is not None and float(n).is_integer() else None


def _to_bool(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        low = v.strip().lower()
        if low in ('true', '1', 'yes'):
            return True
        if low in ('false', '0', 'no'):
            return False
    return None


def _yuan_to_cents(v: Any) -> int | None:
    n = _to_float(v)
    return int(round(n * 100)) if n is not None and n >= 0 else None


def _fmt_cents(c: int | None) -> str | None:
    return None if c is None else '¥%.2f' % (c / 100.0)


def _fmt_yuan(v: Any) -> str | None:
    return _fmt_cents(_yuan_to_cents(v))


def _safe_https(v: Any, max_len: int = 2048) -> str:
    if not isinstance(v, str):
        return ''
    s = v.strip()
    if not s or len(s) > max_len or any(ord(c) <= 32 or ord(c) == 127 for c in s):
        return ''
    try:
        p = urlsplit(s)
        p.port
    except ValueError:
        return ''
    return s if p.scheme == 'https' and p.hostname and not p.username and not p.password else ''


def _safe_img(v: Any) -> str:
    u = _safe_https(v)
    return env_origin.normalize_alicdn_image(u) if u else ''


def _safe_imgs(vals: Any, limit: int = 40) -> list[str]:
    if not isinstance(vals, list):
        return []
    out, seen = [], set()
    for x in vals:
        u = _safe_img(x)
        if u and u not in seen:
            seen.add(u)
            out.append(u)
            if len(out) >= limit:
                break
    return out


def _sanitize_comp_url(href: Any) -> str | None:
    raw = _safe_https(href)
    if not raw:
        return None
    try:
        p = urlsplit(raw)
        if p.port is not None:
            return None
    except ValueError:
        return None
    host = (p.hostname or '').lower()
    if not COMPARISON_HOST_RE.search(host):
        return None
    kept = ['%s=%s' % (k, v) for k, v in parse_qsl(p.query) if k in ('id', 'skuId') and v.isdigit()]
    return 'https://%s%s%s' % (host, p.path, ('?' + '&'.join(kept)) if kept else '')


def _is_official_evidence_url(href: str) -> bool:
    if not href:
        return False
    try:
        p = urlsplit(href)
        return p.port is None and bool(OFFICIAL_EVIDENCE_HOST_RE.search((p.hostname or '').lower()))
    except ValueError:
        return False


def mask_phone(mobile: Any) -> str:
    raw = _clean(mobile)
    if not raw or '*' in raw:
        return raw
    digits = re.sub(r'\D+', '', raw)
    if len(digits) == 11:
        return digits[:3] + '****' + digits[7:]
    return digits[:3] + '****' + digits[-4:] if len(digits) >= 7 else raw


def format_region_display(region_path: Any) -> str:
    parts = [p for p in re.split(r'[\s,，/]+', _clean(region_path)) if p]
    if len(parts) >= 2 and parts[0] in MUNICIPALITIES and parts[1].rstrip('市') == parts[0].rstrip('市'):
        parts = [parts[0]] + parts[2:]
    return ' '.join(parts)


def plain_title(title: Any, specs: Any = None) -> str:
    full = _clean(title)
    if not full:
        return ''
    if isinstance(specs, dict):
        sv = [_clean(v) for v in specs.values()]
    elif isinstance(specs, (list, tuple)):
        sv = [_clean(v) for v in specs]
    elif isinstance(specs, str):
        sv = [_clean(specs)]
    else:
        sv = []
    sv = [v for v in sv if v and v != '默认']
    stripped = full
    for suf in ([' '.join(sv)] if len(sv) > 1 else []) + sv:
        if suf and stripped.endswith(suf):
            stripped = stripped[:-len(suf)].strip()
    return SPEC_TAIL_RE.sub('', stripped).strip() or full


def _bare(v: Any) -> str:
    return re.sub(r'[\s\-_/·，,。.、（）()\[\]【】]+', '', _clean(v)[:200]).lower()


def _metric(v: Any) -> str:
    t = _bare(v)
    for a, b in (('千克', 'kg'), ('公斤', 'kg'), ('毫升', 'ml'), ('克', 'g'), ('升', 'l')):
        t = t.replace(a, b)
    return t


def _spec_amount(v: Any) -> str:
    m = AMOUNT_RE.search(_clean(v))
    return _metric(m.group(0)) if m else ''


def is_uneasy(text: Any) -> bool:
    c = _clean(text)
    return bool(c and UNEASY_RE.search(NEGATED_UNEASY_RE.sub('', c)))


def _parse_ts(val: Any) -> float | None:
    t = _clean(val)
    if not t:
        return None
    try:
        dt = datetime.fromisoformat(t.replace('Z', '+00:00'))
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).timestamp()
    except ValueError:
        pass
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y/%m/%d %H:%M:%S', '%Y-%m-%d', '%Y/%m/%d'):
        try:
            return datetime.strptime(t[:19], fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            pass
    return None


def make_idempotency_key(conv_hash: str, op: str, target: str, client_req_id: str | None = None) -> str:
    nonce = _clean(client_req_id) or ('nonce:' + secrets.token_hex(12))
    return hashlib.sha256(('%s|%s|%s|%s' % (conv_hash, op, target, nonce)).encode('utf-8')).hexdigest()


def _stable_uuid(ns: str, conv_hash: str, req_id: str | None = None) -> str:
    nonce = _clean(req_id) or ('nonce:' + secrets.token_hex(12))
    d = hashlib.sha256(('%s|%s|%s' % (ns, conv_hash, nonce)).encode('utf-8')).hexdigest()
    return '%s-%s-4%s-a%s-%s' % (d[:8], d[8:12], d[13:16], d[17:20], d[20:32])


def customer_service_url_from(value: Any, mobile_origin: str, depth: int = 0) -> str:
    if value is None or depth > 5:
        return ''
    if isinstance(value, list):
        for item in value:
            hit = customer_service_url_from(item, mobile_origin, depth + 1)
            if hit:
                return hit
        return ''
    if not isinstance(value, dict):
        return ''

    def safe(cand: Any) -> str:
        u = _safe_https(cand)
        return env_origin.rewrite_to_active_mall_origin(u, mobile_origin) if u else ''

    def rel_url(entry: Any) -> str:
        if isinstance(entry, str):
            return safe(entry)
        d = _as_dict(entry)
        if not d:
            return ''
        chs = _as_dict(d.get('channels'))
        if not chs:
            return safe(d.get('url'))
        pref = d.get('default_channel') if isinstance(d.get('default_channel'), str) else ''
        order = list(CS_CHANNELS) if pref in CS_CHANNELS else [pref, *CS_CHANNELS]
        for ch in order:
            ce = _as_dict(chs.get(ch)) if ch else None
            u = safe(ce.get('url')) if ce else ''
            if u:
                return u
        return ''

    for k in CS_DIRECT_KEYS:
        hit = safe(value.get(k))
        if hit:
            return hit
    for ck in CS_CONTAINERS:
        cont = _as_dict(value.get(ck))
        if cont:
            for rel in CS_RELATIONS:
                hit = rel_url(cont.get(rel))
                if hit:
                    return hit
    for child in value.values():
        if isinstance(child, (dict, list)):
            hit = customer_service_url_from(child, mobile_origin, depth + 1)
            if hit:
                return hit
    return ''


class ServiceCache:
    """Persistent 24h TTL, 200-entry LRU customer-service URL cache (`service-cache.json`)."""

    def __init__(self, state_dir: str | Path, gateway_origin: str, *, ttl_seconds: float = SERVICE_CACHE_TTL_S,
                 max_entries: int = SERVICE_CACHE_MAX, now: Callable[[], float] | None = None) -> None:
        self.gateway_origin = gateway_origin
        self.ttl_seconds = float(ttl_seconds)
        self.max_entries = max(1, int(max_entries))
        self._now = now or time.time
        self._store = member_auth.LockedJsonFile(state_dir, 'service-cache.json', 'service-cache.lock')

    def _entries(self) -> dict[str, dict[str, Any]]:
        data = self._store.read_unlocked()
        if not isinstance(data, dict):
            return {}
        if data.get('gateway_origin') and data.get('gateway_origin') != self.gateway_origin:
            return {}
        return dict(data['entries']) if isinstance(data.get('entries'), dict) else {}

    def get(self, key: str) -> dict[str, Any] | None:
        if not key:
            return None
        now = self._now()
        with self._store.locked():
            entries = self._entries()
            e = entries.get(key)
            if not isinstance(e, dict) or not isinstance(e.get('url'), str) or not e['url']:
                return None
            if not isinstance(e.get('expires_at'), (int, float)) or e['expires_at'] <= now:
                return None
            e['accessed_at'] = now
            self._store.write_unlocked({'gateway_origin': self.gateway_origin, 'entries': entries})
            return {'url': e['url'], 'source': str(e.get('source') or 'cache')}

    def put(self, key: str, url: str, *, source: str = 'cache') -> None:
        if not key or not url:
            return
        now = self._now()
        with self._store.locked():
            entries = {k: v for k, v in self._entries().items()
                       if isinstance(v, dict) and isinstance(v.get('expires_at'), (int, float)) and v['expires_at'] > now}
            entries[key] = {'url': url, 'source': source, 'expires_at': now + self.ttl_seconds, 'accessed_at': now}
            if len(entries) > self.max_entries:
                for dk, _ in sorted(entries.items(), key=lambda kv: float(kv[1].get('accessed_at') or 0))[:len(entries) - self.max_entries]:
                    del entries[dk]
            self._store.write_unlocked({'gateway_origin': self.gateway_origin, 'entries': entries})

    def clear(self) -> None:
        self._store.clear()


class OrderPayCache:
    """Atomic persistent local pay-entry cache keyed by (gateway_origin, order_sn).

    Stores ONLY non-secret payment navigation metadata (order_sn, checkout_session_id,
    payment_url, total_cents, detour, updated_at), capped to the most recent 50 entries
    per gateway_origin so prod and pre never collide or cross-leak.
    """

    def __init__(self, state_dir: str | Path, gateway_origin: str, *,
                 max_entries: int = ORDER_PAY_CACHE_MAX, now: Callable[[], float] | None = None) -> None:
        self._store = member_auth.LockedJsonFile(Path(state_dir), 'order-pay-cache.json', 'order-pay-cache.lock')
        self.gateway_origin = gateway_origin.rstrip('/')
        self.max_entries = max_entries
        self._now = now or time.time

    def _read_buckets_unlocked(self) -> dict[str, dict[str, Any]]:
        raw = self._store.read_unlocked()
        if not isinstance(raw, dict):
            return {}
        buckets = raw.get('by_origin')
        if not isinstance(buckets, dict):
            return {}
        return {str(k): dict(v) for k, v in buckets.items() if isinstance(k, str) and isinstance(v, dict)}

    def get(self, order_sn: str) -> dict[str, Any]:
        osn = _clean(order_sn)
        if not osn:
            return {}
        with self._store.locked():
            bucket = self._read_buckets_unlocked().get(self.gateway_origin)
            entry = bucket.get(osn) if isinstance(bucket, dict) else None
            return dict(entry) if isinstance(entry, dict) else {}

    def put(
        self,
        order_sn: str,
        *,
        checkout_session_id: str | None = None,
        payment_url: str | None = None,
        total_cents: int | None = None,
        detour: bool = False,
    ) -> None:
        osn = _clean(order_sn)
        cs = _clean(checkout_session_id) or None
        url = _safe_https(payment_url) or None
        if not osn or (not cs and not url):
            return
        now = self._now()
        with self._store.locked():
            buckets = self._read_buckets_unlocked()
            entries = dict(buckets.get(self.gateway_origin) or {})
            prev = entries.get(osn) if isinstance(entries.get(osn), dict) else {}
            entries[osn] = {
                'order_sn': osn,
                'checkout_session_id': cs or (_clean(prev.get('checkout_session_id')) or None),
                'payment_url': url or (_safe_https(prev.get('payment_url')) or None),
                'total_cents': total_cents if isinstance(total_cents, int) and not isinstance(total_cents, bool) else prev.get('total_cents'),
                'detour': bool(detour),
                'updated_at': now,
            }
            if len(entries) > self.max_entries:
                for dk, _ in sorted(entries.items(), key=lambda kv: float((kv[1] or {}).get('updated_at') or 0))[:len(entries) - self.max_entries]:
                    del entries[dk]
            buckets[self.gateway_origin] = entries
            self._store.write_unlocked({'by_origin': buckets})

    def delete(self, order_sn: str) -> None:
        osn = _clean(order_sn)
        if not osn:
            return
        with self._store.locked():
            buckets = self._read_buckets_unlocked()
            entries = buckets.get(self.gateway_origin)
            if isinstance(entries, dict) and osn in entries:
                del entries[osn]
                buckets[self.gateway_origin] = entries
                self._store.write_unlocked({'by_origin': buckets})

    def clear(self) -> None:
        with self._store.locked():
            buckets = self._read_buckets_unlocked()
            if self.gateway_origin in buckets:
                del buckets[self.gateway_origin]
                if buckets:
                    self._store.write_unlocked({'by_origin': buckets})
                else:
                    self._store.write_unlocked({'by_origin': {}})


def _decode_region_selector(payload: Any) -> list[dict[str, str]]:
    root = _as_dict(payload)
    if not root:
        return []
    if isinstance(root.get('value'), dict):
        root = root['value']
    if root.get('schema') != 'filtmall.region-selector/v1' or root.get('encoding') != 'gzip+base64':
        return []
    b64 = root.get('data')
    if not isinstance(b64, str) or not b64 or len(b64) > 1_800_000:
        return []
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(b64, validate=True))) as gz:
            raw = gz.read(10 * 1024 * 1024 + 1)
        if len(raw) > 10 * 1024 * 1024:
            return []
        parsed = json.loads(raw.decode('utf-8'))
    except (ValueError, OSError, EOFError, zlib.error):
        return []
    if not isinstance(parsed, list) or len(parsed) > 200_000:
        return []
    rows = []
    for item in parsed:
        if isinstance(item, list) and len(item) >= 4:
            rid, pid, name, lvl = str(item[0]), str(item[1]), str(item[2]), str(item[3])
        elif isinstance(item, dict):
            rid = str(item.get('id') or '')
            pid = str(item.get('parent_id') if item.get('parent_id') is not None else item.get('parentId') or '')
            name, lvl = str(item.get('name') or ''), str(item.get('level') or '')
        else:
            continue
        if rid and pid and name:
            rows.append({'id': rid, 'parent_id': pid, 'name': name, 'level': lvl})
    return rows


def _load_regions_file(path: Path | None) -> list[dict[str, str]]:
    if not path or not Path(path).is_file():
        return []
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return []
    nodes = data.get('nodes') if isinstance(data, dict) else None
    if not isinstance(nodes, list):
        return []
    return [{'id': str(n['id']).strip(), 'parent_id': str(n['parent_id']).strip(),
             'name': str(n['name']).strip(), 'level': str(n.get('level') or '').strip()}
            for n in nodes if isinstance(n, dict) and n.get('id') and n.get('parent_id') and n.get('name')]


def _children_of(rows: list[dict[str, str]], parent_id: str = '0') -> list[dict[str, str]]:
    pid = str(parent_id or '0')
    return sorted([r for r in rows if r['parent_id'] == pid], key=lambda r: r['name'])


def _resolve_region(rows: list[dict[str, str]], region_text: str) -> dict[str, Any] | None:
    names = [n for n in re.split(r'[\s,，/]+', _clean(region_text)) if n]
    if not names or not rows:
        return None
    parent, ids, matched, idx = '0', [], [], 0
    while idx < len(names) and len(ids) < 4:
        name = names[idx]
        cands = [r for r in rows if r['parent_id'] == parent]
        hit = next((r for r in cands if r['name'] == name), None) or next(
            (r for r in cands if name in r['name'] or r['name'] in name), None
        )
        if hit is None and len(ids) == 1 and len(cands) == 1 and matched[0] in MUNICIPALITIES:
            hit = cands[0]
            ids.append(hit['id']); matched.append(hit['name']); parent = hit['id']
            continue
        if hit is None:
            break
        ids.append(hit['id']); matched.append(hit['name']); parent = hit['id']; idx += 1
    if len(ids) < 3:
        return None
    return {'ids': ids, 'names': matched, 'region_path': ','.join(matched), 'region_id_path': ','.join(ids)}


def _rank_streets(streets: list[dict[str, str]], hint: str) -> list[dict[str, str]]:
    def lcs(a: str, b: str) -> int:
        best = 0
        for s in range(len(a)):
            e = s + best + 1
            while e <= len(a) and a[s:e] in b:
                best = e - s; e += 1
        return best
    scored = [(r, lcs(r['name'], hint or '')) for r in streets]
    pool = [p for p in scored if p[1] >= 2] or scored
    pool.sort(key=lambda p: (-p[1], p[0]['name']))
    return [{'id': r['id'], 'name': r['name']} for r, _ in pool[:50]]


def _normalize_spu(raw: Any) -> dict[str, Any] | None:
    src = _as_dict(raw)
    if not src:
        return None
    if isinstance(src.get('spu'), dict):
        src = src['spu']
    elif isinstance(src.get('data'), dict) and ('skus' in src['data'] or 'goods_id' in src['data']):
        src = src['data']

    scope_raw = _first(src.get('shipping_scope'), src.get('shippingScope')).upper()
    scope = scope_raw if scope_raw in SHIPPING_SCOPE_META else 'UNKNOWN'
    label, default_free = SHIPPING_SCOPE_META[scope]
    raw_free = src.get('free_shipping') if 'free_shipping' in src else src.get('freeShipping')
    free_shipping = raw_free if isinstance(raw_free, bool) else default_free

    skus, axes_order, axes_vals = [], [], {}
    for entry in src.get('skus') if isinstance(src.get('skus'), list) else []:
        it = _as_dict(entry)
        if not it:
            continue
        sid = _first(it.get('sku_id'), it.get('skuId'), it.get('id'))
        if not sid:
            continue
        price = _to_float(it.get('price'))
        pc = _yuan_to_cents(price)
        qf = _to_float(it.get('quantity') if 'quantity' in it else it.get('stock'))
        qty = max(0, int(qf)) if qf is not None else None
        specs = {}
        for k, v in (_as_dict(it.get('specs')) or {}).items():
            if k == 'images':
                continue
            val = _clean(v)
            if val:
                specs[str(k)] = val
                axes_vals.setdefault(str(k), [])
                if str(k) not in axes_order:
                    axes_order.append(str(k))
                if val not in axes_vals[str(k)]:
                    axes_vals[str(k)].append(val)
        skus.append({
            'sku_id': sid, 'goods_name': _first(it.get('goods_name'), it.get('goodsName'), it.get('title')),
            'price': price, 'price_cents': pc, 'price_text': _fmt_cents(pc),
            'quantity': qty, 'in_stock': qty is None or qty > 0, 'specs': specs, 'image': _safe_img(it.get('image')),
        })

    gid = _first(src.get('goods_id'), src.get('goodsId'))
    if not gid and not skus:
        return None
    return {
        'goods_id': gid, 'goods_name': _first(src.get('goods_name'), src.get('goodsName'), skus[0]['goods_name'] if skus else ''),
        'goods_type': _first(src.get('goods_type'), src.get('goodsType')),
        'brand_id': _first(src.get('brand_id'), src.get('brandId')),
        'store_id': _first(src.get('store_id'), src.get('storeId')),
        'store_name': _first(src.get('store_name'), src.get('storeName')),
        'gallery_images': _safe_imgs(src.get('gallery_images') if 'gallery_images' in src else src.get('galleryImages'), 20),
        'detail_images': _safe_imgs(src.get('detail_images') if 'detail_images' in src else src.get('detailImages'), 40),
        'free_shipping': free_shipping, 'shipping_scope': scope, 'shipping_label': label,
        'skus': skus, 'spec_axes': [{'name': n, 'values': axes_vals[n]} for n in axes_order],
    }


def _detail_rows(val: Any) -> list[dict[str, Any]]:
    root = _as_dict(val)
    if not root:
        return []
    data = _as_dict(root.get('data'))
    for cand in (root.get('products'), root.get('items'), root.get('skus'),
                 data.get('products') if data else None, data.get('items') if data else None, data.get('skus') if data else None):
        if isinstance(cand, list):
            return [r for r in cand if isinstance(r, dict)]
    return []


def _extract_params(src: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    raw_params = src.get('params')
    if isinstance(raw_params, list):
        for e in raw_params:
            it = _as_dict(e)
            if not it:
                continue
            name = _first(it.get('name'), it.get('label'), it.get('key'))
            if not name or name in NOISE_PARAM_KEYS or name.lower() in NOISE_PARAM_KEYS:
                continue
            rv = it.get('values')
            vals = [_clean(x) for x in rv if _clean(x)] if isinstance(rv, list) else ([_clean(it.get('value'))] if _clean(it.get('value')) else [])
            if vals:
                rows.append({'name': name, 'values': vals, 'value': '、'.join(vals)})
            if len(rows) >= 40:
                break
        return rows
    attrs = _as_dict(src.get('spu_attributes')) or _as_dict(src.get('attributes')) or {}
    for k, rv in attrs.items():
        name = _clean(k)
        if not name or name in NOISE_PARAM_KEYS or name.lower() in NOISE_PARAM_KEYS:
            continue
        vals = [_clean(x) for x in rv if _clean(x)] if isinstance(rv, list) else ([_clean(rv)] if _clean(rv) else [])
        if vals:
            rows.append({'name': name, 'values': vals, 'value': '、'.join(vals)})
        if len(rows) >= 40:
            break
    return rows


def _normalize_comparisons(raw_samples: Any, price_adv: dict[str, Any] | None, cur_price: float | None, now_ts: float) -> list[dict[str, Any]]:
    samples, disclaimer = [], ''
    if isinstance(raw_samples, list) and raw_samples:
        samples = [s for s in raw_samples if isinstance(s, dict)]
    elif isinstance(price_adv, dict):
        if price_adv.get('status') and price_adv.get('status') != 'available':
            return []
        disclaimer = _clean(price_adv.get('disclaimer'))
        if cur_price is None:
            cur_price = _to_float(price_adv.get('current_landed_price'), price_adv.get('current_price'))
        rl = price_adv.get('samples')
        samples = [s for s in rl if isinstance(s, dict)] if isinstance(rl, list) else ([price_adv] if price_adv.get('comparison_price') is not None else [])

    disc_same = bool(disclaimer and '同款同规格' in disclaimer)
    out = []
    for item in samples:
        plat = _first(item.get('platform_name'), item.get('platform'))
        comp = _to_float(item.get('comparison_price'), item.get('price'))
        if not plat or comp is None or comp <= 0:
            continue
        if cur_price is not None and cur_price > 0 and comp > cur_price * 5:
            continue
        mark = item.get('same_spec') if 'same_spec' in item else item.get('sameSpec')
        if mark is False:
            continue
        same_spec = True if mark is True else (disc_same if (mark is None and disclaimer) else (True if mark is None else bool(mark)))
        if not same_spec:
            continue

        vu_raw = _first(item.get('valid_until'), item.get('validUntil'))
        ca_raw = _first(item.get('compared_at'), item.get('collected_at'), item.get('comparedAt'))
        vu_ts = _parse_ts(vu_raw) if vu_raw else None
        ca_ts = _parse_ts(ca_raw) if ca_raw else None
        expired_valid = bool(vu_raw) and (vu_ts is None or vu_ts <= now_ts)
        expired_compared = (not ca_raw) or ca_ts is None or (now_ts - ca_ts) < 0 or (now_ts - ca_ts) > NINETY_DAYS_S
        historical = expired_valid or expired_compared

        comp_c = _yuan_to_cents(comp)
        raw_save = _to_float(item.get('saving_amount'), item.get('advantage_amount'))
        if raw_save is None and cur_price is not None and comp > cur_price:
            raw_save = comp - cur_price
        save_c = _yuan_to_cents(raw_save) if (not historical and raw_save is not None and raw_save > 0) else None
        rate = _clean(item.get('saving_rate')).rstrip('%').strip() or None

        # Never leak raw compared_at / valid_until dates to UI.
        out.append({
            'platform_name': plat, 'shop_name': _clean(item.get('shop_name')) or None,
            'comparison_price': comp, 'comparison_price_cents': comp_c, 'comparison_price_text': _fmt_cents(comp_c),
            'same_spec': True, 'historical': historical, 'expired': historical,
            'label': '历史参考' if historical else '同款同规格',
            'saving_cents': save_c, 'saving_text': _fmt_cents(save_c), 'saving_rate': None if historical else rate,
            'source_url': _sanitize_comp_url(item.get('source_url')),
        })
        if len(out) >= 8:
            break
    out.sort(key=lambda r: (r['historical'], r['comparison_price']))
    return out


def _normalize_trust(raw: Any, brand_id: str = '', fallback_brand: str = '') -> dict[str, Any] | None:
    obj = _as_dict(raw)
    if not obj:
        return None
    obj = _as_dict(obj.get('trust')) or _as_dict(obj.get('data')) or obj
    st = _as_dict(obj.get('store')) or obj
    raw_auths = obj.get('brand_authorizations') if isinstance(obj.get('brand_authorizations'), list) else (
        obj.get('brand_auths') if isinstance(obj.get('brand_auths'), list) else []
    )
    auths = []
    for e in raw_auths:
        if isinstance(e, str) and _clean(e):
            auths.append({'brand_id': '', 'brand_name': _clean(e), 'status': 'APPROVED'})
        elif isinstance(e, dict):
            bn = _first(e.get('brand_name'), e.get('brandName'))
            bid = _first(e.get('brand_id'), e.get('brandId'))
            st_code = _clean(e.get('status')).upper() or 'APPROVED'
            if bn and st_code in ('APPROVED', 'PENDING', 'REJECTED'):
                auths.append({'brand_id': bid, 'brand_name': bn, 'status': st_code})

    approved = None
    if brand_id:
        approved = next((a for a in auths if a['status'] == 'APPROVED' and a['brand_id'] == brand_id), None)
    elif fallback_brand:
        tb = _bare(fallback_brand)
        approved = next((a for a in auths if a['status'] == 'APPROVED' and _bare(a['brand_name']) == tb), None)

    sg = _as_dict(obj.get('service_guarantees')) or {}
    rstat = _first(sg.get('return_status'), obj.get('return_status')).upper()
    ret_status = rstat if rstat in ('SUPPORTED', 'NOT_APPLICABLE', 'UNKNOWN') else 'UNKNOWN'
    fins = _first(sg.get('freight_insurance'), obj.get('freight_insurance')).upper()
    freight_ins = fins if fins in ('INCLUDED', 'NONE', 'UNKNOWN') else 'UNKNOWN'
    rp = obj.get('shipping_promise') if 'shipping_promise' in obj else sg.get('shipping_promise')
    delivery = _first(rp.get('title') if isinstance(rp, dict) else rp, obj.get('delivery_promise')) or None

    store_name = _first(st.get('name'), st.get('store_name'), st.get('storeName'), obj.get('store_name'), obj.get('storeName')) or None
    merchant = _first(st.get('merchant_name'), st.get('merchantName'), obj.get('merchant_name'), obj.get('merchantName')) or None
    licensed = bool(st.get('license_verified') is True or obj.get('license_verified') is True)
    lic_mask = _first(st.get('license_number_masked'), st.get('business_license_masked'), obj.get('license_number_masked'), obj.get('business_license_masked')) or None
    ret_policy = _first(sg.get('return_policy'), obj.get('return_policy')) or None
    ship_rule = _first(sg.get('freight_responsibility'), obj.get('shipping_rule')) or None

    if not any((store_name, merchant, licensed, lic_mask, auths, ret_status != 'UNKNOWN', ret_policy, ship_rule, delivery)):
        return None
    return {
        'store_name': store_name, 'merchant_name': merchant, 'license_verified': licensed,
        'business_license_masked': lic_mask, 'brand_authorizations': auths, 'approved_brand': approved,
        'return_status': ret_status, 'return_policy': ret_policy, 'shipping_rule': ship_rule,
        'delivery_promise': delivery, 'freight_insurance': freight_ins,
    }


def _normalize_evidence(raw: Any) -> dict[str, Any] | None:
    cont = _as_dict(raw)
    if cont and isinstance(cont.get('data'), dict) and not cont.get('evidences'):
        cont = cont['data']
    items_raw = raw if isinstance(raw, list) else (
        (cont.get('regulatory_evidence') or cont.get('evidences') or cont.get('items') or []) if cont else []
    )
    top_no = _first(cont.get('record_no') if cont else '', cont.get('recordNo') if cont else '') or None
    top_orig = _first(cont.get('record_no_origin') if cont else '', cont.get('recordNoOrigin') if cont else '').upper()

    def orig_meta(code: str) -> tuple[str | None, str | None, bool]:
        if code == 'EVIDENCE':
            return 'EVIDENCE', '官方核验', True
        if code == 'MERCHANT':
            return 'MERCHANT', '商家申报', False
        return None, None, False

    items = []
    for e in items_raw if isinstance(items_raw, list) else []:
        it = _as_dict(e)
        if not it:
            continue
        pub, summ = _clean(it.get('publisher')), _clean(it.get('summary'))
        pu = _safe_https(it.get('public_url') or it.get('publicUrl'))
        off_url = pu if _is_official_evidence_url(pu) else None
        if (not pub or not summ) and not off_url:
            continue
        oc, ol, ov = orig_meta(_first(it.get('record_no_origin'), it.get('recordNoOrigin'), top_orig).upper())
        rno = _first(it.get('record_no'), it.get('recordNo'), top_no) or None
        stype = _first(it.get('source_type'), it.get('sourceType')).upper()
        items.append({
            'source_type': 'BRAND_OFFICIAL' if stype == 'BRAND_OFFICIAL' else 'REGULATORY',
            'publisher': pub or '官方监管公示', 'record_no': rno,
            'record_no_origin': oc, 'origin_label': ol, 'official_verified': ov,
            'summary': summ, 'public_url': off_url,
        })
        if len(items) >= 10:
            break
    oc, ol, ov = orig_meta(top_orig)
    if not items and not top_no:
        return None
    return {
        'record_no': top_no or (items[0]['record_no'] if items else None),
        'record_no_origin': oc or (items[0]['record_no_origin'] if items else None),
        'origin_label': ol or (items[0]['origin_label'] if items else None),
        'official_verified': ov or any(i['official_verified'] for i in items),
        'items': items,
    }


def _normalize_brand(raw: Any) -> dict[str, Any] | None:
    obj = _as_dict(raw)
    if not obj:
        return None
    for k in ('brand_profile', 'brandProfile', 'brand', 'data'):
        if isinstance(obj.get(k), dict):
            obj = obj[k]; break
    bn = _first(obj.get('brand_name'), obj.get('brandName'))
    summ = _clean(obj.get('summary')) or None
    quals = [_clean(q) for q in (obj.get('qualifications') if isinstance(obj.get('qualifications'), list) else []) if _clean(q)][:10]
    cnt = max(0, _to_int(obj.get('citation_count')) or 0)
    return {'brand_name': bn, 'summary': summ, 'qualifications': quals, 'citation_count': cnt} if (bn or summ or quals) else None


def _normalize_feedback(raw: Any, *, title: str, fb_name: str, specs: dict[str, Any], params: list[dict[str, Any]]) -> dict[str, Any] | None:
    root = _as_dict(raw)
    if not root or root.get('success') is False:
        return None
    cv = _to_int(root.get('code'))
    if root.get('code') is not None and cv is not None and cv not in (0, 200):
        return None
    page = _as_dict(root.get('result')) or _as_dict(root.get('data')) or root
    records = page.get('records') if isinstance(page.get('records'), list) else []
    if not records:
        return None

    bare_plain = _bare(fb_name)
    allowed = {n for n in (_bare(title), bare_plain) if n}
    known_parts = [title, *[str(v) for v in (specs or {}).values()]]
    for p in params or []:
        if re.search(r'净含量|规格|容量', p.get('name', '')):
            known_parts.extend(p.get('values') or [])
    known_amts = {_spec_amount(x) for x in known_parts if _spec_amount(x)}

    buyers, testers = [], []
    for rec in records:
        it = _as_dict(rec)
        if not it:
            continue
        rn = _first(it.get('goodsName'), it.get('goods_name'))
        if rn and allowed and _bare(rn) not in allowed and (not bare_plain or _bare(plain_title(rn)) != bare_plain):
            continue
        content = _clean(it.get('content'))
        if not content or SYSTEM_DEFAULT_REVIEW_RE.match(content):
            continue
        raw_spec = _first(it.get('skuSpec'), it.get('sku_spec'))
        spec = '' if re.match(r'^(?:https?:|data:)', raw_spec, re.I) else raw_spec
        day = _first(it.get('publishedAt'), it.get('published_at'))[:10]
        rtype = _first(it.get('sourceType'), it.get('source_type')).upper()
        edited = it.get('contentNature') == 'EDITED' or it.get('content_nature') == 'EDITED'
        ramt = _spec_amount(spec)
        other_spec = bool(ramt and known_amts and ramt not in known_amts)
        if rtype in ('PLATFORM_BUYER_REVIEW', 'BUYER_REVIEW'):
            buyers.append({'words': content, 'spec': spec, 'day': day,
                           'good': _clean(it.get('rating')).upper() in ('GOOD', '好评'),
                           'edited': edited, 'other_spec': other_spec})
        elif rtype in ('TESTER_FEEDBACK', 'TESTER_REVIEW'):
            testers.append({'words': content, 'spec': spec, 'day': day, 'edited': edited,
                            'other_spec': other_spec, 'uneasy': is_uneasy(content),
                            'organizer': _clean(it.get('organizer'))[:40],
                            'benefit_disclosure': _first(it.get('benefitDisclosure'), it.get('benefit_disclosure'))[:40]})

    if not buyers and not testers:
        return None
    buyers.sort(key=lambda r: r['day'], reverse=True)
    testers.sort(key=lambda r: (0 if r['uneasy'] else 1, -int(r['day'].replace('-', '')) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', r['day']) else 0))

    bt, bl = len(buyers), sum(1 for r in buyers if r['good'])
    liked_rate = round(bl * 100 / bt) if bt >= 5 else None
    return {
        'buyer_reviews': buyers[:5], 'buyer_total': bt, 'buyer_liked': bl, 'liked_rate': liked_rate,
        'tester_reviews': testers[:5], 'tester_total': len(testers),
        # DSH / card_app.txt compatibility keys
        'bought': buyers[:5], 'bought_total': bt, 'liked': bl if bt >= 5 else None, 'tried': testers[:5],
    }


def _normalize_cart(result: Any, mobile_origin: str) -> dict[str, Any] | None:
    root = _as_dict(result)
    cart = _as_dict(root.get('cart')) if root else None
    if not cart:
        return None
    lines = cart.get('LineItems')
    if lines is not None and not isinstance(lines, list):
        return None
    lines = lines if isinstance(lines, list) else []
    raw_items = [r for r in ((_as_dict(cart.get('Raw')) or {}).get('skuList') or []) if isinstance(r, dict)]

    def find_raw(sid: str) -> dict[str, Any]:
        for c in raw_items:
            sku = _as_dict(c.get('goodsSku')) or {}
            d, n = _clean(c.get('skuId')), _clean(sku.get('id'))
            if (d == sid or n == sid) and (not d or d == sid) and (not n or n == sid):
                return c
        return {}

    valid, invalid, seen = [], [], set()
    for e in lines:
        ln = _as_dict(e)
        if not ln:
            continue
        sid = _first(ln.get('SKUId'), ln.get('sku_id'), ln.get('skuId'))
        qty = _to_int(ln.get('Quantity') if 'Quantity' in ln else ln.get('quantity'))
        chk = ln.get('Checked') if 'Checked' in ln else ln.get('checked')
        if not sid or qty is None or qty < 0 or not isinstance(chk, bool):
            continue
        seen.add(sid)
        m = find_raw(sid)
        sku = _as_dict(m.get('goodsSku')) or {}
        price = _to_float(sku.get('price'), m.get('price'))
        pc = _yuan_to_cents(price) if price is not None and price > 0 else None
        is_inv = (m.get('invalid') is True or m.get('valid') is False or str(m.get('status') or '').upper() == 'INVALID'
                  or str(sku.get('marketEnable') or '').upper() in ('DOWN', 'OFF_SHELF') or qty == 0)
        thumb = _safe_img(sku.get('thumbnail') or m.get('thumbnail'))
        reason = _first(m.get('errorMessage'), m.get('invalidReason')) if is_inv else ''
        row = {
            'sku_id': sid, 'skuId': sid, 'goods_id': _first(sku.get('goodsId'), m.get('goodsId')),
            'title': _first(sku.get('goodsName'), m.get('goodsName')) or '商品',
            'spec': _first(sku.get('specName'), sku.get('skuName'), m.get('skuName')),
            'thumbnail': thumb, 'image': thumb, 'quantity': qty, 'checked': chk and not is_inv,
            'price': price if price is not None and price > 0 else None,
            'price_cents': pc, 'price_text': _fmt_cents(pc),
            'invalid': is_inv, 'invalid_reason': reason, 'reason': reason,
        }
        (invalid if is_inv else valid).append(row)

    for c in raw_items:
        sku = _as_dict(c.get('goodsSku')) or {}
        sid = _first(c.get('skuId'), sku.get('id'))
        if not sid or sid in seen:
            continue
        if c.get('invalid') is True or c.get('valid') is False or str(sku.get('marketEnable') or '').upper() == 'DOWN':
            price = _to_float(sku.get('price'), c.get('price'))
            pc = _yuan_to_cents(price) if price is not None and price > 0 else None
            thumb = _safe_img(sku.get('thumbnail') or c.get('thumbnail'))
            reason = _first(c.get('errorMessage'), c.get('invalidReason')) or '商品已失效'
            invalid.append({
                'sku_id': sid, 'skuId': sid, 'goods_id': _first(sku.get('goodsId'), c.get('goodsId')),
                'title': _first(sku.get('goodsName'), c.get('goodsName')) or '商品',
                'spec': _first(sku.get('specName'), sku.get('skuName'), c.get('skuName')),
                'thumbnail': thumb, 'image': thumb, 'quantity': max(0, _to_int(c.get('num'), c.get('quantity')) or 0),
                'checked': False, 'price': price if price is not None and price > 0 else None,
                'price_cents': pc, 'price_text': _fmt_cents(pc),
                'invalid': True, 'invalid_reason': reason, 'reason': reason,
            })

    if lines and not valid and not invalid:
        return None
    chosen = [i for i in valid if i['checked']]
    total_c = sum(i['price_cents'] * i['quantity'] for i in chosen) if all(i['price_cents'] is not None for i in chosen) else None
    raw_url = _safe_https((_as_dict(root.get('buyer_links')) or {}).get('cart'))
    return {
        'items': valid, 'invalid_items': invalid,
        'selected_count': sum(i['quantity'] for i in chosen), 'selected_line_count': len(chosen),
        'total_count': sum(i['quantity'] for i in valid),
        'total_cents': total_c, 'total_text': _fmt_cents(total_c),
        'cart_url': env_origin.rewrite_to_active_mall_origin(raw_url, mobile_origin) if raw_url else '',
    }


def _norm_addr_raw(val: Any) -> dict[str, Any] | None:
    a = _as_dict(val)
    if not a:
        return None
    aid = _first(a.get('addressId'), a.get('address_id'), a.get('id'))
    if not aid:
        return None
    return {
        'address_id': aid,
        'name': _first(a.get('name'), a.get('recipient_name'), a.get('recipientName'), a.get('consigneeName')),
        'mobile_raw': _first(a.get('mobile'), a.get('mobile_display'), a.get('phone'), a.get('consigneeMobile')),
        'region_path': _first(a.get('region'), a.get('region_path'), a.get('regionPath'), a.get('consigneeAddressPath')),
        'region_id_path': _first(a.get('regionIdPath'), a.get('region_id_path'), a.get('regionIds'), a.get('consigneeAddressIdPath')),
        'detail': _first(a.get('detail'), a.get('consigneeDetail'), a.get('address')),
        'is_default': bool(a.get('default') is True or a.get('is_default') is True or a.get('isDefault') is True),
    }


def _pub_addr(raw: dict[str, Any]) -> dict[str, Any]:
    masked = mask_phone(raw['mobile_raw'])
    return {
        'address_id': raw['address_id'], 'name': raw['name'], 'mobile': masked, 'mobile_display': masked,
        'region_path': raw['region_path'], 'region_display': format_region_display(raw['region_path']),
        'region_id_path': raw['region_id_path'], 'detail': raw['detail'], 'is_default': raw['is_default'],
    }


def _preview_items(preview: dict[str, Any]) -> list[dict[str, Any]]:
    rows = ((_as_dict((_as_dict(preview.get('cart')) or {}).get('Raw')) or {}).get('skuList')) or []
    out = []
    for e in rows if isinstance(rows, list) else []:
        r = _as_dict(e)
        if not r or r.get('checked') is not True:
            continue
        sku = _as_dict(r.get('goodsSku')) or {}
        pc = _yuan_to_cents(_to_float(sku.get('price'), r.get('price')))
        out.append({
            'sku_id': _first(sku.get('id'), r.get('skuId')),
            'title': _first(sku.get('goodsName'), r.get('goodsName')) or '商品',
            'spec': _first(sku.get('specName'), sku.get('skuName'), r.get('skuName')),
            'quantity': max(1, _to_int(r.get('quantity'), r.get('num')) or 1),
            'price_cents': pc, 'price': _fmt_cents(pc),
            'thumbnail': _safe_img(sku.get('thumbnail') or sku.get('goodsImage') or sku.get('image') or sku.get('picUrl') or r.get('thumbnail') or r.get('image')),
        })
    return out


def _session_items(session: dict[str, Any]) -> list[dict[str, Any]]:
    rows = session.get('line_items') if isinstance(session.get('line_items'), list) else []
    out = []
    for e in rows:
        r = _as_dict(e)
        if not r:
            continue
        uc = _to_int(r.get('price'), r.get('unit_price'), r.get('unitPrice'))
        out.append({
            'sku_id': _first(r.get('sku_id'), r.get('skuId')),
            'title': _first(r.get('name'), r.get('goodsName'), r.get('title')) or '商品',
            'spec': _first(r.get('spec'), r.get('skuName'), r.get('specification')),
            'quantity': max(1, _to_int(r.get('quantity'), r.get('num')) or 1),
            'price_cents': uc, 'price': _fmt_cents(uc),
            'thumbnail': _safe_img(r.get('thumbnail') or r.get('image')),
        })
    return out


def _generic_items(items: list[dict[str, Any]]) -> bool:
    return not items or all(not i.get('title') or i.get('title') == '商品' for i in items)


def normalize_checkout(result: Any, *, mode: str, active_mobile_origin: str) -> dict[str, Any]:
    root = _as_dict(result) or {}
    session, preview = _as_dict(root.get('checkout_session')), _as_dict(root.get('checkout'))
    is_prev = mode == 'preview'
    src = (preview or {}) if is_prev else (session or {})
    totals = _as_dict(src.get('prices') if is_prev else src.get('totals')) or {}
    payment, links = _as_dict(root.get('payment_action')) or {}, _as_dict(root.get('buyer_links')) or {}

    if is_prev:
        gc, dc, sc, tc = _yuan_to_cents(totals.get('goods_price')), _yuan_to_cents(totals.get('discount_price')), _yuan_to_cents(totals.get('freight_price')), _yuan_to_cents(totals.get('flow_price'))
        items = _preview_items(src)
    else:
        gc, dc, sc, tc = _to_int(totals.get('subtotal')), _to_int(totals.get('discount')), _to_int(totals.get('shipping')), _to_int(totals.get('amount'), totals.get('total'))
        items = _session_items(src)

    raw_pay = _safe_https(_first(root.get('payment_url'), payment.get('payment_url'), links.get('payment')))
    pay_url = env_origin.pay_page(raw_pay, active_mobile_origin) if raw_pay else None
    return {
        'mode': mode,
        'checkout_session_id': _first(session.get('id') if session else '', src.get('id'), root.get('checkout_id')) or None,
        'amounts': {'goods_cents': gc, 'discount_cents': dc, 'shipping_cents': sc, 'total_cents': tc,
                    'goods': _fmt_cents(gc), 'discount': _fmt_cents(dc), 'shipping': _fmt_cents(sc), 'total': _fmt_cents(tc)},
        'goods_cents': gc, 'discount_cents': dc, 'shipping_cents': sc, 'total_cents': tc,
        'items': items, 'payment_url': pay_url, 'pay_url': pay_url,
        'order_sn': _first(
            payment.get('order_sn'), payment.get('orderSn'),
            root.get('order_sn'), root.get('orderSn'),
            src.get('order_sn'), src.get('orderSn'),
        ) or None,
        'checkout_status': _first(src.get('status'), root.get('status')) or None,
        'payment_status': _first(payment.get('status'), root.get('payment_status')) or 'unpaid',
    }


def merge_checkout(base: dict[str, Any] | None, incoming: dict[str, Any] | None) -> dict[str, Any]:
    prev, nxt = dict(base or {}), dict(incoming or {})
    pa, na = _as_dict(prev.get('amounts')) or {}, _as_dict(nxt.get('amounts')) or {}
    pi = prev.get('items') if isinstance(prev.get('items'), list) else []
    ni = nxt.get('items') if isinstance(nxt.get('items'), list) else []
    items = ni if not _generic_items(ni) else (pi if not _generic_items(pi) else (ni or pi))
    gc = na['goods_cents'] if na.get('goods_cents') is not None else pa.get('goods_cents')
    dc = na['discount_cents'] if na.get('discount_cents') is not None else pa.get('discount_cents')
    sc = na['shipping_cents'] if na.get('shipping_cents') is not None else pa.get('shipping_cents')
    tc = na['total_cents'] if na.get('total_cents') is not None else pa.get('total_cents')
    pay_url = nxt.get('payment_url') or prev.get('payment_url')
    merged = {**prev, **nxt}
    merged.update({
        'checkout_session_id': nxt.get('checkout_session_id') or prev.get('checkout_session_id'),
        'order_sn': nxt.get('order_sn') or prev.get('order_sn'),
        'payment_url': pay_url, 'pay_url': pay_url,
        'checkout_status': nxt.get('checkout_status') or prev.get('checkout_status'),
        'payment_status': nxt.get('payment_status') or prev.get('payment_status') or 'unpaid',
        'amounts': {'goods_cents': gc, 'discount_cents': dc, 'shipping_cents': sc, 'total_cents': tc,
                    'goods': _fmt_cents(gc), 'discount': _fmt_cents(dc), 'shipping': _fmt_cents(sc), 'total': _fmt_cents(tc)},
        'goods_cents': gc, 'discount_cents': dc, 'shipping_cents': sc, 'total_cents': tc,
        'items': items,
    })
    return merged


def _payment_status_of(result: Any) -> dict[str, str]:
    r = _as_dict(result) or {}
    o, p, s = _as_dict(r.get('order')) or {}, _as_dict(r.get('payment_status')) or _as_dict(r.get('paymentStatus')) or {}, _as_dict(r.get('checkout_session')) or _as_dict(r.get('checkoutSession')) or {}
    raw = _first(p.get('status'), p.get('payment_status'), s.get('payment_status'), r.get('payment_status'), r.get('pay_status'), r.get('payStatus'),
                 o.get('payment_status'), o.get('pay_status'), o.get('payStatus'), o.get('order_status'), o.get('orderStatus'), r.get('order_status'), r.get('orderStatus'), r.get('status'))
    up = raw.upper()
    st = 'paid' if (p.get('paid') is True or up in ('PAID', 'SUCCESS', 'COMPLETED', 'TRADE_SUCCESS')) else (
        'closed' if up in ('CANCEL', 'CANCELLED', 'CLOSED', 'FAILED', 'REFUNDED') else ('unpaid' if raw else 'unknown')
    )
    return {'status': st, 'raw_status': raw}


def _normalize_order(val: Any, mobile_origin: str) -> dict[str, Any] | None:
    o = _as_dict(val)
    if not o:
        return None
    sn = _first(o.get('sn'), o.get('orderSn'), o.get('order_sn'), o.get('id'))
    raw_st = _first(o.get('orderStatus'), o.get('order_status'), o.get('status'))
    raw_items = o.get('orderItems') if isinstance(o.get('orderItems'), list) else (o.get('items') if isinstance(o.get('items'), list) else [])
    items = []
    for e in raw_items:
        it = _as_dict(e)
        if not it:
            continue
        pc = _yuan_to_cents(_to_float(it.get('price'), it.get('salePrice'), it.get('unitPrice'), it.get('goodsPrice')))
        items.append({
            'title': _first(it.get('name'), it.get('goodsName'), it.get('title')) or '商品',
            'spec': _first(it.get('skuName'), it.get('specification')),
            'quantity': max(1, _to_int(it.get('num'), it.get('quantity')) or 1),
            'image': _safe_img(it.get('thumbnail') or it.get('image') or it.get('goodsImage') or it.get('goodsImageUrl') or it.get('picUrl') or it.get('skuImage')),
            'price': _fmt_cents(pc), 'price_cents': pc,
            'order_item_sn': _first(it.get('orderItemSn'), it.get('order_item_sn'), it.get('itemSn')),
            'goods_id': _first(it.get('goodsId'), it.get('goods_id')),
            'sku_id': _first(it.get('skuId'), it.get('sku_id')),
        })

    bl, sl, tg = _as_dict(o.get('buyer_links')) or {}, _as_dict(o.get('selected_buyer_links')) or {}, _as_dict(o.get('buyer_link_targets')) or {}

    def t_url(rel: str) -> str:
        t = _as_dict(tg.get(rel))
        if not t:
            return ''
        chs = _as_dict(t.get('channels')) or {}
        for ck in ('mobile_h5', 'pc_web'):
            c = _as_dict(chs.get(ck))
            if c and isinstance(c.get('url'), str):
                return c['url']
        return str(t.get('url') or '')

    def link(*cands: Any, pay: bool = False) -> str:
        for c in cands:
            u = _safe_https(c)
            if u:
                return env_origin.pay_page(u, mobile_origin) if pay else env_origin.rewrite_to_active_mall_origin(u, mobile_origin)
        return ''

    ac = _yuan_to_cents(_to_float(o.get('flowPrice'), o.get('amount'), o.get('payAmount'), o.get('pay_amount')))
    detail_url = link(bl.get('order_detail'), t_url('order_detail')) or (
        '%s/pages/mine/order/detail?sn=%s' % (mobile_origin.rstrip('/'), quote(sn, safe='')) if sn else ''
    )
    status_label = ORDER_STATUS_LABELS.get(raw_st, raw_st)
    out: dict[str, Any] = {
        'order_sn': sn, 'raw_status': raw_st, 'status': status_label, 'status_text': status_label,
        'phase': ORDER_PHASES.get(raw_st, 'other' if raw_st else ''),
        'created_at': _first(o.get('createTime'), o.get('create_time'), o.get('createdAt')),
        'amount_cents': ac, 'amount': _fmt_cents(ac) or '', 'items': items,
        'payment_url': link(o.get('payment_url'), bl.get('payment'), sl.get('payment'), t_url('payment'), pay=True),
        'order_list_url': link(bl.get('order_list'), t_url('order_list')),
        'order_detail_url': detail_url, 'order_url': detail_url,
        'checkout_session_id': _first(o.get('checkout_session_id'), o.get('checkoutSessionId'), o.get('checkout_id'), o.get('checkoutId')) or None,
    }
    an, am, ar, ad = _first(o.get('consigneeName'), o.get('receiverName'), o.get('consignee')), mask_phone(_first(o.get('consigneeMobile'), o.get('receiverMobile'), o.get('consigneePhone'))), _first(o.get('consigneeAddressPath'), o.get('addressPath'), o.get('receiverRegion')), _first(o.get('consigneeDetail'), o.get('addressDetail'), o.get('receiverAddress'))
    if any((an, am, ar, ad)):
        out['address'] = {'name': an, 'mobile': am, 'region_path': ar, 'region_display': format_region_display(ar), 'detail': ad}
    pt = _first(o.get('payTime'), o.get('pay_time'), o.get('paymentTime'))
    if pt:
        out['pay_time'] = pt
    cs = customer_service_url_from(o, mobile_origin)
    if cs:
        out['customer_service_url'] = cs
    return out


def _normalize_order_list(result: Any, mobile_origin: str, page: int = 1, size: int = 20) -> dict[str, Any]:
    r = _as_dict(result) or {}
    raw = r.get('orders') if isinstance(r.get('orders'), list) else (r.get('list') if isinstance(r.get('list'), list) else [])
    orders = [o for o in (_normalize_order(x, mobile_origin) for x in raw) if o and (o['order_sn'] or o['raw_status'])]
    meta = _as_dict(r.get('page')) or _as_dict(r.get('pagination')) or {}
    total = _to_int(r.get('total'), meta.get('total'))
    num = _to_int(meta.get('number'), meta.get('page_number'), meta.get('current')) or page
    em = r.get('has_more') if 'has_more' in r else meta.get('has_more', meta.get('hasMore'))
    has_more = em if isinstance(em, bool) else (num * size < total if total is not None else len(orders) >= size)
    return {'orders': orders, 'has_more': has_more, 'page': {'number': max(1, num), 'size': size, 'has_more': has_more}}


def _normalize_after_sale(val: Any, mobile_origin: str) -> dict[str, Any] | None:
    row = _as_dict(val)
    if not row:
        return None
    act = _to_float(row.get('actual_refund_price'), row.get('actualRefundPrice'))
    app = _to_float(row.get('apply_refund_price'), row.get('applyRefundPrice'), row.get('amount'))
    confirmed = act is not None and act > 0
    stype = _first(row.get('service_type'), row.get('serviceType'))
    sstatus = _first(row.get('service_status'), row.get('serviceStatus'), row.get('status'))
    state_code, state_label = SALE_STATES.get(sstatus, ('other', sstatus))
    out: dict[str, Any] = {
        'after_sale_sn': _first(row.get('after_sale_sn'), row.get('afterSaleSn'), row.get('sn')),
        'order_sn': _first(row.get('order_sn'), row.get('orderSn')),
        'service_type': stype, 'with_goods': stype == 'RETURN_GOODS',
        'service_status': sstatus, 'state': state_code, 'status_text': state_label,
        'apply_refund_cents': _yuan_to_cents(app), 'apply_refund_text': _fmt_yuan(app),
        'actual_refund_cents': _yuan_to_cents(act) if confirmed else None,
        'actual_refund_amount': act if confirmed else None,
        'actual_refund_text': _fmt_yuan(act) if confirmed else '实际到账：尚未确认',
        'actual_refund_confirmed': confirmed,
        'reason': _first(row.get('reason'), row.get('apply_reason')),
        'audit_remark': _first(row.get('audit_remark'), row.get('auditRemark'), row.get('refuse_reason'), row.get('refuseReason')),
        'return_logistics_no': _first(row.get('logistics_no'), row.get('logisticsNo'), row.get('m_logistics_no'), row.get('return_logistics_no')),
        'items': row.get('items') if isinstance(row.get('items'), list) else [],
        'logs': row.get('logs') if isinstance(row.get('logs'), list) else [],
    }
    if isinstance(row.get('buyer_links'), dict):
        out['buyer_links'] = {k: env_origin.rewrite_to_active_mall_origin(v, mobile_origin) if isinstance(v, str) else v
                              for k, v in row['buyer_links'].items()}
    for uk in ('url', 'detail_url', 'after_sale_detail_url'):
        if isinstance(row.get(uk), str) and row[uk].strip():
            out[uk] = env_origin.rewrite_to_active_mall_origin(row[uk], mobile_origin)
    cs = customer_service_url_from(row, mobile_origin)
    if cs:
        out['customer_service_url'] = cs
    return out


class ShopActions:
    """Direct MCP action dispatcher for Filtmall Skill v3.1.0."""

    def __init__(self, target: Any, state_dir: str | Path, gateway: mcp_gateway.McpGateway | None = None,
                 auth: member_auth.MemberAuth | None = None, a2a_client: Any = None,
                 now: Callable[[], float] | None = None) -> None:
        self.target = target
        self.state_dir = Path(state_dir)
        self._now = now or time.time
        self.gateway = gateway or mcp_gateway.McpGateway(target.gateway_origin)
        self.auth = auth or member_auth.MemberAuth(
            state_dir=self.state_dir, auth_origin=target.auth_origin, gateway_origin=target.gateway_origin,
            client_id=target.device_client_id, buyer_mobile_origin=target.buyer_mobile_origin,
            buyer_pc_origin=target.buyer_pc_origin, now=self._now,
        )
        self.a2a_client = a2a_client
        self.service_cache = ServiceCache(self.state_dir, target.gateway_origin, now=self._now)
        self.pay_cache = OrderPayCache(self.state_dir, target.gateway_origin, now=self._now)
        self._lock = threading.Lock()
        self._spu_brand_ids: dict[str, str] = {}
        self._order_item_images: dict[tuple[str, ...], str] = {}
        self._preview_locks: dict[str, dict[str, Any]] = {}
        self._checkout_snapshots: dict[str, dict[str, Any]] = {}
        self._region_cache: tuple[float, list[dict[str, str]]] = (0.0, [])

    def _is_signed(self) -> bool:
        try:
            return bool(self.auth.is_signed())
        except Exception:
            return False

    @staticmethod
    def _conv_hash(conv: str) -> str:
        return hashlib.sha256(str(conv or 'default').encode('utf-8')).hexdigest()[:32]

    def _invalidate_stock_cache(self) -> None:
        self.gateway.cache.invalidate(tool='get_product_details')

    def _invalidate_conv_previews(self, conv_hash: str) -> None:
        with self._lock:
            for rec in self._preview_locks.values():
                if rec.get('conv_hash') == conv_hash:
                    rec['used'] = True

    def dispatch(self, action: str, body: dict[str, Any] | None = None, conversation: str = 'default') -> dict[str, Any]:
        canonical = str(action or '').strip().replace('-', '_')
        payload = body if isinstance(body, dict) else {}
        conv_hash = self._conv_hash(conversation)
        table: dict[str, Callable[[dict[str, Any], str, str], dict[str, Any]]] = {
            'spu_detail': self._spu_detail, 'sku_detail': self._sku_detail, 'sku_price_check': self._sku_price_check,
            'auth_status': self._auth_status, 'auth_start': self._auth_start, 'auth_poll': self._auth_poll,
            'auth_cancel': self._auth_cancel, 'auth_logout': self._auth_logout,
            'cart_get': self._cart_get, 'cart_stock': self._cart_stock, 'cart_add': self._cart_add,
            'cart_update': self._cart_update, 'cart_toggle': self._cart_toggle, 'cart_remove': self._cart_remove,
            'cart_select_all': self._cart_select_all,
            'address_list': self._address_list, 'address_regions': self._address_regions, 'address_parse': self._address_parse,
            'address_create': self._address_create, 'address_update': self._address_update,
            'address_set_default': self._address_set_default, 'address_delete': self._address_delete,
            'checkout_prepare': self._checkout_prepare, 'checkout_select_address': self._checkout_select_address,
            'checkout_submit': self._checkout_submit, 'checkout_status': self._checkout_status,
            'order_list': self._order_list, 'order_get': self._order_get, 'order_pay': self._order_pay,
            'order_cancel': self._order_cancel, 'logistics_get': self._logistics_get,
            'after_sale_list': self._after_sale_list, 'after_sale_get': self._after_sale_get,
            'after_sale_reasons': self._after_sale_reasons, 'after_sale_apply_info': self._after_sale_apply_info,
            'after_sale_create': self._after_sale_create, 'after_sale_cancel': self._after_sale_cancel,
            'after_sale_return_address': self._after_sale_return_address, 'after_sale_return_traces': self._after_sale_return_traces,
            'customer_service_open': self._customer_service_open,
        }
        fn = table.get(canonical)
        if fn is None:
            return {'ok': False, 'action': canonical, 'code': 'UNKNOWN_ACTION', 'message': '不支持的操作：%s' % canonical,
                    'retryable': False, 'auth_required': False, 'mcp_signed': self._is_signed()}
        try:
            return {'ok': True, 'action': canonical, 'data': fn(payload, conv_hash, conversation), 'mcp_signed': self._is_signed()}
        except member_auth.AuthError as exc:
            return {'ok': False, 'action': canonical, 'code': exc.code, 'message': exc.message,
                    'retryable': exc.retryable, 'auth_required': exc.code in ('AUTH_REQUIRED', 'AUTH_EXPIRED', 'AUTH_DENIED'),
                    'mcp_signed': self._is_signed()}
        except ActionValidationError as exc:
            out = {'ok': False, 'action': canonical, 'code': exc.code, 'message': exc.message,
                   'retryable': exc.retryable, 'auth_required': False, 'mcp_signed': self._is_signed()}
            if exc.details is not None:
                out['details'] = exc.details
            return out
        except mcp_gateway.GatewayError as exc:
            return {'ok': False, 'action': canonical, 'code': exc.code, 'message': exc.message,
                    'retryable': exc.retryable, 'auth_required': mcp_gateway.is_auth_retryable_error(exc),
                    'mcp_signed': self._is_signed()}

    # --- 1. Product & SKU ---
    def _spu_detail(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        gid = _first(_pick(body, 'goods_id', 'goodsId'))
        if not gid:
            raise ActionValidationError('MISSING_PARAM', '缺少商品编号 goods_id')
        raw = self.gateway.call_tool('get_spu_detail', {'goods_id': gid}, anonymous=True, timeout=10.0,
                                     cache_ttl=300.0, bypass_cache=bool(_pick(body, 'bypass_cache', 'bypassCache', default=False)))
        spu = _normalize_spu(raw)
        if not spu:
            raise ActionValidationError('SPU_NOT_FOUND', '暂未查到该商品的完整规格信息')
        if spu['brand_id']:
            with self._lock:
                self._spu_brand_ids[gid] = spu['brand_id']
        fallback_img = (spu.get('gallery_images') or [None])[0] or ''
        for sku in spu.get('skus') or []:
            sku_img = sku.get('image') or ''
            if sku_img:
                self._remember_item_image(sku_img, sku_id=sku.get('sku_id') or '', goods_id=gid)
                if not fallback_img:
                    fallback_img = sku_img
        if fallback_img and gid:
            self._remember_item_image(fallback_img, goods_id=gid)
        return spu

    def _sku_detail(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        sid = _first(_pick(body, 'sku_id', 'skuId'))
        if not sid:
            raise ActionValidationError('MISSING_PARAM', '缺少规格编号 sku_id')
        req_gid = _first(_pick(body, 'goods_id', 'goodsId'))
        req_bid = _first(_pick(body, 'brand_id', 'brandId'))
        bypass = bool(_pick(body, 'bypass_cache', 'bypassCache', default=False))
        skip_enrich = bool(_pick(body, 'skip_enrich', 'skipEnrich', default=False))

        raw = self.gateway.call_tool('get_product_details', {'productIds': [sid]}, anonymous=True, timeout=12.0,
                                     cache_ttl=240.0, bypass_cache=bypass)
        rows = _detail_rows(raw)
        row = next((r for r in rows if _first(r.get('sku_id'), r.get('skuId'), r.get('id')) == sid), None) or (rows[0] if rows else (_as_dict(raw) or {}))
        data = _as_dict(row.get('data')) or row

        resolved_sid = _first(data.get('sku_id'), data.get('skuId'), data.get('id'), sid)
        gid = _first(req_gid, data.get('spu_id'), data.get('spuId'), data.get('goods_id'), data.get('goodsId'), row.get('spu_id'), row.get('goods_id'))
        with self._lock:
            cached_bid = self._spu_brand_ids.get(gid, '')
        brand_id = _first(req_bid, data.get('brand_id'), data.get('brandId'), cached_bid)

        title = _first(data.get('title'), data.get('name'), row.get('title'), row.get('name'))
        price = _to_float(data.get('price'), row.get('price'))
        pc = _yuan_to_cents(price)
        orig = _to_float(data.get('original_price'), data.get('originalPrice'), data.get('market_price'), row.get('original_price'))
        sf = _to_float(data.get('stock'), data.get('inventory'), row.get('stock'), row.get('inventory'))
        stock = max(0, int(sf)) if sf is not None else None
        specs = _as_dict(data.get('specs')) or _as_dict(row.get('specs')) or {}
        params = _extract_params(data) or _extract_params(row)
        price_adv = _as_dict(data.get('price_advantage') or data.get('priceAdvantage') or row.get('price_advantage') or row.get('priceAdvantage'))
        brand_name = _first(data.get('brand'), data.get('brand_name'), row.get('brand'), row.get('brand_name'))

        cs_url = customer_service_url_from(raw, self.target.buyer_mobile_origin)
        if cs_url:
            if gid:
                self.service_cache.put('product|' + gid, cs_url, source='product_detail')
            if resolved_sid and resolved_sid != gid:
                self.service_cache.put('product|' + resolved_sid, cs_url, source='product_detail')

        trust_raw = data.get('trust') or row.get('trust')
        ev_raw = data.get('regulatory_evidence') or row.get('regulatory_evidence')
        brand_raw = data.get('brand_profile') or data.get('brandProfile')
        fb_raw = None
        fb_name = plain_title(title, specs)

        if not skip_enrich and (gid or fb_name):
            jobs, pool = {}, ThreadPoolExecutor(max_workers=4)
            try:
                if gid and not trust_raw:
                    jobs['trust'] = pool.submit(self.gateway.call_tool, 'get_product_trust', {'goods_id': gid}, anonymous=True, timeout=ENRICH_TIMEOUT_S, cache_ttl=240.0, bypass_cache=bypass)
                if gid and not ev_raw:
                    jobs['ev'] = pool.submit(self.gateway.call_tool, 'get_product_evidence', {'goods_id': gid}, anonymous=True, timeout=ENRICH_TIMEOUT_S, cache_ttl=240.0, bypass_cache=bypass)
                if gid and not brand_raw:
                    jobs['brand'] = pool.submit(self.gateway.call_tool, 'get_brand_knowledge', {'goods_id': gid}, anonymous=True, timeout=ENRICH_TIMEOUT_S, cache_ttl=240.0, bypass_cache=bypass)
                if fb_name:
                    jobs['fb'] = pool.submit(self.gateway.call_tool, 'product_feedback_get', {'goodsName': fb_name, 'type': 'tester_review', 'pageNumber': 1, 'pageSize': 20}, anonymous=True, timeout=ENRICH_TIMEOUT_S, cache_ttl=240.0, bypass_cache=bypass)
                if jobs:
                    done, _ = wait_futures(jobs.values(), timeout=ENRICH_TIMEOUT_S)
                    for k, fut in jobs.items():
                        if fut not in done:
                            continue
                        try:
                            val = fut.result()
                        except Exception:
                            val = None
                        if val is not None:
                            if k == 'trust':
                                trust_raw = val
                            elif k == 'ev':
                                ev_raw = val
                            elif k == 'brand':
                                brand_raw = val
                            elif k == 'fb':
                                fb_raw = val
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

        comparisons = _normalize_comparisons(data.get('price_samples') or row.get('price_samples'), price_adv, price, self._now())
        trust = _normalize_trust(trust_raw, brand_id=brand_id, fallback_brand=brand_name)
        evidence = _normalize_evidence(ev_raw)
        brand_profile = _normalize_brand(brand_raw)
        voices = _normalize_feedback(fb_raw, title=title, fb_name=fb_name, specs=specs, params=params)
        record = ({
            'number': evidence['record_no'], 'origin': evidence['record_no_origin'],
            'origin_label': evidence['origin_label'], 'official_verified': evidence['official_verified'],
            'url': next((i['public_url'] for i in evidence['items'] if i.get('public_url')), None),
        } if evidence and evidence.get('record_no') else None)

        if record and record.get('number'):
            rec_norm = re.sub(r'\s+', '', str(record['number'])).lower()
            rec_keys = frozenset({'备案/批准文号/注册证号', '备案号', '批准文号', '注册证号', '备案', '备案编号', '备案/注册证号'})
            params = [
                p for p in params
                if not (
                    _first(p.get('name'), p.get('label'), p.get('key')) in rec_keys
                    and rec_norm in re.sub(r'\s+', '', str(p.get('value') or '')).lower()
                )
            ]

        sku_img = _safe_img(data.get('image') or data.get('image_url') or row.get('image') or row.get('image_url'))
        if sku_img:
            self._remember_item_image(sku_img, sku_id=resolved_sid, goods_id=gid)
        return {
            'sku_id': resolved_sid, 'goods_id': gid, 'brand_id': brand_id, 'title': title,
            'price': price, 'price_cents': pc, 'price_text': _fmt_cents(pc), 'original_price_text': _fmt_yuan(orig),
            'stock': stock, 'specs': specs, 'params': params,
            'comparisons': comparisons, 'samples': comparisons,
            'trust': trust, 'store_name': trust['store_name'] if trust else None,
            'license_verified': trust['license_verified'] if trust else False,
            'brand_authorizations': trust['brand_authorizations'] if trust else [],
            'regulatory_evidence': evidence, 'record': record,
            'record_no_origin': evidence['record_no_origin'] if evidence else None,
            'brand_profile': brand_profile, 'voices': voices,
            'product_document': _first(data.get('product_document'), data.get('productDocument'), row.get('product_document')),
            'image': sku_img,
            'brand': brand_name, 'customer_service_url': cs_url or None, 'service_url': cs_url or None,
        }

    def sku_price_check(self, sku_id: str, expected_price_cents: int | None) -> dict[str, Any]:
        """Post-login `wantAdd` guard: live-check price & stock bypassing cache."""
        sid = _clean(sku_id)
        if not sid:
            raise ActionValidationError('MISSING_PARAM', '缺少规格编号 sku_id')
        raw = self.gateway.call_tool('get_product_details', {'productIds': [sid]}, anonymous=True, timeout=12.0,
                                     cache_ttl=0.0, bypass_cache=True)
        row = next((r for r in _detail_rows(raw) if _first(r.get('sku_id'), r.get('skuId'), r.get('id')) == sid), None)
        data = (_as_dict(row.get('data')) or row) if isinstance(row, dict) else {}
        matched = _first(data.get('sku_id'), data.get('skuId'), data.get('id')) == sid
        price = _to_float(data.get('price')) if matched else None
        cur_c = _yuan_to_cents(price) if price is not None and price > 0 else None
        sf = _to_float(data.get('stock'), data.get('inventory')) if matched else None
        stock = max(0, int(sf)) if sf is not None else None

        base = {'sku_id': sid, 'expected_price_cents': expected_price_cents, 'current_price_cents': cur_c, 'stock': stock}
        if not cur_c or not expected_price_cents or expected_price_cents <= 0:
            return {**base, 'allowed': False, 'status': 'aborted', 'reason': '暂时查不到价格，未加购'}
        if stock == 0:
            return {**base, 'allowed': False, 'status': 'aborted', 'reason': '这款暂时缺货，未加购'}
        if cur_c != expected_price_cents:
            return {**base, 'allowed': False, 'status': 'aborted',
                    'reason': '价格变了：刚才 %s，现在 %s，未加购' % (_fmt_cents(expected_price_cents), _fmt_cents(cur_c))}
        return {**base, 'allowed': True, 'status': 'ok', 'price_text': _fmt_cents(cur_c), 'reason': ''}

    def _sku_price_check(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        sid = _first(_pick(body, 'sku_id', 'skuId'))
        exp = _to_int(_pick(body, 'expected_price_cents', 'expectedPriceCents'))
        if exp is None and _pick(body, 'expected_price', 'expectedPrice') is not None:
            exp = _yuan_to_cents(_pick(body, 'expected_price', 'expectedPrice'))
        return self.sku_price_check(sid, exp)

    # --- 2. Member Auth ---
    def _auth_status(self, _b: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        return self.auth.status()

    def _auth_start(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        return self.auth.start(reuse_pending=bool(_pick(body, 'reuse_pending', 'reusePending', default=False)))

    def _auth_poll(self, _b: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        return self.auth.poll()

    def _auth_cancel(self, _b: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        return self.auth.cancel()

    def _auth_logout(self, _b: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        res = self.auth.logout()
        self.service_cache.clear()
        self.pay_cache.clear()
        self._invalidate_stock_cache()
        with self._lock:
            self._preview_locks.clear()
            self._checkout_snapshots.clear()
        return res

    # --- 3. Cart (Immediate Direct MCP) ---
    def _read_cart(self) -> dict[str, Any]:
        raw = self.gateway.call_with_auth(self.auth, 'shopping.cart.get', {'way': 'CART'})
        cart = _normalize_cart(raw, self.target.buyer_mobile_origin)
        if cart is None:
            raise ActionValidationError('CART_READ_FAILED', '读取购物车失败，请稍后重试', retryable=True)
        return cart

    def _cart_get(self, _b: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        return self._read_cart()

    def _cart_stock(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        rids = _pick(body, 'sku_ids', 'skuIds')
        sku_ids = list(dict.fromkeys(_clean(x) for x in rids if _clean(x))) if isinstance(rids, list) and rids else list(
            dict.fromkeys(i['sku_id'] for i in self._read_cart()['items'] if i.get('sku_id'))
        )
        stock: dict[str, dict[str, Any]] = {}
        for i in range(0, len(sku_ids), 20):
            raw = self.gateway.call_tool('get_product_details', {'productIds': sku_ids[i:i + 20]}, anonymous=True, timeout=10.0, cache_ttl=60.0)
            for row in _detail_rows(raw):
                sid = _first(row.get('sku_id'), row.get('skuId'), row.get('id'))
                if sid:
                    sf = _to_float(row.get('stock'), row.get('inventory'))
                    stock[sid] = {'sku_id': sid, 'stock': max(0, int(sf)) if sf is not None else None}
        return {'stock': stock}

    def _finish_cart_mutation(self, result: Any, conv_hash: str) -> dict[str, Any]:
        self._invalidate_stock_cache()
        self._invalidate_conv_previews(conv_hash)
        cart = _normalize_cart(result, self.target.buyer_mobile_origin)
        return cart if cart is not None else self._read_cart()

    def _cart_add(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        sid = _first(_pick(body, 'sku_id', 'skuId'))
        if not sid:
            raise ActionValidationError('MISSING_PARAM', '缺少商品规格 sku_id')
        qty = _to_int(_pick(body, 'quantity', 'qty', 'step', default=1))
        if qty is None or not 1 <= qty <= 99:
            raise ActionValidationError('INVALID_PARAM', '数量必须是 1 到 99 的整数')
        idem = make_idempotency_key(ch, 'cart_add', '%s|%d' % (sid, qty), _first(_pick(body, 'client_req_id', 'clientReqId')))
        res = self.gateway.call_with_auth(self.auth, 'shopping.cart.add_item',
                                          {'sku_id': sid, 'quantity': qty, 'cover': False, 'way': 'CART'}, idempotency_key=idem)
        return self._finish_cart_mutation(res, ch)

    def _cart_update(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        sid = _first(_pick(body, 'sku_id', 'skuId'))
        if not sid:
            raise ActionValidationError('MISSING_PARAM', '缺少商品规格 sku_id')
        has_q = any(k in body and body[k] is not None for k in ('quantity', 'qty'))
        has_s = any(k in body and body[k] is not None for k in ('selected', 'checked'))
        if not has_q and not has_s:
            raise ActionValidationError('MISSING_PARAM', '请提供 quantity 或 selected')
        args: dict[str, Any] = {'sku_id': sid, 'way': 'CART'}
        parts = [sid]
        if has_q:
            qty = _to_int(_pick(body, 'quantity', 'qty'))
            if qty is None or not 1 <= qty <= 99:
                raise ActionValidationError('INVALID_PARAM', '数量必须是 1 到 99 的整数')
            args['quantity'] = qty; parts.append('qty=%d' % qty)
        if has_s:
            sel = _to_bool(_pick(body, 'selected', 'checked'))
            if sel is None:
                raise ActionValidationError('INVALID_PARAM', 'selected 必须是布尔值')
            args['selected'] = sel; parts.append('sel=%s' % sel)
        idem = make_idempotency_key(ch, 'cart_update', '|'.join(parts), _first(_pick(body, 'client_req_id', 'clientReqId')))
        res = self.gateway.call_with_auth(self.auth, 'shopping.cart.update_item', args, idempotency_key=idem)
        return self._finish_cart_mutation(res, ch)

    def _cart_toggle(self, body: dict[str, Any], ch: str, c: str) -> dict[str, Any]:
        sel = _to_bool(_pick(body, 'selected', 'checked'))
        if sel is None:
            raise ActionValidationError('INVALID_PARAM', 'selected 必须是布尔值')
        return self._cart_update({'sku_id': _pick(body, 'sku_id', 'skuId'), 'selected': sel,
                                  'client_req_id': _pick(body, 'client_req_id', 'clientReqId')}, ch, c)

    def _cart_remove(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        rids = _pick(body, 'sku_ids', 'skuIds')
        sids = [s for s in (_clean(x) for x in rids) if s] if isinstance(rids, list) and rids else (
            [_first(_pick(body, 'sku_id', 'skuId'))] if _first(_pick(body, 'sku_id', 'skuId')) else []
        )
        if not sids:
            raise ActionValidationError('MISSING_PARAM', '缺少要删除的商品规格 sku_id')
        idem = make_idempotency_key(ch, 'cart_remove', ','.join(sids), _first(_pick(body, 'client_req_id', 'clientReqId')))
        res = self.gateway.call_with_auth(self.auth, 'shopping.cart.remove_item', {'sku_ids': sids, 'way': 'CART'}, idempotency_key=idem)
        return self._finish_cart_mutation(res, ch)

    def _cart_select_all(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        sel = _to_bool(_pick(body, 'selected', 'checked'))
        if sel is None:
            raise ActionValidationError('INVALID_PARAM', 'selected 必须是布尔值')
        rids = _pick(body, 'sku_ids', 'skuIds')
        sids = [s for s in (_clean(x) for x in rids) if s] if isinstance(rids, list) and rids else [
            i['sku_id'] for i in self._read_cart()['items'] if i.get('sku_id')
        ]
        req_id = _first(_pick(body, 'client_req_id', 'clientReqId'))
        for sid in sids:
            idem = make_idempotency_key(ch, 'cart_select_all', '%s|%s' % (sid, sel), req_id)
            self.gateway.call_with_auth(self.auth, 'shopping.cart.update_item', {'sku_id': sid, 'selected': sel, 'way': 'CART'}, idempotency_key=idem)
        return self._finish_cart_mutation(None, ch)

    # --- 4. Address & Regions ---
    def _read_raw_addresses(self, page: int = 1, size: int = 20) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        res = self.gateway.call_with_auth(self.auth, 'shopping.address.list', {'page_number': page, 'page_size': size})
        r = _as_dict(res) or {}
        raw = r.get('addresses') if isinstance(r.get('addresses'), list) else (r.get('items') if isinstance(r.get('items'), list) else (r.get('list') if isinstance(r.get('list'), list) else []))
        seen, rows = set(), []
        for e in raw:
            n = _norm_addr_raw(e)
            if n and n['address_id'] not in seen:
                seen.add(n['address_id']); rows.append(n)
        meta = _as_dict(r.get('page')) or {}
        return rows, {'number': _to_int(meta.get('number'), meta.get('page_number')) or page, 'size': size,
                      'has_more': bool(r.get('has_more') is True or meta.get('has_more') is True or len(rows) >= size)}

    def _load_regions(self) -> list[dict[str, str]]:
        now = self._now()
        with self._lock:
            at, cached = self._region_cache
            if cached and (now - at) < REGION_CACHE_TTL_S:
                return cached
        try:
            rows = _decode_region_selector(self.gateway.call_with_auth(self.auth, 'shopping.address.region_selector', {}, timeout=15.0))
        except Exception:
            rows = []
        if not rows:
            rows = _load_regions_file(getattr(self.target, 'regions_file', None))
        if rows:
            with self._lock:
                self._region_cache = (now, rows)
        return rows

    def _resolve_region_strict(self, region_text: str, *, require_street: bool, hint: str = '') -> dict[str, Any]:
        rows = self._load_regions()
        resolved = _resolve_region(rows, region_text)
        if not resolved:
            raise ActionValidationError('REGION_INVALID', '无法识别地区，请从地区选择器重新选择省/市/区/街道')
        if require_street and len(resolved['ids']) == 3:
            streets = _children_of(rows, resolved['ids'][2])
            if streets:
                cands = _rank_streets(streets, hint or region_text)
                raise ActionValidationError(
                    'STREET_REQUIRED',
                    '该地区需要选择街道（如：%s），请补全四级地址后保存' % '、'.join(c['name'] for c in cands[:5]),
                    details={'street_required': True, 'street_candidates': cands},
                )
        return resolved

    def _address_list(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        page = max(1, _to_int(_pick(body, 'page', default=1)) or 1)
        size = max(1, min(50, _to_int(_pick(body, 'page_size', 'size', default=20)) or 20))
        rows, pinfo = self._read_raw_addresses(page=page, size=size)
        pub = [_pub_addr(r) for r in rows]
        return {'addresses': pub, 'items': pub, 'page': pinfo}

    def _address_regions(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        pid = _first(_pick(body, 'parent_id', 'parentId', 'parent')) or '0'
        items = [{'id': r['id'], 'name': r['name'], 'level': r['level']} for r in _children_of(self._load_regions(), pid)]
        return {'parent_id': pid, 'items': items}

    def _address_parse(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        src = _first(_pick(body, 'text', 'address_text'))
        if not src:
            raise ActionValidationError('MISSING_PARAM', '缺少要解析的地址文本')
        rows = self._load_regions()
        m = re.search(r'(?<!\d)(1[3-9]\d{9})(?!\d)', src)
        mobile = m.group(1) if m else ''
        rest = src.replace(mobile, ' ', 1) if mobile else src
        parent, names, ids = '0', [], []
        for _ in range(4):
            ch = _children_of(rows, parent)
            hit = next((r for r in ch if r['name'] in rest), None)
            if not hit and len(ids) == 1 and len(ch) == 1 and names[0] in MUNICIPALITIES:
                hit = ch[0]
            if not hit:
                break
            names.append(hit['name']); ids.append(hit['id']); parent = hit['id']
        nsrc = re.sub(r'收件人|姓名|电话|手机号|地址|设为默认|默认地址|[:：]', ' ', rest)
        before = nsrc[:max(0, nsrc.find(names[0]))] if names and names[0] in nsrc else nsrc
        name = (before.strip().split()[0][:20]) if before.strip() else ''
        detail = rest
        for piece in [*names, name, '收件人', '姓名', '电话', '手机号', '设为默认', '默认地址', '地址']:
            if piece:
                detail = detail.replace(piece, ' ')
        detail = re.sub(r'\s+', ' ', re.sub(r'[:：]', ' ', detail)).strip()[:100]
        rpath, ridpath = (','.join(names), ','.join(ids)) if len(names) >= 3 else ('', '')
        streets = _children_of(rows, ids[2]) if len(ids) == 3 else []
        cands = _rank_streets(streets, detail) if streets else []
        return {
            'name': name, 'mobile': mobile, 'region_path': rpath, 'region_display': format_region_display(rpath),
            'region_id_path': ridpath, 'detail': detail, 'is_default': bool(re.search(r'默认|设为默认', src)),
            'street_required': bool(cands), 'street_candidates': cands,
        }

    def _address_create(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        name, mobile = _first(_pick(body, 'name', 'recipient_name')), _first(_pick(body, 'mobile', 'phone'))
        rpath, detail = _first(_pick(body, 'region_path', 'regionPath')), _first(_pick(body, 'detail', 'address'))
        is_def = _to_bool(_pick(body, 'is_default', 'isDefault', 'default')) is True
        missing = [k for k, v in (('name', name), ('mobile', mobile), ('region_path', rpath), ('detail', detail)) if not v]
        if missing:
            raise ActionValidationError('MISSING_PARAM', '缺少必填字段：%s' % '、'.join(missing))
        resolved = self._resolve_region_strict(rpath, require_street=True, hint=detail)
        idem = make_idempotency_key(ch, 'address_create', '%s|%s' % (name, mobile), _first(_pick(body, 'client_req_id', 'clientReqId')))
        self.gateway.call_with_auth(self.auth, 'shopping.address.create', {
            'name': name, 'mobile': mobile, 'region_path': resolved['region_path'],
            'region_id_path': resolved['region_id_path'], 'detail': detail, 'is_default': is_def,
        }, idempotency_key=idem)
        rows, pinfo = self._read_raw_addresses()
        pub = [_pub_addr(r) for r in rows]
        return {'addresses': pub, 'items': pub, 'address': pub[0] if pub else None, 'page': pinfo}

    def _address_update(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        aid = _first(_pick(body, 'address_id', 'addressId', 'id'))
        if not aid:
            raise ActionValidationError('MISSING_PARAM', '缺少地址编号 address_id')
        in_name, in_mob = _first(_pick(body, 'name', 'recipient_name')), _first(_pick(body, 'mobile', 'phone'))
        in_reg, in_det = _first(_pick(body, 'region_path', 'regionPath')), _first(_pick(body, 'detail', 'address'))
        in_def = _to_bool(_pick(body, 'is_default', 'isDefault', 'default'))
        if not any((in_name, in_mob, in_reg, in_det)) and in_def is None:
            raise ActionValidationError('MISSING_PARAM', '至少提供一个要修改的字段')

        # Always read live address list first so full object (incl. region_id_path) is preserved.
        rows, _ = self._read_raw_addresses()
        target = next((r for r in rows if r['address_id'] == aid), None)
        if target is None:
            raise ActionValidationError('ADDRESS_NOT_FOUND', '地址已变化或不存在，请刷新后重试')

        name = in_name or target['name']
        mobile = target['mobile_raw'] if (not in_mob or '*' in in_mob) else in_mob
        detail = in_det or target['detail']
        is_def = target['is_default'] if in_def is None else in_def
        if in_reg:
            resolved = self._resolve_region_strict(in_reg, require_street=True, hint=detail)
            rpath, ridpath = resolved['region_path'], resolved['region_id_path']
        else:
            rpath = ','.join(p for p in re.split(r'[\s,，/]+', target['region_path']) if p)
            ridpath = target['region_id_path']
            if not ridpath:
                resolved = self._resolve_region_strict(rpath, require_street=False, hint=detail)
                rpath, ridpath = resolved['region_path'], resolved['region_id_path']

        idem = make_idempotency_key(ch, 'address_update', aid, _first(_pick(body, 'client_req_id', 'clientReqId')))
        self.gateway.call_with_auth(self.auth, 'shopping.address.update', {
            'address_id': target['address_id'], 'name': name, 'mobile': mobile,
            'region_path': rpath, 'region_id_path': ridpath, 'detail': detail, 'is_default': is_def,
        }, idempotency_key=idem)
        new_rows, pinfo = self._read_raw_addresses()
        pub = [_pub_addr(r) for r in new_rows]
        return {'addresses': pub, 'items': pub, 'page': pinfo}

    def _address_set_default(self, body: dict[str, Any], ch: str, c: str) -> dict[str, Any]:
        return self._address_update({'address_id': _pick(body, 'address_id', 'addressId', 'id'),
                                     'is_default': True, 'client_req_id': _pick(body, 'client_req_id', 'clientReqId')}, ch, c)

    def _address_delete(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        aid = _first(_pick(body, 'address_id', 'addressId', 'id'))
        if not aid:
            raise ActionValidationError('MISSING_PARAM', '缺少地址编号 address_id')
        if _to_bool(_pick(body, 'confirm')) is not True:
            raise ActionValidationError('CONFIRM_REQUIRED', '删除地址需要 confirm=true 确认')
        idem = make_idempotency_key(ch, 'address_delete', aid, _first(_pick(body, 'client_req_id', 'clientReqId')))
        self.gateway.call_with_auth(self.auth, 'shopping.address.delete', {'address_id': aid, 'confirm': True}, idempotency_key=idem)
        rows, pinfo = self._read_raw_addresses()
        pub = [_pub_addr(r) for r in rows]
        return {'addresses': pub, 'items': pub, 'page': pinfo}

    # --- 5. Checkout & Payment ---
    def _pick_address(self, preferred_id: str = '') -> tuple[str, dict[str, Any] | None]:
        try:
            rows, _ = self._read_raw_addresses()
        except Exception:
            return preferred_id, None
        if preferred_id:
            hit = next((r for r in rows if r['address_id'] == preferred_id), None)
            return preferred_id, (_pub_addr(hit) if hit else None)
        chosen = next((r for r in rows if r['is_default']), rows[0] if rows else None)
        return (chosen['address_id'], _pub_addr(chosen)) if chosen else ('', None)

    def _issue_preview_sig(self, *, conv_hash: str, session_id: str, way: str, items: list[dict[str, Any]],
                           address_id: str, total_cents: int | None) -> str:
        items_sig = sorted((str(i.get('sku_id') or i.get('title') or ''), int(i.get('quantity') or 1)) for i in items)
        raw = json.dumps({'c': conv_hash, 's': session_id, 'w': way, 'i': items_sig, 'a': address_id,
                          't': total_cents, 'n': secrets.token_hex(16)}, sort_keys=True, separators=(',', ':'))
        sig = hashlib.sha256(raw.encode('utf-8')).hexdigest()
        now = self._now()
        with self._lock:
            for k in [k for k, v in self._preview_locks.items() if now - v['at'] > PREVIEW_LOCK_TTL_S]:
                del self._preview_locks[k]
            while len(self._preview_locks) >= PREVIEW_LOCK_MAX:
                del self._preview_locks[min(self._preview_locks.items(), key=lambda kv: kv[1]['at'])[0]]
            self._preview_locks[sig] = {'conv_hash': conv_hash, 'session_id': session_id, 'way': way,
                                        'address_id': address_id, 'total_cents': total_cents, 'used': False, 'at': now}
        return sig

    def _consume_preview_sig(
        self,
        sig: str,
        *,
        conv_hash: str,
        session_id: str,
        expected_total: int | None,
        address_id: str = '',
    ) -> dict[str, Any]:
        if not sig:
            raise ActionValidationError('PREVIEW_INVALID', '缺少结算预览签名 preview_signature，请重新核对结算')
        now = self._now()
        with self._lock:
            rec = self._preview_locks.get(sig)
            if rec is None or rec['used']:
                raise ActionValidationError('PREVIEW_INVALID', '结算预览已失效或已使用，请重新核对结算')
            if now - rec['at'] > PREVIEW_LOCK_TTL_S:
                rec['used'] = True
                raise ActionValidationError('PREVIEW_EXPIRED', '结算预览已超时，请重新核对结算')
            if rec['conv_hash'] != conv_hash or rec['session_id'] != session_id:
                raise ActionValidationError('PREVIEW_INVALID', '结算单与预览签名不匹配，请重新核对结算')
            if address_id and rec.get('address_id') and address_id != rec['address_id']:
                raise ActionValidationError('PREVIEW_INVALID', '收货地址已变化，请重新核对结算后再提交')
            if expected_total is not None and rec['total_cents'] is not None and expected_total != rec['total_cents']:
                raise ActionValidationError('AMOUNT_MISMATCH', '应付金额已变化，请重新核对后再提交')
            rec['used'] = True
            return dict(rec)

    def _checkout_prepare(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        way = 'BUY_NOW' if _first(_pick(body, 'way', default='CART')).upper() == 'BUY_NOW' else 'CART'
        req_id = _first(_pick(body, 'client_req_id', 'clientReqId'))
        req_addr = _first(_pick(body, 'address_id', 'addressId'))
        checkout_id = _stable_uuid('checkout-' + way, ch, req_id)

        if way == 'BUY_NOW':
            sid = _first(_pick(body, 'sku_id', 'skuId'))
            if not sid:
                raise ActionValidationError('MISSING_PARAM', '立即购买缺少 sku_id')
            qty = _to_int(_pick(body, 'quantity', 'qty', default=1))
            if qty is None or not 1 <= qty <= 99:
                raise ActionValidationError('INVALID_PARAM', '数量必须是 1 到 99 的整数')
            bn_key = make_idempotency_key(ch, 'buy_now', '%s|%d' % (sid, qty), req_id)
            self.gateway.call_with_auth(self.auth, 'shopping.cart.clear', {'way': 'BUY_NOW', 'confirm': True}, idempotency_key=bn_key + ':clear', timeout=15.0)
            self.gateway.call_with_auth(self.auth, 'shopping.cart.add_item', {'sku_id': sid, 'quantity': qty, 'way': 'BUY_NOW', 'cover': True}, idempotency_key=bn_key + ':add', timeout=15.0)

        prev_raw = self.gateway.call_with_auth(self.auth, 'shopping.checkout.preview_total', {'way': way}, timeout=15.0)
        prev_ck = _as_dict((_as_dict(prev_raw) or {}).get('checkout')) or {}
        if way == 'CART' and _to_int(prev_ck.get('selected_sku_count')) == 0:
            raise ActionValidationError('CART_EMPTY', '购物车里没有选中的商品，请先勾选后再结算')
        prev_norm = normalize_checkout(prev_raw, mode='preview', active_mobile_origin=self.target.buyer_mobile_origin)

        try:
            created_raw = self.gateway.call_with_auth(
                self.auth, 'shopping.checkout.create_from_cart', {'way': way, 'checkout_id': checkout_id},
                idempotency_key=make_idempotency_key(ch, 'checkout_create', way, req_id), timeout=15.0,
            )
        except mcp_gateway.GatewayError as exc:
            if 'cart_empty' in exc.message.lower() or 'cart_empty' in exc.code.lower():
                raise ActionValidationError('CART_EMPTY', '购物车里没有已勾选且可购买的商品，请回购物车勾选后再结算') from None
            raise

        checkout = merge_checkout({**prev_norm, 'mode': 'session'},
                                  normalize_checkout(created_raw, mode='session', active_mobile_origin=self.target.buyer_mobile_origin))
        addr_id, addr_obj = self._pick_address(req_addr)
        if addr_id and checkout.get('checkout_session_id'):
            sel_raw = self.gateway.call_with_auth(
                self.auth, 'shopping.checkout.select_address', {'shipping_address_id': addr_id, 'way': way},
                idempotency_key=make_idempotency_key(ch, 'checkout_addr', '%s|%s' % (way, addr_id), req_id), timeout=15.0,
            )
            checkout = merge_checkout(checkout, normalize_checkout(sel_raw, mode='session', active_mobile_origin=self.target.buyer_mobile_origin))

        sid = checkout.get('checkout_session_id')
        if not sid:
            raise ActionValidationError('CHECKOUT_FAILED', '结算单没有返回 checkout_session_id')
        checkout['way'] = way
        checkout['address_id'] = addr_id or None
        checkout['address'] = addr_obj
        checkout['preview_signature'] = self._issue_preview_sig(
            conv_hash=ch, session_id=sid, way=way, items=checkout['items'],
            address_id=addr_id, total_cents=checkout['amounts']['total_cents'],
        )
        with self._lock:
            self._checkout_snapshots[sid] = dict(checkout)
        return checkout

    def _checkout_select_address(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        addr_id = _first(_pick(body, 'address_id', 'addressId', 'shipping_address_id'))
        if not addr_id:
            raise ActionValidationError('MISSING_PARAM', '缺少地址编号 address_id')
        way = 'BUY_NOW' if _first(_pick(body, 'way', default='CART')).upper() == 'BUY_NOW' else 'CART'
        sid = _first(_pick(body, 'checkout_session_id', 'checkoutId', 'checkout_id'))
        self._invalidate_conv_previews(ch)

        sel_raw = self.gateway.call_with_auth(
            self.auth, 'shopping.checkout.select_address', {'shipping_address_id': addr_id, 'way': way},
            idempotency_key=make_idempotency_key(ch, 'checkout_select_address', '%s|%s' % (way, addr_id), _first(_pick(body, 'client_req_id', 'clientReqId'))),
            timeout=15.0,
        )
        sel_norm = normalize_checkout(sel_raw, mode='session', active_mobile_origin=self.target.buyer_mobile_origin)
        with self._lock:
            base = dict(self._checkout_snapshots.get(sid or sel_norm.get('checkout_session_id') or '', {}))
        checkout = merge_checkout(base, sel_norm)
        rsid = checkout.get('checkout_session_id') or sid
        if not rsid:
            raise ActionValidationError('CHECKOUT_FAILED', '缺少结算单编号 checkout_session_id')
        _, addr_obj = self._pick_address(addr_id)
        checkout['checkout_session_id'] = rsid
        checkout['way'] = way
        checkout['address_id'] = addr_id
        checkout['address'] = addr_obj
        checkout['preview_signature'] = self._issue_preview_sig(
            conv_hash=ch, session_id=rsid, way=way, items=checkout['items'],
            address_id=addr_id, total_cents=checkout['amounts']['total_cents'],
        )
        with self._lock:
            self._checkout_snapshots[rsid] = dict(checkout)
        return checkout

    def _recover_unpaid(self) -> list[dict[str, Any]]:
        try:
            raw = self.gateway.call_with_auth(self.auth, 'shopping.order.list',
                                              {'order_status': 'UNPAID', 'page_number': 1, 'page_size': 5}, timeout=15.0)
            return _normalize_order_list(raw, self.target.buyer_mobile_origin, 1, 5)['orders']
        except Exception:
            return []

    def _checkout_submit(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        sid = _first(_pick(body, 'checkout_session_id', 'checkoutId', 'checkout_id'))
        if not sid:
            raise ActionValidationError('MISSING_PARAM', '缺少结算单编号 checkout_session_id')
        sig = _first(_pick(body, 'preview_signature', 'previewSignature'))
        exp_total = _to_int(_pick(body, 'expected_total_cents', 'expectedTotalCents', 'total_cents'))
        addr_id = _first(_pick(body, 'address_id', 'addressId', 'shipping_address_id'))
        lock = self._consume_preview_sig(sig, conv_hash=ch, session_id=sid, expected_total=exp_total, address_id=addr_id)
        way = lock.get('way') or 'CART'
        idem = make_idempotency_key(ch, 'checkout_submit', sid, _first(_pick(body, 'client_req_id', 'clientReqId')))

        try:
            paid_raw = self.gateway.call_with_auth(self.auth, 'shopping.checkout.prepare_payment', {
                'checkout_session_id': sid, 'handler_id': 'wallet', 'buyer_base_url': self.target.buyer_pc_origin,
            }, idempotency_key=idem, timeout=15.0)
        except mcp_gateway.GatewayError as exc:
            needs_reconcile = (
                bool(RECONCILIATION_RE.search('%s %s' % (exc.code, exc.message)))
                or exc.code in ('UPSTREAM_TIMEOUT', 'UPSTREAM_UNAVAILABLE')
            )
            if needs_reconcile:
                orders = self._recover_unpaid()
                if orders:
                    top = orders[0]
                    if top.get('order_sn'):
                        self.pay_cache.put(
                            top['order_sn'],
                            checkout_session_id=sid,
                            payment_url=top.get('payment_url') or None,
                            total_cents=top.get('amount_cents'),
                            detour=False,
                        )
                    return {
                        'reconciled': True, 'status': 'reconciled', 'checkout_session_id': sid,
                        'order_sn': top.get('order_sn'), 'payment_url': top.get('payment_url') or None,
                        'pay_url': top.get('payment_url') or None, 'total_cents': top.get('amount_cents'),
                        'orders': orders, 'maybe_orders': orders, 'way': way,
                        'message': '订单可能已创建，已为你核对待付款订单，请勿重复提交',
                    }
                raise ActionValidationError('RESULT_UNKNOWN', '结果尚未确认，请先查看购物车或订单，避免重复操作', retryable=False) from None
            raise

        self._invalidate_stock_cache()
        final = normalize_checkout(paid_raw, mode='session', active_mobile_origin=self.target.buyer_mobile_origin)
        with self._lock:
            base = dict(self._checkout_snapshots.get(sid, {}))
        merged = merge_checkout(base, final)
        merged['checkout_session_id'] = merged.get('checkout_session_id') or sid
        merged['way'] = way
        merged['reconciled'] = False
        merged['status'] = 'unpaid'
        merged.pop('preview_signature', None)
        if merged.get('order_sn') and (merged.get('payment_url') or merged.get('checkout_session_id')):
            self.pay_cache.put(
                merged['order_sn'],
                checkout_session_id=merged.get('checkout_session_id'),
                payment_url=merged.get('payment_url'),
                total_cents=merged.get('total_cents'),
                detour=False,
            )
        return merged

    def _checkout_status(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        sid = _first(_pick(body, 'checkout_session_id', 'checkoutId', 'checkout_id'))
        osn = _first(_pick(body, 'order_sn', 'orderSn', 'order'))
        if not sid and not osn:
            raise ActionValidationError('MISSING_PARAM', '缺少 checkout_session_id 或 order_sn')
        if sid:
            try:
                raw = self.gateway.call_with_auth(self.auth, 'shopping.checkout.refresh_payment_status', {'checkout_session_id': sid}, timeout=15.0)
            except mcp_gateway.GatewayError:
                if not osn:
                    raise
                raw = self.gateway.call_with_auth(self.auth, 'shopping.order.get', {'order_sn': osn}, timeout=15.0)
        else:
            raw = self.gateway.call_with_auth(self.auth, 'shopping.order.get', {'order_sn': osn}, timeout=15.0)
        st = _payment_status_of(raw)
        if osn and st['status'] in ('paid', 'closed'):
            self.pay_cache.delete(osn)
        return {'checkout_session_id': sid or None, 'order_sn': osn or None, 'status': st['status'], 'raw_status': st['raw_status']}

    # --- 6. Orders & Logistics ---
    def _remember_item_image(self, image: str, *, order_item_sn: str = '', order_sn: str = '',
                             sku_id: str = '', goods_id: str = '') -> None:
        img = _safe_img(image)
        if not img:
            return
        keys: list[tuple[str, ...]] = []
        if order_item_sn:
            keys.append(('ois', order_item_sn))
        if order_sn and sku_id:
            keys.append(('ord_sku', order_sn, sku_id))
        if sku_id:
            keys.append(('sku', sku_id))
        if goods_id:
            keys.append(('gid', goods_id))
        if not keys:
            return
        with self._lock:
            for k in keys:
                self._order_item_images.pop(k, None)
                self._order_item_images[k] = img
            while len(self._order_item_images) > 200:
                self._order_item_images.pop(next(iter(self._order_item_images)))

    def _lookup_item_image(self, *, order_item_sn: str = '', order_sn: str = '',
                           sku_id: str = '', goods_id: str = '') -> str:
        cands: list[tuple[str, ...]] = []
        if order_item_sn:
            cands.append(('ois', order_item_sn))
        if order_sn and sku_id:
            cands.append(('ord_sku', order_sn, sku_id))
        if sku_id:
            cands.append(('sku', sku_id))
        if goods_id:
            cands.append(('gid', goods_id))
        with self._lock:
            for k in cands:
                hit = self._order_item_images.get(k)
                if hit:
                    return hit
        return ''

    def _remember_order_images(self, order: dict[str, Any] | None) -> None:
        if not isinstance(order, dict):
            return
        osn = str(order.get('order_sn') or '')
        for it in order.get('items') or []:
            if not isinstance(it, dict):
                continue
            img = it.get('image') or ''
            if img:
                self._remember_item_image(
                    img,
                    order_item_sn=str(it.get('order_item_sn') or ''),
                    order_sn=osn,
                    sku_id=str(it.get('sku_id') or ''),
                    goods_id=str(it.get('goods_id') or ''),
                )

    def _backfill_order_images(self, order: dict[str, Any] | None, ch: str, conv: str) -> None:
        if not isinstance(order, dict):
            return
        items = order.get('items')
        if not isinstance(items, list) or not items:
            return
        osn = str(order.get('order_sn') or '')
        self._remember_order_images(order)

        # Pass 1: zero-network backfill from in-memory order-list / SPU / SKU image cache
        missing: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict) or it.get('image'):
                continue
            hit = self._lookup_item_image(
                order_item_sn=str(it.get('order_item_sn') or ''),
                order_sn=osn,
                sku_id=str(it.get('sku_id') or ''),
                goods_id=str(it.get('goods_id') or ''),
            )
            if hit:
                it['image'] = hit
            else:
                missing.append(it)
        if not missing:
            return

        # Pass 2: best-effort cached get_spu_detail lookup for up to 5 unique missing goods_ids
        seen_gids: list[str] = []
        for it in missing:
            gid = str(it.get('goods_id') or '').strip()
            if gid and gid not in seen_gids:
                seen_gids.append(gid)
                if len(seen_gids) >= 5:
                    break
        for gid in seen_gids:
            try:
                self._spu_detail({'goods_id': gid}, ch, conv)
            except Exception:
                continue
        for it in missing:
            if it.get('image'):
                continue
            hit = self._lookup_item_image(
                order_item_sn=str(it.get('order_item_sn') or ''),
                order_sn=osn,
                sku_id=str(it.get('sku_id') or ''),
                goods_id=str(it.get('goods_id') or ''),
            )
            if hit:
                it['image'] = hit

    def _cache_order_cs(self, order: dict[str, Any] | None) -> None:
        if order and order.get('order_sn') and order.get('customer_service_url'):
            self.service_cache.put('order|' + order['order_sn'], order['customer_service_url'], source='order')

    def _order_list(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        group = _first(_pick(body, 'group', 'status', default='all')).lower()
        if group not in ORDER_STATUS_GROUPS:
            raise ActionValidationError('INVALID_PARAM', '不支持的订单状态筛选：%s' % group)
        page = max(1, min(50, _to_int(_pick(body, 'page', default=1)) or 1))
        size = max(1, min(50, _to_int(_pick(body, 'page_size', 'size', default=20)) or 20))
        statuses = ORDER_STATUS_GROUPS[group]

        if not statuses:
            listed = _normalize_order_list(
                self.gateway.call_with_auth(self.auth, 'shopping.order.list', {'page_number': page, 'page_size': size}),
                self.target.buyer_mobile_origin, page, size,
            )
        else:
            merged, seen, has_more = [], set(), False
            for st in statuses:
                part = _normalize_order_list(
                    self.gateway.call_with_auth(self.auth, 'shopping.order.list', {'order_status': st, 'page_number': page, 'page_size': size}),
                    self.target.buyer_mobile_origin, page, size,
                )
                has_more = has_more or part['has_more']
                for o in part['orders']:
                    k = o['order_sn'] or ('%s|%s|%s' % (o['raw_status'], o['created_at'], o['amount']))
                    if k not in seen:
                        seen.add(k); merged.append(o)
            listed = {'orders': merged, 'has_more': has_more, 'page': {'number': page, 'size': size, 'has_more': has_more}}

        for o in listed['orders']:
            self._cache_order_cs(o)
            self._remember_order_images(o)
        return {'status': group, 'orders': listed['orders'], 'has_more': listed['has_more'], 'page': listed['page']}

    def _order_get(self, body: dict[str, Any], ch: str, conv: str) -> dict[str, Any]:
        osn = _first(_pick(body, 'order_sn', 'orderSn', 'order'))
        if not osn:
            raise ActionValidationError('MISSING_PARAM', '缺少订单号 order_sn')
        raw = _as_dict(self.gateway.call_with_auth(self.auth, 'shopping.order.get', {'order_sn': osn})) or {}
        order = _normalize_order(raw.get('order'), self.target.buyer_mobile_origin) or _normalize_order(raw, self.target.buyer_mobile_origin)
        self._backfill_order_images(order, ch, conv)
        self._cache_order_cs(order)
        return {'order': order}

    def _order_pay(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        osn = _first(_pick(body, 'order_sn', 'orderSn', 'order'))
        if not osn:
            raise ActionValidationError('MISSING_PARAM', '缺少订单号 order_sn')
        cached = self.pay_cache.get(osn)
        known_cs = _first(_pick(body, 'checkout_session_id', 'checkoutId', 'checkout')) or _first(cached.get('checkout_session_id'))
        req_id = _first(_pick(body, 'client_req_id', 'clientReqId'))

        def extract(payload: Any) -> str | None:
            r = _as_dict(payload) or {}
            lk = _as_dict(r.get('buyer_links')) or _as_dict(r.get('selected_buyer_links')) or {}
            act = _as_dict(r.get('payment_action')) or {}
            for cand in (r.get('payment_url'), lk.get('payment'), act.get('payment_url'), act.get('url')):
                u = _safe_https(cand)
                if u:
                    return env_origin.pay_page(u, self.target.buyer_mobile_origin)
            return None

        got = _as_dict(self.gateway.call_with_auth(self.auth, 'shopping.order.get', {'order_sn': osn})) or {}
        raw_o = _as_dict(got.get('order')) or got
        norm_o = _normalize_order(raw_o, self.target.buyer_mobile_origin)
        total_c = (norm_o['amount_cents'] if norm_o and norm_o.get('amount_cents') is not None else cached.get('total_cents'))
        pay_st = _payment_status_of(got)['status']
        norm_phase = (norm_o or {}).get('phase') or ''
        if pay_st == 'paid' or norm_phase in ('preparing', 'shipping', 'pickup', 'received'):
            self.pay_cache.delete(osn)
            return {'order_sn': osn, 'status': 'paid', 'payment_url': None, 'pay_url': None, 'total_cents': total_c}
        if pay_st == 'closed' or norm_phase == 'cancelled':
            self.pay_cache.delete(osn)
            return {'order_sn': osn, 'status': 'closed', 'payment_url': None, 'pay_url': None, 'total_cents': total_c}

        cid = known_cs or _first(raw_o.get('checkout_session_id'), raw_o.get('checkoutSessionId'), raw_o.get('checkout_id'), raw_o.get('checkoutId'))
        existing = extract(raw_o)
        if existing:
            self.pay_cache.put(osn, checkout_session_id=cid or None, payment_url=existing, total_cents=total_c, detour=False)
            out: dict[str, Any] = {'order_sn': osn, 'payment_url': existing, 'pay_url': existing, 'total_cents': total_c, 'detour': False}
            if cid:
                out['checkout_session_id'] = cid
            return out

        if cid:
            try:
                paid = self.gateway.call_with_auth(self.auth, 'shopping.checkout.prepare_payment', {
                    'checkout_session_id': cid, 'handler_id': 'wallet', 'buyer_base_url': self.target.buyer_pc_origin,
                }, idempotency_key=make_idempotency_key(ch, 'order_pay', osn, req_id), timeout=15.0)
                url = extract(paid)
                if url:
                    self.pay_cache.put(osn, checkout_session_id=cid, payment_url=url, total_cents=total_c, detour=False)
                    return {'order_sn': osn, 'payment_url': url, 'pay_url': url, 'checkout_session_id': cid, 'total_cents': total_c, 'detour': False}
            except mcp_gateway.GatewayError:
                pass

        cached_url = _safe_https(cached.get('payment_url'))
        if cached_url:
            norm_cached = env_origin.pay_page(cached_url, self.target.buyer_mobile_origin)
            out = {'order_sn': osn, 'payment_url': norm_cached, 'pay_url': norm_cached, 'total_cents': total_c, 'detour': bool(cached.get('detour'))}
            if cid:
                out['checkout_session_id'] = cid
            return out

        trade_sn = _first(raw_o.get('tradeSn'), raw_o.get('trade_sn'))
        base_mobile = self.target.buyer_mobile_origin.rstrip('/')
        raw_fb = (
            '%s/pages/mine/payment/payOrder?trade_sn=%s' % (base_mobile, quote(trade_sn, safe=''))
            if trade_sn else
            '%s/pages/mine/payment/payOrder?order_sn=%s' % (base_mobile, quote(osn, safe=''))
        )
        fallback_url = env_origin.pay_page(raw_fb, self.target.buyer_mobile_origin)
        self.pay_cache.put(osn, checkout_session_id=cid or None, payment_url=fallback_url, total_cents=total_c, detour=False)
        out = {'order_sn': osn, 'payment_url': fallback_url, 'pay_url': fallback_url, 'total_cents': total_c, 'detour': False}
        if cid:
            out['checkout_session_id'] = cid
        return out

    def _order_cancel(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        osn = _first(_pick(body, 'order_sn', 'orderSn', 'order'))
        if not osn:
            raise ActionValidationError('MISSING_PARAM', '缺少订单号 order_sn')
        if _to_bool(_pick(body, 'confirm')) is not True:
            raise ActionValidationError('CONFIRM_REQUIRED', '取消订单需要 confirm=true 确认')
        reason = _first(_pick(body, 'reason')) or '用户取消'
        self.gateway.call_with_auth(self.auth, 'shopping.order.cancel', {'order_sn': osn, 'reason': reason, 'confirm': True},
                                    idempotency_key=make_idempotency_key(ch, 'order_cancel', '%s|%s' % (osn, reason), _first(_pick(body, 'client_req_id', 'clientReqId'))))
        self.pay_cache.delete(osn)
        return {'order_sn': osn, 'cancelled': True}

    def _logistics_get(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        osn = _first(_pick(body, 'order_sn', 'orderSn', 'order'))
        if not osn:
            raise ActionValidationError('MISSING_PARAM', '缺少订单号 order_sn')
        raw = self.gateway.call_with_auth(self.auth, 'shopping.logistics.get',
                                          {'order_sn': osn, 'include_traces': True, 'include_items': True}, timeout=10.0)
        cs = customer_service_url_from(raw, self.target.buyer_mobile_origin)
        if cs:
            self.service_cache.put('order|' + osn, cs, source='logistics')
        pkgs, all_traces = [], []
        for p in ((_as_dict(raw) or {}).get('packages') if isinstance((_as_dict(raw) or {}).get('packages'), list) else []):
            pd = _as_dict(p)
            if not pd:
                continue
            trs = [{'description': _first(t.get('description'), t.get('status')),
                    'time': _first(t.get('time'), t.get('acceptTime')), 'location': _clean(t.get('location'))}
                   for t in (pd.get('traces') if isinstance(pd.get('traces'), list) else []) if isinstance(t, dict)]
            all_traces.extend(trs)
            pkgs.append({'logistics_no': _first(pd.get('logistics_no'), pd.get('logisticsNo')),
                         'logistics_name': _first(pd.get('logistics_name'), pd.get('logisticsName')) or '快递',
                         'traces': trs, 'items': pd.get('items') if isinstance(pd.get('items'), list) else []})
        return {'order_sn': osn, 'packages': pkgs, 'traces': all_traces, 'customer_service_url': cs or None}

    # --- 7. After-Sale ---
    def _after_sale_list(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        page = max(1, min(50, _to_int(_pick(body, 'page', default=1)) or 1))
        args: dict[str, Any] = {'page_number': page, 'page_size': 10}
        for bk, ak in ((('order_sn', 'orderSn'), 'order_sn'), (('service_status', 'status'), 'service_status'), (('service_type', 'serviceType'), 'service_type')):
            v = _first(_pick(body, *bk))
            if v:
                args[ak] = v
        r = _as_dict(self.gateway.call_with_auth(self.auth, 'shopping.after_sale.list', args, timeout=10.0)) or {}
        rows = r.get('after_sales') if isinstance(r.get('after_sales'), list) else (r.get('items') if isinstance(r.get('items'), list) else (r.get('list') if isinstance(r.get('list'), list) else []))
        items = [x for x in (_normalize_after_sale(e, self.target.buyer_mobile_origin) for e in rows) if x]
        meta = _as_dict(r.get('page')) or {'number': page, 'size': 10, 'has_more': len(items) >= 10}
        return {'after_sales': items, 'items': items, 'page': meta}

    def _after_sale_get(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        sn = _first(_pick(body, 'after_sale_sn', 'afterSaleSn', 'after_sale'))
        if not sn:
            raise ActionValidationError('MISSING_PARAM', '缺少售后单号 after_sale_sn')
        raw = self.gateway.call_with_auth(self.auth, 'shopping.after_sale.get',
                                          {'after_sale_sn': sn, 'include_logs': True, 'include_store_address': True}, timeout=10.0)
        root = _as_dict(raw) or {}
        norm = _normalize_after_sale(_as_dict(root.get('after_sale')) or root, self.target.buyer_mobile_origin)
        cs = customer_service_url_from(raw, self.target.buyer_mobile_origin)
        if cs:
            self.service_cache.put('after_sale|' + sn, cs, source='after_sale')
            if norm:
                norm['customer_service_url'] = cs
        return {'after_sale': norm, 'customer_service_url': cs or None}

    def _after_sale_reasons(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        stype = _first(_pick(body, 'service_type', 'serviceType'))
        if not stype:
            wg = _to_bool(_pick(body, 'with_goods', 'withGoods'))
            stype = 'RETURN_GOODS' if wg is True else 'RETURN_MONEY'
        raw = self.gateway.call_with_auth(self.auth, 'shopping.after_sale.list_reasons', {'service_type': stype}, timeout=10.0)
        r = _as_dict(raw) or {}
        rows = next((c for c in (raw, r.get('reasons'), r.get('list'), r.get('items'), r.get('after_sale_reasons'), r.get('afterSaleReasons')) if isinstance(c, list)), [])
        reasons, seen = [], set()
        for e in rows:
            t = _clean(e) if isinstance(e, str) else (_first(e.get('reason'), e.get('name'), e.get('label'), e.get('title')) if isinstance(e, dict) else '')
            if t and t not in seen:
                seen.add(t); reasons.append(t)
        return {'service_type': stype, 'reasons': reasons}

    def _after_sale_apply_info(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        oisn = _first(_pick(body, 'order_item_sn', 'orderItemSn', 'order_item'))
        if not oisn:
            raise ActionValidationError('MISSING_PARAM', '缺少订单子项编号 order_item_sn')
        r = _as_dict(self.gateway.call_with_auth(self.auth, 'shopping.after_sale.get_apply_info', {'order_item_sn': oisn}, timeout=10.0)) or {}
        info = _as_dict(r.get('apply_info')) or _as_dict(r.get('applyInfo')) or r
        my = _to_float(info.get('apply_refund_price'), info.get('applyRefundPrice'), info.get('max_refund_price'))
        return {
            'order_item_sn': oisn, 'max_refund_cents': _yuan_to_cents(my), 'max_refund_text': _fmt_yuan(my),
            'return_goods': info.get('return_goods') is not False and info.get('returnGoods') is not False,
            'return_money': info.get('return_money') is not False and info.get('returnMoney') is not False,
            'refund_way': _first(info.get('refund_way'), info.get('refundWay')),
            'account_type': _first(info.get('account_type'), info.get('accountType')),
        }

    def _after_sale_create(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        oisn = _first(_pick(body, 'order_item_sn', 'orderItemSn', 'order_item'))
        gid, sid = _first(_pick(body, 'goods_id', 'goodsId')), _first(_pick(body, 'sku_id', 'skuId'))
        stype = _first(_pick(body, 'service_type', 'serviceType'))
        if not stype:
            stype = 'RETURN_GOODS' if _to_bool(_pick(body, 'with_goods', 'withGoods')) is True else 'RETURN_MONEY'
        num = _to_int(_pick(body, 'num', 'quantity', default=1))
        reason = _first(_pick(body, 'reason'))
        if not oisn or not gid or not sid or not num or num < 1 or not reason:
            raise ActionValidationError('MISSING_PARAM', '创建售后需要 order_item_sn、goods_id、sku_id、num、reason')
        args: dict[str, Any] = {'order_item_sn': oisn, 'goods_id': gid, 'sku_id': sid, 'service_type': stype, 'num': num, 'reason': reason}
        desc = _first(_pick(body, 'problem_desc', 'problemDesc', 'description'))
        if desc:
            args['problem_desc'] = desc
        if _first(_pick(body, 'images')):
            args['images'] = _first(_pick(body, 'images'))
        rp = _to_float(_pick(body, 'apply_refund_price', 'applyRefundPrice'))
        if rp is not None:
            args['apply_refund_price'] = '%.2f' % rp
        for bk, ak in ((('refund_way', 'refundWay'), 'refund_way'), (('account_type', 'accountType'), 'account_type')):
            if _first(_pick(body, *bk)):
                args[ak] = _first(_pick(body, *bk))
        raw = _as_dict(self.gateway.call_with_auth(
            self.auth, 'shopping.after_sale.create', args,
            idempotency_key=make_idempotency_key(ch, 'after_sale_create', '%s|%s' % (oisn, stype), _first(_pick(body, 'client_req_id', 'clientReqId'))),
            timeout=10.0,
        )) or {}
        return {'after_sale': _normalize_after_sale(_as_dict(raw.get('after_sale')) or raw, self.target.buyer_mobile_origin)}

    def _after_sale_cancel(self, body: dict[str, Any], ch: str, _c: str) -> dict[str, Any]:
        sn = _first(_pick(body, 'after_sale_sn', 'afterSaleSn', 'after_sale'))
        if not sn:
            raise ActionValidationError('MISSING_PARAM', '缺少售后单号 after_sale_sn')
        if _to_bool(_pick(body, 'confirm')) is not True:
            raise ActionValidationError('CONFIRM_REQUIRED', '撤销售后需要 confirm=true 确认')
        self.gateway.call_with_auth(self.auth, 'shopping.after_sale.cancel', {'after_sale_sn': sn, 'confirm': True},
                                    idempotency_key=make_idempotency_key(ch, 'after_sale_cancel', sn, _first(_pick(body, 'client_req_id', 'clientReqId'))), timeout=10.0)
        return {'after_sale_sn': sn, 'service_status': 'BUYER_CANCEL', 'state': 'withdrawn'}

    def _after_sale_return_address(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        sn = _first(_pick(body, 'after_sale_sn', 'afterSaleSn', 'after_sale'))
        if not sn:
            raise ActionValidationError('MISSING_PARAM', '缺少售后单号 after_sale_sn')
        r = _as_dict(self.gateway.call_with_auth(self.auth, 'shopping.after_sale.get_store_return_address', {'after_sale_sn': sn}, timeout=10.0)) or {}
        row = _as_dict(r.get('address')) or r
        cons = _first(row.get('consignee'), row.get('receiver'), row.get('name'), row.get('consignee_name'), row.get('salesConsigneeName'), row.get('sales_consignee_name'))
        mob = _first(row.get('mobile'), row.get('phone'), row.get('consignee_mobile'), row.get('salesConsigneeMobile'), row.get('sales_consignee_mobile'))
        reg = format_region_display(_first(row.get('region_path'), row.get('regionPath'), row.get('salesConsigneeAddressPath'), row.get('sales_consignee_address_path')))
        det = _first(row.get('address'), row.get('detail'), row.get('full_address'), row.get('salesConsigneeDetail'), row.get('sales_consignee_detail'))
        lines = [x for x in (cons, mob, reg, det) if x]
        copy_text = ' '.join(lines)
        addr_text = ' '.join(x for x in (reg, det) if x)
        return {
            'after_sale_sn': sn, 'consignee': cons, 'name': cons, 'mobile': mob,
            'region': reg, 'detail': det, 'address': addr_text, 'lines': lines,
            'copy_text': copy_text, 'full_text': copy_text,
            'h5_fill_url': '%s/pages/mine/afterSale/detail?sn=%s' % (self.target.buyer_mobile_origin.rstrip('/'), quote(sn, safe='')),
        }

    def _after_sale_return_traces(self, body: dict[str, Any], _ch: str, _c: str) -> dict[str, Any]:
        sn = _first(_pick(body, 'after_sale_sn', 'afterSaleSn', 'after_sale'))
        if not sn:
            raise ActionValidationError('MISSING_PARAM', '缺少售后单号 after_sale_sn')
        r = _as_dict(self.gateway.call_with_auth(self.auth, 'shopping.after_sale.get_return_traces', {'after_sale_sn': sn}, timeout=10.0)) or {}
        traces = [{'description': _first(t.get('description'), t.get('status')),
                   'time': _first(t.get('time'), t.get('acceptTime')), 'location': _clean(t.get('location'))}
                  for t in (r.get('traces') if isinstance(r.get('traces'), list) else []) if isinstance(t, dict)]
        return {'after_sale_sn': sn, 'logistics_no': _first(r.get('logistics_no'), r.get('logisticsNo')),
                'logistics_name': _first(r.get('logistics_name'), r.get('logisticsName')), 'traces': traces}

    # --- 8. Customer Service 3-Tier Cascade ---
    def _cs_keys(self, scene: str, osn: str, asn: str, gid: str, sid: str, store_id: str) -> list[str]:
        if scene == 'order':
            return ['order|' + osn] if osn else []
        if scene == 'after_sale':
            return ['after_sale|' + (asn or osn)] if (asn or osn) else []
        if scene == 'product':
            return list(dict.fromkeys(['product|' + x for x in (gid, sid) if x]))
        return ['general|' + store_id] if store_id else []

    def _cs_h5_fallback(self, osn: str, asn: str, gid: str, sid: str) -> str:
        origin = self.target.buyer_mobile_origin.rstrip('/')
        if osn:
            return '%s/pages/mine/order/detail?sn=%s' % (origin, quote(osn, safe=''))
        if asn:
            return '%s/pages/mine/afterSale/detail?sn=%s' % (origin, quote(asn, safe=''))
        if gid:
            return '%s/pages/goods/product/detail?goodsId=%s%s' % (origin, quote(gid, safe=''), '&skuId=' + quote(sid, safe='') if sid else '')
        return origin + '/'

    def _extract_a2a_cs_url(self, res: Any) -> str:
        if not isinstance(res, dict):
            return ''
        url = customer_service_url_from(res, self.target.buyer_mobile_origin)
        if url:
            return url
        ans = res.get('answer')
        txt = ans if isinstance(ans, str) else (_clean((_as_dict(ans.get('value')) or {}).get('content')) if isinstance(ans, dict) else '')
        ms = re.findall(r'https://[^\s)\]>"\']+', txt)
        pick = next((m for m in ms if re.search(r'customer|service|chat|\bim\b', m, re.I)), ms[0] if ms else '')
        safe = _safe_https(pick)
        return env_origin.rewrite_to_active_mall_origin(safe, self.target.buyer_mobile_origin) if safe else ''

    def _try_a2a_cs(self, conv: str, scene: str, title: str, osn: str, asn: str, gid: str, sid: str) -> dict[str, Any] | None:
        client = self.a2a_client
        if client is None:
            return None
        if hasattr(client, 'clear_stale_authorization'):
            try:
                client.clear_stale_authorization(conv)
            except Exception:
                pass
        elif hasattr(client, 'conversation'):
            st = None
            try:
                st = client.conversation(conv)
            except Exception:
                st = None
            if isinstance(st, dict) and _as_dict(st.get('authorization')):
                settled = None
                failed_settle = False
                if hasattr(client, 'complete_authorization'):
                    try:
                        settled = client.complete_authorization(conv, deadline=time.monotonic() + 3.0)
                    except Exception:
                        failed_settle = True
                if isinstance(settled, dict):
                    if settled.get('status') == 'authorization_required':
                        au = _safe_https(settled.get('authorization_url'))
                        if au:
                            au_mobile = env_origin.device_auth_mobile_url(au, self.target.buyer_mobile_origin)
                            return {'status': 'waiting_a2a', 'url': '',
                                    'authorization_url': env_origin.rewrite_to_active_mall_origin(au_mobile, self.target.buyer_mobile_origin)}
                    settled_url = self._extract_a2a_cs_url(settled)
                    if settled_url:
                        return {'status': 'ready', 'url': settled_url, 'authorization_url': ''}
                    failed_settle = True
                if failed_settle and hasattr(client, 'reset_authorization'):
                    try:
                        client.reset_authorization(conv)
                    except Exception:
                        pass
        detail = '；'.join(x for x in (
            '商品：%s' % title if title else '', '订单号：%s' % osn if osn else '',
            '商品编号：%s' % gid if gid else '', '规格编号：%s' % sid if sid else '',
            '售后单号：%s' % asn if asn else '',
        ) if x)
        prompt = '请获取商家客服入口。场景：%s%s。只返回商城官方客服入口链接，不要创建聊天。' % (scene, '；' + detail if detail else '')
        try:
            res = client.send(conv, prompt, wait=True, timeout=30)
        except Exception:
            return None
        if not isinstance(res, dict):
            return None
        if res.get('status') == 'authorization_required' and res.get('authorization_url'):
            au = _safe_https(res.get('authorization_url'))
            au_mobile = env_origin.device_auth_mobile_url(au, self.target.buyer_mobile_origin) if au else ''
            return {'status': 'waiting_a2a', 'url': '',
                    'authorization_url': env_origin.rewrite_to_active_mall_origin(au_mobile, self.target.buyer_mobile_origin) if au_mobile else ''}
        url = self._extract_a2a_cs_url(res)
        return {'status': 'ready', 'url': url, 'authorization_url': ''} if url else None

    def _customer_service_open(self, body: dict[str, Any], _ch: str, conv: str) -> dict[str, Any]:
        osn = _first(_pick(body, 'order_sn', 'orderSn', 'order'))
        asn = _first(_pick(body, 'after_sale_sn', 'afterSaleSn', 'after_sale'))
        gid, sid = _first(_pick(body, 'goods_id', 'goodsId')), _first(_pick(body, 'sku_id', 'skuId'))
        store_id, title = _first(_pick(body, 'store_id', 'storeId')), _first(_pick(body, 'title'))
        scene = _first(_pick(body, 'scene')) or ('order' if osn else ('after_sale' if asn else ('product' if (gid or sid) else 'general')))
        keys = self._cs_keys(scene, osn, asn, gid, sid, store_id)

        # Tier 1a: 24h persistent service-cache.json
        for ck in keys:
            hit = self.service_cache.get(ck)
            if hit and hit.get('url'):
                return {'scene': scene, 'url': hit['url'], 'source': 'cache', 'fallback': False, 'order_sn': osn or None}

        # Tier 1b: Existing entity reads (order.get / after_sale.get / anon get_product_details)
        linked, signed = '', self._is_signed()
        if osn and signed:
            try:
                linked = customer_service_url_from(self.gateway.call_with_auth(self.auth, 'shopping.order.get', {'order_sn': osn}, timeout=10.0), self.target.buyer_mobile_origin)
            except Exception:
                linked = ''
        if not linked and asn and signed:
            try:
                linked = customer_service_url_from(self.gateway.call_with_auth(self.auth, 'shopping.after_sale.get', {'after_sale_sn': asn, 'include_logs': False, 'include_store_address': False}, timeout=10.0), self.target.buyer_mobile_origin)
            except Exception:
                linked = ''
        if not linked and (sid or gid):
            try:
                linked = customer_service_url_from(self.gateway.call_tool('get_product_details', {'productIds': [sid or gid]}, anonymous=True, timeout=10.0, cache_ttl=240.0), self.target.buyer_mobile_origin)
            except Exception:
                linked = ''
        if linked:
            for ck in keys:
                self.service_cache.put(ck, linked, source='member_link')
            return {'scene': scene, 'url': linked, 'source': 'member_link', 'fallback': False, 'order_sn': osn or None}

        # Tier 2: Pre-check member.scope for `customer_service:open`; SKIP tool if absent.
        if signed and 'customer_service:open' in self.auth.granted_scopes():
            cs_args = {'scene': scene, **{k: v for k, v in (('store_id', store_id), ('goods_id', gid), ('sku_id', sid), ('order_sn', osn), ('after_sale_sn', asn)) if v}}
            try:
                gw_url = customer_service_url_from(self.gateway.call_with_auth(self.auth, 'shopping.customer_service.open', cs_args, timeout=10.0), self.target.buyer_mobile_origin)
            except Exception:
                gw_url = ''
            if gw_url:
                for ck in keys:
                    self.service_cache.put(ck, gw_url, source='gateway')
                return {'scene': scene, 'url': gw_url, 'source': 'gateway', 'fallback': False, 'order_sn': osn or None}

        # Tier 3: Optional A2A fallback (after clearing stale grant), else guaranteed H5 fallback URL.
        a2a_res = self._try_a2a_cs(conv, scene, title, osn, asn, gid, sid)
        if a2a_res and a2a_res.get('url'):
            for ck in keys:
                self.service_cache.put(ck, a2a_res['url'], source='a2a')
            return {'scene': scene, 'url': a2a_res['url'], 'source': 'a2a', 'fallback': False, 'order_sn': osn or None}
        out: dict[str, Any] = {'scene': scene, 'url': self._cs_h5_fallback(osn, asn, gid, sid),
                               'source': 'h5_fallback', 'fallback': True, 'order_sn': osn or None}
        if a2a_res and a2a_res.get('authorization_url'):
            out['a2a_authorization_url'] = a2a_res['authorization_url']
            out['allow_url'] = a2a_res['authorization_url']
            out['status'] = 'waiting_a2a'
        return out
