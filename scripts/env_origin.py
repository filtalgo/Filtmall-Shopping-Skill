#!/usr/bin/env python3
"""Multi-environment origin derivation, link rewriting, and image URL normalization.

Modeled on dsh-shop/src/env-origin.js & client/shop-flow/official/links.js:
- prod: filtalgo.com / service.filtalgo.com / m.filtalgo.com / buyer.filtalgo.com
- pre:  pre-home.filtalgo.com / pre-service.filtalgo.com / pre-m.filtalgo.com / pre-buyer.filtalgo.com
- dev:  dev-home.filtalgo.com / dev-service.filtalgo.com / dev-m.filtalgo.com / dev-buyer.filtalgo.com
"""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


PROD_GATEWAY_ORIGIN = 'https://filtalgo.com'
PROD_AUTH_ORIGIN = 'https://service.filtalgo.com'
PROD_BUYER_MOBILE_ORIGIN = 'https://m.filtalgo.com'
PROD_BUYER_PC_ORIGIN = 'https://buyer.filtalgo.com'
PROD_CONTROL_ORIGIN = 'https://platform.filtalgo.com'

PROD_HOSTS = frozenset({
    'filtalgo.com',
    'www.filtalgo.com',
    'service.filtalgo.com',
    'm.filtalgo.com',
    'buyer.filtalgo.com',
    'platform.filtalgo.com',
})

BUYER_MOBILE_PATHS = {
    '/cart': '/pages/tabbar/cart',
    '/customer-service': '/pages/im/index',
    '/user/home/orderCenter/myOrder': '/pages/mine/order/list',
    '/user/home/orderCenter/orderDetail': '/pages/mine/order/detail',
    '/user/home/orderCenter/myAddress': '/pages/mine/address/manager',
}

_CASHIER_SCENE_FIELDS = {
    'TRADE': 'trade_sn',
    'ORDER': 'order_sn',
    'RECHARGE': 'recharge_sn',
}
_CASHIER_BLOCKED_PARAMS = frozenset({'trade_sn', 'order_sn', 'recharge_sn', 'sn', 'orderType'})
_BUYER_HOST_RE = re.compile(r'^(?:(pre-|dev-))?buyer\.filtalgo\.com$', re.IGNORECASE)
_TRADE_SN_RE = re.compile(r'^T\d{6,}$')
_ALICDN_SEARCH_RE = re.compile(
    r'^https://g\.search\d*\.alicdn\.com/img/(?:(bao/uploaded/)i\d/)?([^?]+).*$',
    re.IGNORECASE,
)


class EnvironmentConflictError(ValueError):
    """Raised when a URL or override conflicts with the active environment."""

    def __init__(self, message):
        super().__init__(message)
        self.code = 'ENVIRONMENT_CONFLICT'


def _hostname_of(value):
    if not isinstance(value, str):
        return ''
    text = value.strip()
    if not text:
        return ''
    try:
        parts = urlsplit(text)
    except ValueError:
        return text.lower()
    if parts.hostname:
        return parts.hostname.lower()
    return text.lower()


def env_prefix_of(*origins):
    """Return 'pre-', 'dev-', or '' derived from environment names or URLs."""
    for origin_or_url in origins:
        if not isinstance(origin_or_url, str) or not origin_or_url.strip():
            continue
        raw = origin_or_url.strip().lower()
        if raw in ('pre', 'pre-'):
            return 'pre-'
        if raw in ('dev', 'dev-'):
            return 'dev-'
        if raw == 'prod':
            continue
        host = _hostname_of(raw)
        if host.startswith('pre-'):
            return 'pre-'
        if host.startswith('dev-'):
            return 'dev-'
    return ''


def resolve_gateway_origin(*origins):
    prefix = env_prefix_of(*origins)
    if prefix:
        return 'https://%shome.filtalgo.com' % prefix
    return PROD_GATEWAY_ORIGIN


def resolve_auth_origin(*origins):
    return 'https://%sservice.filtalgo.com' % env_prefix_of(*origins)


def resolve_buyer_mobile_origin(*origins):
    return 'https://%sm.filtalgo.com' % env_prefix_of(*origins)


def resolve_buyer_pc_origin(*origins):
    return 'https://%sbuyer.filtalgo.com' % env_prefix_of(*origins)


resolve_mall_origin = resolve_buyer_mobile_origin
resolve_buyer_origin = resolve_buyer_pc_origin


def derive_origins(environment, *hints):
    """Derive all four service origins for an environment ('prod', 'pre', 'dev')."""
    env = str(environment or 'prod').strip().lower()
    if env == 'prod':
        return {
            'gateway_origin': PROD_GATEWAY_ORIGIN,
            'auth_origin': PROD_AUTH_ORIGIN,
            'buyer_mobile_origin': PROD_BUYER_MOBILE_ORIGIN,
            'buyer_pc_origin': PROD_BUYER_PC_ORIGIN,
        }
    seed = (env, *hints)
    return {
        'gateway_origin': resolve_gateway_origin(*seed),
        'auth_origin': resolve_auth_origin(*seed),
        'buyer_mobile_origin': resolve_buyer_mobile_origin(*seed),
        'buyer_pc_origin': resolve_buyer_pc_origin(*seed),
    }


def validate_origin_for_environment(environment, url, label='URL'):
    """Reject cross-environment hosts so prod/pre/dev traffic can never mix."""
    env = str(environment or '').strip().lower()
    host = _hostname_of(url)
    if not host:
        return url
    if env == 'prod':
        if host.startswith('pre-') or host.startswith('dev-'):
            raise EnvironmentConflictError(
                '%s (%s) 不能在生产环境 prod 中指向非生产域名。' % (label, url)
            )
    elif env == 'pre':
        if host in PROD_HOSTS or host.startswith('dev-'):
            raise EnvironmentConflictError(
                '%s (%s) 与当前环境 pre 冲突，不能指向生产或 dev 域名。' % (label, url)
            )
    elif env == 'dev':
        if host in PROD_HOSTS or host.startswith('pre-'):
            raise EnvironmentConflictError(
                '%s (%s) 与当前环境 dev 冲突，不能指向生产或 pre 域名。' % (label, url)
            )
    return url


def validate_environment_origins(environment, **named_urls):
    """Validate multiple named URLs against the active environment."""
    for label, url in named_urls.items():
        if url:
            validate_origin_for_environment(environment, url, label=label)


def _has_explicit_port(parts):
    if parts.port is not None:
        return True
    hostport = parts.netloc.rsplit('@', 1)[-1]
    return ':' in hostport


def _rewrite_cashier_to_pay_order(parts, target_host, allow_bare_trade_sn=False):
    params = parse_qsl(parts.query, keep_blank_values=True)
    scenes = [v for k, v in params if k == 'paymentScene']
    numbers = [v for k, v in params if k == 'orderSn']
    param_keys = {k for k, _ in params}
    if param_keys & _CASHIER_BLOCKED_PARAMS:
        return None
    if len(numbers) != 1 or not numbers[0].strip():
        return None
    field = None
    if len(scenes) == 1 and scenes[0] in _CASHIER_SCENE_FIELDS:
        field = _CASHIER_SCENE_FIELDS[scenes[0]]
    elif allow_bare_trade_sn and not scenes and _TRADE_SN_RE.match(numbers[0].strip()):
        field = 'trade_sn'
    if not field:
        return None
    next_params = [(k, v) for k, v in params if k not in ('paymentScene', 'orderSn')]
    next_params.append((field, numbers[0]))
    return urlunsplit(('https', target_host, '/pages/mine/payment/payOrder', urlencode(next_params), parts.fragment))


def rewrite_to_active_mall_origin(href, active_mobile_origin=None):
    """In non-prod, rewrite prod m.filtalgo.com & buyer.filtalgo.com URLs to active mobile H5 origin.

    On prod, returns href unchanged. Leaves non-prod buyer_pc_origin (e.g. pre-buyer.filtalgo.com)
    untouched so PC device-login links keep their PC origin.
    """
    if not isinstance(href, str) or not href.strip():
        return href
    target_origin = resolve_buyer_mobile_origin(active_mobile_origin) if active_mobile_origin else PROD_BUYER_MOBILE_ORIGIN
    if target_origin == PROD_BUYER_MOBILE_ORIGIN:
        return href
    try:
        parts = urlsplit(href.strip())
        has_port = _has_explicit_port(parts)
    except ValueError:
        return href
    if parts.scheme != 'https' or parts.username or parts.password or has_port:
        return href
    host = (parts.hostname or '').lower()
    if host not in ('m.filtalgo.com', 'buyer.filtalgo.com'):
        return href
    target_host = urlsplit(target_origin).hostname
    if host == 'buyer.filtalgo.com':
        if parts.path == '/payment/cashier':
            rewritten = _rewrite_cashier_to_pay_order(parts, target_host, allow_bare_trade_sn=False)
            if rewritten:
                return rewritten
        if parts.path in BUYER_MOBILE_PATHS:
            return urlunsplit(('https', target_host, BUYER_MOBILE_PATHS[parts.path], parts.query, parts.fragment))
    return urlunsplit(('https', target_host, parts.path, parts.query, parts.fragment))


def pay_page(href, active_mobile_origin=None):
    """Convert cashier URLs to mobile H5 payOrder page on the active mall origin.

    Supports both prod and non-prod (`pre-buyer.filtalgo.com` / `buyer.filtalgo.com` ->
    `<prefix>m.filtalgo.com/pages/mine/payment/payOrder`). Unrecognized URLs pass through unchanged.
    """
    if not isinstance(href, str) or not href.strip():
        return href
    raw = href.strip()
    try:
        parts = urlsplit(raw)
        has_port = _has_explicit_port(parts)
    except ValueError:
        return href
    if parts.scheme == 'https' and not parts.username and not parts.password and not has_port:
        host = (parts.hostname or '').lower()
        match = _BUYER_HOST_RE.match(host)
        if match and parts.path == '/payment/cashier':
            if active_mobile_origin:
                target_host = urlsplit(resolve_buyer_mobile_origin(active_mobile_origin)).hostname
            else:
                prefix = (match.group(1) or '').lower()
                target_host = '%sm.filtalgo.com' % prefix
            rewritten = _rewrite_cashier_to_pay_order(parts, target_host, allow_bare_trade_sn=True)
            if rewritten:
                return rewritten
    return rewrite_to_active_mall_origin(href, active_mobile_origin) if active_mobile_origin else raw


def device_auth_mobile_url(href, active_mobile_origin=None):
    """Rewrite buyer.filtalgo.com/oauth/device (prod/pre/dev) to M-site /pages/oauth/device.

    Only rewrites strict HTTPS URLs (no username/password/port) whose host matches
    `^(?:(pre-|dev-))?buyer.filtalgo.com$` and `path == '/oauth/device'`, preserving
    exact query and fragment. Non-matching hosts/paths pass through unchanged.
    """
    if not isinstance(href, str) or not href.strip():
        return href
    raw = href.strip()
    try:
        parts = urlsplit(raw)
        has_port = _has_explicit_port(parts)
    except ValueError:
        return href
    if parts.scheme != 'https' or parts.username or parts.password or has_port:
        return href
    host = (parts.hostname or '').lower()
    match = _BUYER_HOST_RE.match(host)
    if not match or parts.path != '/oauth/device':
        return href
    if active_mobile_origin:
        target_host = urlsplit(resolve_buyer_mobile_origin(active_mobile_origin)).hostname
    else:
        prefix = (match.group(1) or '').lower()
        target_host = '%sm.filtalgo.com' % prefix
    return urlunsplit(('https', target_host, '/pages/oauth/device', parts.query, parts.fragment))


def customer_service_mobile_url(href, active_mobile_origin=None):
    """Rewrite buyer.filtalgo.com/customer-service (prod/pre/dev) to M-site /pages/im/index.

    Applies on BOTH prod and non-prod (`pre`/`dev`), preserving query & fragment.
    For non-prod, also rewrites prod `m.filtalgo.com` URLs to `active_mobile_origin`.
    Non-HTTPS, credentials, explicit ports, and non-filtalgo hosts pass through unchanged.
    """
    if not isinstance(href, str) or not href.strip():
        return href
    raw = href.strip()
    try:
        parts = urlsplit(raw)
        has_port = _has_explicit_port(parts)
    except ValueError:
        return href
    if parts.scheme != 'https' or parts.username or parts.password or has_port:
        return href
    host = (parts.hostname or '').lower()
    match = _BUYER_HOST_RE.match(host)
    if match and parts.path == '/customer-service':
        if active_mobile_origin:
            target_host = urlsplit(resolve_buyer_mobile_origin(active_mobile_origin)).hostname
        else:
            prefix = (match.group(1) or '').lower()
            target_host = '%sm.filtalgo.com' % prefix
        return urlunsplit(('https', target_host, '/pages/im/index', parts.query, parts.fragment))
    return rewrite_to_active_mall_origin(raw, active_mobile_origin) if active_mobile_origin else raw


def normalize_alicdn_image(url):
    """Rewrite broken g.search*.alicdn.com/img/... thumbnail URLs to img.alicdn.com/..."""
    if not isinstance(url, str):
        return url
    text = url.strip()
    if not text:
        return url
    match = _ALICDN_SEARCH_RE.match(text)
    if not match:
        return url
    prefix = match.group(1) or ''
    rest = match.group(2)
    return 'https://img.alicdn.com/%s%s' % (prefix, rest)
