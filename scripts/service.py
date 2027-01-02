#!/usr/bin/env python3
"""filtalgo 服务入口：skill 的唯一入口，每行一个 JSON 请求，每行一个 JSON 应答。

stdin:  {"op":"send","conversation":"...","text":"...","format":"md"}
        {"op":"resume","conversation":"...","format":"md"}
        {"op":"cancel"|"clear"|"auth-reset"|"status","conversation":"..."}
        {"op":"ping"}
stdout: {"id":<请求序号>,"ok":true,"status":"completed","card_count":3,"display_file":"...display.md","answer_file":"...answer.md"}
        {"id":<请求序号>,"ok":false,"error":{"code":"...","message":"..."}}

支持 --once 单次调用与常驻逐行处理；复用同一个 Client、文件锁和本地状态。
默认输出 Markdown 正文 display_file，并兼容保留 answer_file、html_file 及各业务文件字段。
不会新建身份，也不会在失败后重发。不向 stdout 写日志：诊断信息全部进 stderr。
"""
import argparse
import hashlib
import html
import json
import os
import tempfile
import math
import re
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from urllib.parse import quote

SKILL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_DIR / 'scripts'))

import runtime_env  # noqa: E402
try:
    # 先校验环境名与买家域，避免 cards 在 import 阶段抛裸栈；目标变量在 main 中校验。
    runtime_env.environment_name()
    runtime_env.buyer_mobile_origin()
except runtime_env.ConfigurationError as exc:
    sys.stderr.write(json.dumps({'ok': False, 'error': {'code': exc.code, 'message': str(exc)}},
                                ensure_ascii=False) + '\n')
    raise SystemExit(1)

import cards  # noqa: E402
import card_pitch  # noqa: E402
import card_voices  # noqa: E402
import card_kit  # noqa: E402
import card_study  # noqa: E402
import card_views  # noqa: E402
import env_origin  # noqa: E402
import live  # noqa: E402
import member_auth  # noqa: E402
import chat_brief  # noqa: E402
import outside  # noqa: E402
import citations  # noqa: E402
import p3_cards  # noqa: E402
import hosts  # noqa: E402
import client  # noqa: E402
import address_cards  # noqa: E402
import logistics_cards  # noqa: E402
import customer_service_cards  # noqa: E402
import commerce_ui  # noqa: E402
import commerce_render  # noqa: E402
import link_response  # noqa: E402
from update_check import UpdateChecker  # noqa: E402

ClientError = client.ClientError


def error_payload(exc):
    """错误应答保留服务端 detail，便于宿主和用户区分“授权未完成”与“接口异常”。"""
    payload = {'code': exc.code, 'message': str(exc)}
    detail = getattr(exc, 'detail', None)
    if detail:
        payload['detail'] = detail
    return payload


def client_environment(client):
    """非生产环境才切换展示与网络行为；测试替身没有字符串环境时按生产处理。"""
    value = getattr(client, 'environment', 'prod')
    return value if isinstance(value, str) and value else 'prod'


def client_buyer_origin(client):
    """当前买家域；优先使用客户端解析结果，测试替身回退到模块常量。"""
    value = getattr(client, 'buyer_mobile_origin', cards.BUYER_MOBILE_ORIGIN)
    return value if isinstance(value, str) and value else cards.BUYER_MOBILE_ORIGIN


PRODUCTION_BUYER_ORIGIN = 'https://m.filtalgo.com/'
_PROD_BUYER_URL_RE = re.compile(r'https://(?:m|buyer)\.filtalgo\.com(?:/[^\s<>"\'`()\[\]）]*)?')


def _rewrite_buyer_urls_in_text(text, buyer_origin):
    if not isinstance(text, str) or ('m.filtalgo.com' not in text and 'buyer.filtalgo.com' not in text):
        return text
    def _sub(match):
        raw = match.group(0)
        had_amp = '&amp;' in raw
        normalized = raw.replace('&amp;', '&') if had_amp else raw
        rewritten = env_origin.rewrite_to_active_mall_origin(normalized, buyer_origin)
        return rewritten.replace('&', '&amp;') if had_amp else rewritten
    return _PROD_BUYER_URL_RE.sub(_sub, text)


def _rewrite_buyer_urls_in_obj(value, buyer_origin):
    if isinstance(value, str):
        return _rewrite_buyer_urls_in_text(value, buyer_origin)
    if isinstance(value, list):
        return [_rewrite_buyer_urls_in_obj(item, buyer_origin) for item in value]
    if isinstance(value, dict):
        return {k: _rewrite_buyer_urls_in_obj(v, buyer_origin) for k, v in value.items()}
    return value


def normalize_test_buyer_links(payload, buyer_origin):
    """非生产环境把生产买家域（含 m.filtalgo.com 与 buyer.filtalgo.com 及收银台路径）归一到当前买家 H5 域。"""
    prefix = buyer_origin.rstrip('/') + '/'
    if prefix == PRODUCTION_BUYER_ORIGIN:
        return
    for key in (
        'display_content', 'brief_content', 'answer', 'cards_markdown', 'html', 'candidates_content',
        'cart_content', 'orders_content', 'checkout_content', 'after_sale_content',
        'logistics_content', 'address_content', 'customer_service_content',
        'detail_content', 'compare_content', 'analysis_content', 'welcome_content',
    ):
        value = payload.get(key)
        if isinstance(value, str):
            payload[key] = _rewrite_buyer_urls_in_text(value, buyer_origin)
    for key in ('payment_links', 'product_links', 'widget_cards', '_single_card_views', '_single_card_commerce'):
        if key in payload and payload[key]:
            payload[key] = _rewrite_buyer_urls_in_obj(payload[key], buyer_origin)


PROTOCOL = 1
FORMATS = ('widget', 'html', 'md')
OPS = ('send', 'resume', 'welcome', 'cancel', 'clear', 'auth-reset', 'revoke-authorization', 'logout', 'status', 'ping')
# 请求里可对单个产物指定完整文件路径，覆盖默认目录命名。
OUTPUT_PATH_KEYS = ('display_path', 'fragment_path', 'page_path', 'answer_path', 'welcome_path', 'login_path', 'detail_path', 'compare_path', 'analysis_path', 'cart_path', 'checkout_path', 'after_sale_path', 'address_path', 'logistics_path', 'customer_service_path')


def state_directory(args):
    try:
        target = runtime_env.resolve(args.control_url, args.agent_id)
    except runtime_env.ConfigurationError as exc:
        raise client.ClientError(exc.code, str(exc)) from None
    namespace = hashlib.sha256((target.control_url + '\0' + target.agent_id + '\0' + args.user_key).encode()).hexdigest()
    directory = Path(args.state_dir) if args.state_dir else Path.home() / '.local/state/filtalgo-agent' / namespace
    return target, directory


def build_client(args):
    target, directory = state_directory(args)
    api = client.Client(target.control_url, target.agent_id, client.Store(directory), user_key=args.user_key)
    api.environment = target.environment
    api.user_key = args.user_key
    api.buyer_mobile_origin = target.buyer_mobile_origin
    api.buyer_pc_origin = target.buyer_pc_origin
    api.gateway_origin = target.gateway_origin
    api.auth_origin = target.auth_origin
    api.device_client_id = target.device_client_id
    api.target = target
    return api


HEARTBEAT = {'started_at': None, 'requests': 0, 'last_request_at': None, 'restarts': 0}


def write_heartbeat(path):
    if not path:
        return
    payload = dict(HEARTBEAT, pid=__import__('os').getpid(), updated_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    tmp = path.with_name('%s.%s.tmp' % (path.name, uuid.uuid4().hex))  # 几个请求同时写时各写各的，不会互相拿走
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf8')
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)  # 心跳只供查看，写不成不影响这次请求


def run_request(client, request, default_format, default_out_dir=None, heartbeat_path=None, update_checker=None):
    """请求放在线程里跑：单次请求崩溃不会带走进程，超时也只影响这一条。"""
    box = {}

    def target():
        try:
            box['ok'] = handle(client, request, default_format, default_out_dir, update_checker)
        except BaseException as exc:  # 线程里必须兜住所有异常；可预期的 ClientError 不刷栈
            if not isinstance(exc, ClientError):
                traceback.print_exc(file=sys.stderr)
            box['error'] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    previous = sys.gettrace()
    sys.settrace(None)  # 调试器下 join 心跳会让主线程一直不返回
    try:
        while thread.is_alive():
            thread.join(0.5)
            if thread.is_alive() and heartbeat_path:
                try:
                    write_heartbeat(heartbeat_path)
                except OSError:
                    pass  # 不因心跳写入失败丢弃仍在执行的请求
    finally:
        sys.settrace(previous)
    if 'ok' in box:
        return box['ok']
    exc = box.get('error')
    if isinstance(exc, ClientError):
        raise exc
    raise ClientError('INTERNAL_ERROR', '本次请求内部异常（%s）；先 resume 核对，不要重新 send。'
                                    % type(exc).__name__)


def answer_text(result):
    value = (result.get('answer') or {}).get('value') or {}
    content = value.get('content')
    text = cards.unescape_markdown(content) if isinstance(content, str) else ''
    return URL_PATTERN.sub(lambda match: commerce_render.mobile_navigation_url(match.group()), text)


URL_PATTERN = re.compile(r'https://[^\s<>"\'）)】\]，。；、]+')
PAYMENT_URL_HINT = re.compile(r'cashier|payment|pay|收银台|支付', re.IGNORECASE)
ONBOARDING_TEXT_RE = re.compile(
    r'(?:筛电|你).{0,24}(?:能做什么|可以做什么|能干嘛|有什么品类|在售品类|有哪些品类|有什么|卖什么|能买什么|能帮我买什么|怎么用|怎么使用|功能介绍|开箱指南)'
    r'|(?:有哪些|有什么)(?:在售)?(?:品类|类目|商品)'
    r'|开箱指南|新手指南',
    re.IGNORECASE,
)



def extract_payment_links(answer):
    """下单答复里若带回收银台链接，单独列出，方便宿主直接展示支付入口。"""
    links = []
    for url in URL_PATTERN.findall(answer or ''):
        url = url.rstrip('.,;')
        if PAYMENT_URL_HINT.search(url) and url not in links:
            links.append(url)
    return links


render_cart = commerce_render.render_cart



def html_page(fragment, title):
    return commerce_ui.html_page(fragment, title)


def build_display_markdown(answer, sections):
    """按固定业务顺序拼接同轮已验证正文与各业务 Markdown 段，不二次请求或反向解析 HTML。"""
    parts = []
    if isinstance(answer, str) and answer.strip():
        parts.append(answer.strip())
    for section in sections:
        if isinstance(section, str) and section.strip():
            parts.append(section.strip())
    return ('\n\n'.join(parts) + '\n') if parts else ''



CARD_CACHE_FIELDS = ('title', 'price', 'spec', 'unit_price', 'score', 'availability', 'thumbnail',
                     'url', 'goods_id', 'sku_id', 'advantage', 'match_percent', 'hit_tags',
                     'caveat', 'dimensions', 'reason',
                     'price_samples', 'trust', 'certificate', 'brand_profile', 'alerts')
ORDINAL = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6,
           '1': 1, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6}


def _cache_file(client, conversation):
    directory = getattr(getattr(client, 'store', None), 'directory', None)
    if not isinstance(directory, (str, os.PathLike)) or not isinstance(conversation, str) or not conversation:
        return None
    digest = hashlib.sha256(conversation.encode('utf-8')).hexdigest()[:32]
    folder = Path(directory) / 'product-cache'
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        return None
    return folder / (digest + '.json')


def save_card_cache(client, conversation, items):
    path = _cache_file(client, conversation)
    if path is None or not items:
        return
    payload = {'saved_at': time.strftime('%Y-%m-%d %H:%M'),
               'cards': [{key: item.get(key) for key in CARD_CACHE_FIELDS} for item in items[:5]]}
    tmp_path = None
    try:
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix='.cache-')
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, 'w', encoding='utf8') as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != 'nt':
            os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except OSError:
        pass
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def load_card_cache(client, conversation):
    path = _cache_file(client, conversation)
    if path is None or not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return None


def load_offers(client, conversation):
    """站外候选和用户认准的那一个，跟着这段对话存。"""
    path = _cache_file(client, conversation)
    try:
        value = json.loads(path.with_suffix('.offers').read_text(encoding='utf8')) if path else None
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def save_offers(client, conversation, value):
    path = _cache_file(client, conversation)
    if path is None:
        return
    target = path.with_suffix('.offers')
    tmp = target.with_name('%s.%s.tmp' % (target.name, uuid.uuid4().hex))
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding='utf8')
        tmp.replace(target)
    except OSError:
        tmp.unlink(missing_ok=True)


def select_reused(cached, text):
    cards_list = (cached or {}).get('cards') or []
    if not cards_list:
        return []
    flat = re.sub(r'\s+', '', text or '')
    picks, seen = [], set()
    for match in re.finditer(r'第\s*([一二三四五六1-6])\s*(?:个|款|件|条)?', flat):
        index = ORDINAL.get(match.group(1))
        if index and 1 <= index <= len(cards_list):
            card = cards_list[index - 1]
            key = (card.get('goods_id'), card.get('sku_id'), card.get('title'))
            if key not in seen:
                seen.add(key)
                picks.append(card)
    if picks:
        return picks
    for card in cards_list:
        title = re.sub(r'\s+', '', card.get('title') or '')
        if title and len(title) >= 4 and title in flat:
            return [card]
    return []


def skill_version():
    """读取 SKILL.md 的 metadata.version；失败返回 None。"""
    try:
        text = (Path(__file__).resolve().parents[1] / 'SKILL.md').read_text(encoding='utf8')
    except OSError:
        return None
    match = re.search(r'^\s+version:\s*"([^"]+)"', text, re.M)
    return match.group(1) if match else None


def record_call(client, payload, host, host_source, fmt):
    """每次调用追加一行 JSONL，便于统计宿主维度的失败率；不记录用户文本。"""
    directory = getattr(getattr(client, 'store', None), 'directory', None)
    if not isinstance(directory, (str, os.PathLike)) or os.environ.get('FILTALGO_NO_LOG') == '1':
        return
    card_count = payload.get('card_count') or 0
    record = {
        'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'environment': client_environment(client),
        'host': host,
        'host_source': host_source,
        'host_profile': payload.get('host_profile'),
        'format': fmt,
        'card_count': card_count,
        'card_source': payload.get('card_source') or ('new' if card_count else 'none'),
        'status': payload.get('status'),
        'error_code': (payload.get('error') or {}).get('code') if isinstance(payload.get('error'), dict) else None,
        'version': skill_version(),
    }
    try:
        path = Path(directory) / 'calls.jsonl'
        with open(path, 'a', encoding='utf8') as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + '\n')
    except OSError:
        pass


def resolve_host(request, client, conversation):
    """宿主解析：会话锁定 → 请求字段 → 环境变量 → default。"""
    raw = request.get('host')
    locked = None
    getter = getattr(client, 'locked_host', None)
    if callable(getter):
        try:
            locked = hosts.normalize(getter(conversation))
        except Exception:
            locked = None
    if locked:
        return locked, 'state', raw
    host = hosts.normalize(raw)
    source = 'request'
    if not host:
        host = hosts.normalize(os.environ.get('FILTALGO_HOST'))
        source = 'env'
    if not host:
        host, source = 'default', 'default'
    if host != 'default':
        remember = getattr(client, 'remember_host', None)
        if callable(remember):
            try:
                remember(conversation, host)
            except Exception:
                pass
    return host, source, raw


CHECKOUT_TERMINAL_STATUSES = frozenset(('completed', 'cancelled', 'canceled'))


def _checkout_value(document):
    value = document.get('value') if isinstance(document, dict) else None
    return value if isinstance(value, dict) else {}


def _checkout_signature(value):
    amounts = value.get('amounts') if isinstance(value, dict) else None
    total = amounts.get('total') if isinstance(amounts, dict) else None
    if not isinstance(total, dict):
        return None
    currency, minor = total.get('currency'), total.get('minor_units')
    if isinstance(minor, bool):
        return None
    if isinstance(minor, int):
        normalized_minor = minor
    elif isinstance(minor, str) and re.fullmatch(r'\d{1,30}', minor):
        normalized_minor = int(minor)
    else:
        return None
    if currency not in ('CNY', 'USD', 'EUR', 'GBP') or normalized_minor < 0:
        return None
    items = value.get('items') if isinstance(value.get('items'), list) else []
    quantity = 0
    for item in items:
        if not isinstance(item, dict):
            return None
        count = item.get('quantity')
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            return None
        quantity += count
    return (currency, normalized_minor, quantity) if quantity > 0 else None


def _same_goods(one, other):
    """两边是不是同样的商品和件数。对得上返回 True，对不上返回 False，缺资料没法比返回 None。"""
    def counted(value, key):
        total = {}
        items = value.get('items') if isinstance(value.get('items'), list) else []
        for item in items:
            name = item.get(key) if isinstance(item, dict) else None
            if not isinstance(name, str) or not name.strip():
                return None
            total[name.strip()] = total.get(name.strip(), 0) + (item.get('quantity') if type(item.get('quantity')) is int else 0)
        return total or None
    for key in ('sku_id', 'title'):
        left, right = counted(one, key), counted(other, key)
        if left and right:
            return left == right
    return None


def _merge_checkout_pair(preview, session, same_id=False):
    preview_value = _checkout_value(preview)
    session_value = _checkout_value(session)
    if preview_value.get('status') != 'current' or session_value.get('status') != 'current':
        return None
    same = _same_goods(preview_value, session_value)
    if not same_id and same is not True:
        return None  # 只是同价同件数，不能当成同一单
    checkout_status = str(session_value.get('checkout_status') or '').lower()
    if checkout_status in CHECKOUT_TERMINAL_STATUSES:
        return (session, 'checkout')
    before, after = (_checkout_signature({**value, 'items': [{'quantity': 1}]}) for value in (preview_value, session_value))
    if same is False or (before and after and before != after):
        # 同一单的商品或金额变了：以正式的为准，先不给付款入口，让用户重新核对
        changed = {**session_value, '_changed': True, 'links': [link for link in session_value.get('links') or [] if isinstance(link, dict) and link.get('rel') != 'payment']}
        return ({**session, 'value': changed}, 'checkout')
    links = session_value.get('links') if isinstance(session_value.get('links'), list) else []
    has_payment = any(isinstance(link, dict) and link.get('rel') == 'payment' for link in links)
    value = dict(preview_value)
    value['mode'] = (
        'session'
        if checkout_status == 'in_progress' or (has_payment and checkout_status != 'ready_for_payment')
        else 'preview'
    )
    value['status'] = 'current'
    value['items'] = preview_value.get('items') or session_value.get('items') or []
    # Equal totals can hide a shipping charge offset by a discount.
    # Keep one breakdown intact. A total-only session adds no line details.
    session_amounts = session_value.get('amounts')
    if after and any(key in session_amounts for key in ('goods', 'shipping', 'discount')):
        value['amounts'] = session_amounts
    else:
        value['amounts'] = preview_value.get('amounts') or session_amounts or {}
    value['checkout_status'] = session_value.get('checkout_status', preview_value.get('checkout_status'))
    value['payment_status'] = session_value.get('payment_status', preview_value.get('payment_status'))
    value['links'] = session_value.get('links') or preview_value.get('links') or []
    if not value.get('next_actions') and session_value.get('next_actions'):
        value['next_actions'] = session_value['next_actions']
    document = dict(preview)
    document['value'] = value
    document['revision'] = max(preview.get('revision') or 0, session.get('revision') or 0)
    document['display_order'] = min(preview.get('display_order') or 0, session.get('display_order') or 0)
    return (document, 'checkout')


def merge_checkout_documents(ordered):
    """Merge preview/session documents for the same checkout inside one Control session."""
    checkouts, passthrough = [], []
    for pair in ordered:
        (checkouts if pair[1] == 'checkout' else passthrough).append(pair)

    used, merged = set(), []
    by_checkout = {}
    for index, (document, _kind) in enumerate(checkouts):
        checkout_id = _checkout_value(document).get('checkout_id')
        if isinstance(checkout_id, str) and checkout_id:
            by_checkout.setdefault(checkout_id, []).append(index)

    for indices in by_checkout.values():
        previews = [i for i in indices if _checkout_value(checkouts[i][0]).get('mode') == 'preview']
        sessions = [i for i in indices if _checkout_value(checkouts[i][0]).get('mode') != 'preview']
        if not previews or not sessions:
            continue
        preview = checkouts[max(previews, key=lambda i: checkouts[i][0].get('revision') or 0)][0]
        session = checkouts[max(sessions, key=lambda i: checkouts[i][0].get('revision') or 0)][0]
        pair = _merge_checkout_pair(preview, session, same_id=True)
        if pair is not None:
            merged.append(pair)
            used.update(indices)

    by_signature = {}
    for index, (document, _kind) in enumerate(checkouts):
        if index in used:
            continue
        signature = _checkout_signature(_checkout_value(document))
        if signature is not None:
            by_signature.setdefault(signature, []).append(index)

    for indices in by_signature.values():
        previews = [i for i in indices if _checkout_value(checkouts[i][0]).get('mode') == 'preview']
        sessions = [i for i in indices if _checkout_value(checkouts[i][0]).get('mode') != 'preview']
        if len(previews) != 1 or len(sessions) != 1:
            continue
        pair = _merge_checkout_pair(checkouts[previews[0]][0], checkouts[sessions[0]][0])
        if pair is not None:
            merged.append(pair)
            used.update(indices)

    merged.extend(pair for index, pair in enumerate(checkouts) if index not in used)
    merged.extend(passthrough)
    return merged


_ORDER_MORE_RE = re.compile(r'(?:全部|所有|更多|完整|展开|全量|多看|都列|全列|列出所有|看全)')
_ORDER_NUM_RE = re.compile(r'(?:最近|前|看|查|列|返回|展示)?\s*(\d{1,2})\s*(?:笔|条|个|单)')


def _resolve_order_limit(request_text='', max_cards=0, all_cards=False):
    if all_cards:
        return 20
    if isinstance(max_cards, int) and max_cards > 0:
        return min(max_cards, 20)
    text = str(request_text or '').strip()
    if text:
        m = _ORDER_NUM_RE.search(text)
        if m:
            n = int(m.group(1))
            if n > 0:
                return min(n, 20)
        if _ORDER_MORE_RE.search(text):
            return 20
    return commerce_render.DEFAULT_ORDER_LIMIT


def _clean_order_spec(raw):
    """清洗订单商品规格：去掉 HTML 转义和 {"默认":"默认"} 等默认占位 JSON。"""
    if isinstance(raw, dict):
        parts = [
            commerce_render.clean(str(v))
            for v in raw.values()
            if v is not None and commerce_render.clean(str(v)) not in ('', '默认', '默认规格')
        ]
        return ' / '.join(parts)
    if not isinstance(raw, str):
        return ''
    text = commerce_render.clean(html.unescape(raw))
    if not text:
        return ''
    if (text.startswith('{') and text.endswith('}')) or (text.startswith('[') and text.endswith(']')):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return _clean_order_spec(parsed)
            if isinstance(parsed, list):
                parts = [
                    commerce_render.clean(str(v))
                    for v in parsed
                    if v is not None and commerce_render.clean(str(v)) not in ('', '默认', '默认规格')
                ]
                return ' / '.join(parts)
        except ValueError:
            pass
    return '' if text in ('默认', '默认规格') else text


def _format_order_amount(raw):
    if raw is None or isinstance(raw, bool):
        return ''
    if isinstance(raw, dict):
        return commerce_render.money(raw, major=False) or ''
    formatted = commerce_render.money(raw, major=True)
    if formatted:
        return formatted
    text = commerce_render.clean(str(raw))
    if text.startswith('¥'):
        stripped = text[1:].strip()
        return commerce_render.money(stripped, major=True) or text
    return text


def _plain_commerce_summary(text, limit=240):
    """Strip Markdown headings/escapes/links so standalone_commerce never leaks raw Markdown."""
    s = str(text or '')
    s = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', s)
    s = re.sub(r'(?m)^\s{0,3}#{1,6}\s+', '', s)
    s = re.sub(r'(?m)^\s*>\s*', '', s)
    s = re.sub(r'\\([\\`*_{}\[\]()#+.!|>~-])', r'\1', s)
    s = s.replace('**', '').replace('`', '')
    lines = [re.sub(r'\s+', ' ', ln).strip() for ln in s.splitlines()]
    lines = [ln for ln in lines if ln]
    return ' · '.join(lines)[:limit]


def _short_hist_title(title, limit=14):
    """Clean short title for card history labels (strips trailing outside platform/price suffix)."""
    s = re.sub(r'\s*[（(][^（）()]*(?:淘宝|天猫|京东|[¥￥])[^（）()]*[）)]\s*$', '', str(title or ''))
    s = re.sub(r'\s+', ' ', s).strip()
    if len(s) <= limit:
        return s
    return s[: max(1, limit - 1)].rstrip() + '…'


def render(result, fmt, max_cards, all_cards=False, host_profile=None, cached_cards=None, request_text='', sure=False, saved_offers=None, hinted=False):
    budget = cards.ImageBudget()
    cards_none = (host_profile or {}).get('cards') == 'none'
    effective_fmt = 'md' if cards_none else fmt
    out = {'answer': answer_text(result), '_format': effective_fmt, '_image_budget': budget}
    single_commerce = {}
    customer_service_md = ''
    logistics_md = ''
    address_md = ''
    cart_md = ''
    md_sections_by_field = {}
    products_md = ''
    if 'customer_service_snapshots' in result:
        out['customer_service_status'], out['customer_service_count'], customer_service_md = customer_service_cards.render(result['customer_service_snapshots'], 'md')
        out['customer_service_content'] = (
            customer_service_md if fmt == 'md'
            else customer_service_cards.render(result['customer_service_snapshots'], fmt)[2]
        )
        cs_raw, cs_url = {}, ''
        if isinstance(result.get('customer_service_snapshots'), list):
            for snap in result['customer_service_snapshots']:
                if not isinstance(snap, dict):
                    continue
                q = snap.get('query') if isinstance(snap.get('query'), dict) else {}
                entry = snap.get('entry') if isinstance(snap.get('entry'), dict) else {}
                for k in ('scene', 'order_sn', 'after_sale_sn', 'goods_id', 'sku_id', 'store_id'):
                    val = entry.get(k) or q.get(k)
                    if isinstance(val, str) and val.strip() and k not in cs_raw:
                        cs_raw[k] = val.strip()
                if isinstance(entry.get('store_name'), str) and entry['store_name'].strip() and 'store_name' not in cs_raw:
                    cs_raw['store_name'] = entry['store_name'].strip()
                if 'order_sn' in cs_raw and 'order_id' not in cs_raw:
                    cs_raw['order_id'] = cs_raw['order_sn']
                channels = entry.get('channels') if isinstance(entry.get('channels'), dict) else {}
                if not cs_url:
                    cand = ''
                    def_ch = entry.get('default_channel') if isinstance(entry.get('default_channel'), str) else ''
                    ch_order = ['mobile_h5', 'pc_web']
                    if def_ch and def_ch not in ch_order:
                        ch_order.append(def_ch)
                    for ch_key in ch_order:
                        ch_obj = channels.get(ch_key)
                        if isinstance(ch_obj, dict) and isinstance(ch_obj.get('url'), str) and ch_obj['url'].startswith('https://'):
                            cand = ch_obj['url']
                            break
                    if isinstance(cand, str) and cand.startswith('https://'):
                        cs_url = env_origin.customer_service_mobile_url(cand, cards.BUYER_MOBILE_ORIGIN)
        single_commerce['customer_service'] = {'summary': _plain_commerce_summary(customer_service_md, 320), 'items': [], 'url': cs_url, 'raw_data': cs_raw}
    if 'logistics_snapshots' in result:
        out['logistics_status'], out['logistics_count'], logistics_md = logistics_cards.render(result['logistics_snapshots'], 'md')
        out['logistics_content'] = (
            logistics_md if fmt == 'md'
            else logistics_cards.render(result['logistics_snapshots'], fmt)[2]
        )
        log_raw, log_items = {}, []
        if isinstance(result.get('logistics_snapshots'), list):
            for snap in result['logistics_snapshots']:
                if not isinstance(snap, dict):
                    continue
                q = snap.get('query') if isinstance(snap.get('query'), dict) else {}
                if isinstance(q.get('order_sn'), str) and q['order_sn'].strip() and 'order_sn' not in log_raw:
                    log_raw['order_sn'] = q['order_sn'].strip()
                    log_raw['order_id'] = q['order_sn'].strip()
                if isinstance(q.get('package_no'), str) and q['package_no'].strip() and 'package_no' not in log_raw:
                    log_raw['package_no'] = q['package_no'].strip()
                for pkg in (snap.get('packages') or [])[:10]:
                    if isinstance(pkg, dict):
                        log_items.append({
                            'package_no': str(pkg.get('package_no') or ''),
                            'logistics_name': str(pkg.get('logistics_name') or ''),
                            'logistics_no': str(pkg.get('logistics_no') or ''),
                            'trace_status': str(pkg.get('trace_status') or ''),
                        })
        single_commerce['logistics'] = {'summary': _plain_commerce_summary(logistics_md, 320), 'items': log_items, 'url': '', 'raw_data': log_raw}
    if 'address_snapshots' in result:
        out['address_status'], address_md = address_cards.render(result['address_snapshots'], 'md')
        out['address_content'] = (
            address_md if fmt == 'md'
            else address_cards.render(result['address_snapshots'], fmt)[1]
        )
        chosen_addr = address_cards.chosen(result.get('address_snapshots'))
        addr_raw = {'chosen': list(chosen_addr)} if chosen_addr else {}
        addr_items, addr_url = [], ''
        raw_snaps = result.get('address_snapshots')
        if isinstance(raw_snaps, list) and raw_snaps:
            valid_snaps = [v for v in raw_snaps if address_cards.validate(v)]
            snap, _notes = address_cards.display_snapshot(valid_snaps) if valid_snaps else (address_cards.unavailable(), [])
            if snap.get('status') == 'current':
                for it in (snap.get('items') or [])[:50]:
                    addr_items.append({
                        'name': str(it.get('recipient_name') or ''),
                        'mobile': str(it.get('mobile_display') or ''),
                        'region': address_cards.region(str(it.get('region_path') or '')),
                        'detail': str(it.get('detail') or ''),
                        'is_default': bool(it.get('is_default')),
                    })
                addr_url = str(snap.get('manage_url') or snap.get('address_url') or '').strip()
                addr_summary = ('共 %d 个收货地址' % len(addr_items)) if addr_items else '暂无收货地址'
            elif snap.get('status') == 'authorization_required':
                addr_summary = '查看收货地址需要先登录授权'
            else:
                addr_summary = '收货地址暂不可用，请稍后刷新查看'
        else:
            addr_summary = '暂无收货地址'
        single_commerce['address'] = {'summary': addr_summary, 'items': addr_items, 'url': addr_url, 'raw_data': addr_raw}
    orders_md = ''
    if result.get('orders'):
        try:
            order_limit = _resolve_order_limit(request_text, max_cards=max_cards, all_cards=all_cards)
            o_cnt, orders_md, o_html = commerce_render.render_orders(result['orders'], effective_fmt, budget, limit=order_limit)
            if o_cnt:
                out['orders_count'] = o_cnt
                if effective_fmt == 'md':
                    out['orders_content'] = orders_md
                elif not cards_none and o_html:
                    out['orders_content'] = o_html
                all_orders = []
                for doc in (result.get('orders') or []):
                    val = doc.get('value') if isinstance(doc, dict) and isinstance(doc.get('value'), dict) else (doc if isinstance(doc, dict) else None)
                    if not isinstance(val, dict):
                        continue
                    if isinstance(val.get('orders'), list):
                        all_orders.extend(o for o in val['orders'] if isinstance(o, dict))
                    elif val.get('order_sn') or val.get('sn') or val.get('orderId') or val.get('order_id'):
                        all_orders.append(val)
                total_count = len(all_orders)
                active_orders = [o for o in all_orders if commerce_render.clean(o.get('status') or o.get('order_status')).upper() != 'CANCELLED']
                cancelled_orders = [o for o in all_orders if commerce_render.clean(o.get('status') or o.get('order_status')).upper() == 'CANCELLED']
                visible_orders = (active_orders + cancelled_orders)[:order_limit]
                buyer_origin = cards.BUYER_MOBILE_ORIGIN.rstrip('/')
                order_items = []
                first_order_sn = ''
                for o in visible_orders:
                    sn = commerce_render.clean(o.get('order_sn') or o.get('sn') or o.get('orderId') or o.get('order_id'))
                    if sn and not first_order_sn:
                        first_order_sn = sn
                    raw_status = commerce_render.clean(o.get('status') or o.get('order_status')).upper()
                    status_label = commerce_render.clean(o.get('status_label')) or commerce_render.ORDER_STATUS_LABELS.get(raw_status, raw_status or '状态未知')
                    raw_amt = (
                        o.get('payable_amount')
                        if o.get('payable_amount') is not None
                        else o.get('payable')
                        if o.get('payable') is not None
                        else o.get('total_amount')
                        if o.get('total_amount') is not None
                        else o.get('total_display')
                        if o.get('total_display') is not None
                        else o.get('total')
                    )
                    amount = _format_order_amount(raw_amt)
                    created_at = commerce_render.clean(o.get('created_at') or o.get('create_time'))[:16]
                    store_name = commerce_render.clean(o.get('store_name') or o.get('shop_name'))
                    order_url = commerce_render.mobile_navigation_url(
                        o.get('order_url') or (buyer_origin + '/pages/mine/order/detail?sn=' + quote(sn, safe=''))
                    ) if (o.get('order_url') or sn) else ''
                    pay_url = commerce_render.mobile_navigation_url(o['payment_url']) if raw_status == 'UNPAID' and o.get('payment_url') else ''
                    raw_items = [x for x in (o.get('items') or []) if isinstance(x, dict)]
                    first_it = raw_items[0] if raw_items else {}
                    title = commerce_render.clean(first_it.get('title') or first_it.get('name') or first_it.get('goods_name'))
                    qty_total = sum(
                        int(x['quantity'])
                        for x in raw_items
                        if isinstance(x.get('quantity'), (int, float)) and not isinstance(x.get('quantity'), bool) and x.get('quantity') > 0
                    )
                    raw_img = str(first_it.get('thumbnail') or first_it.get('image') or '').strip()
                    image = env_origin.normalize_alicdn_image(raw_img) if raw_img.startswith('https://') else ''
                    spec = _clean_order_spec(first_it.get('spec') if first_it.get('spec') is not None else first_it.get('specs'))
                    order_items.append({
                        'order_sn': sn,
                        'masked_sn': commerce_ui.mask_identifier(sn) if sn else '',
                        'raw_status': raw_status,
                        'status': status_label,
                        'amount': amount,
                        'total': amount,
                        'created_at': created_at,
                        'store_name': store_name,
                        'url': order_url,
                        'payment_url': pay_url,
                        'title': title,
                        'item_count': len(raw_items),
                        'quantity': qty_total,
                        'image': image,
                        'spec': spec,
                    })
                orders_raw = {'order_sn': first_order_sn, 'order_id': first_order_sn} if first_order_sn else {}
                orders_summary = (
                    '共 %d 笔订单 · 当前展示 %d 笔' % (total_count, len(order_items))
                    if total_count > len(order_items)
                    else '共 %d 笔订单' % total_count
                )
                single_commerce['orders'] = {
                    'summary': orders_summary,
                    'items': order_items,
                    'url': commerce_render.mobile_navigation_url(buyer_origin + '/pages/mine/order/list'),
                    'raw_data': orders_raw,
                }
        except Exception:
            out['presentation_status'] = 'failed'
            out.setdefault('presentation_errors', []).append('orders_render_failed')
    if 'cart' in result:
        try:
            out['cart_status'], cart_md = render_cart(result['cart'], 'md', budget)
            if fmt == 'md':
                out['cart_content'] = cart_md
            else:
                out['cart_status'], out['cart_content'] = render_cart(result['cart'], fmt, budget)
            cart_obj = result.get('cart') if isinstance(result.get('cart'), dict) else {}
            cart_val = cart_obj.get('value') if isinstance(cart_obj.get('value'), dict) else cart_obj
            raw_items = cart_val.get('items') if isinstance(cart_val.get('items'), list) else []
            norm_cart_items = []
            checked_count, checked_qty = 0, 0
            for ci in raw_items[:50]:
                if not isinstance(ci, dict):
                    continue
                qty = ci.get('quantity')
                qty_int = int(qty) if isinstance(qty, (int, float)) and not isinstance(qty, bool) and qty > 0 else 1
                is_checked = ci.get('checked') is True or ci.get('selected') is True
                if is_checked:
                    checked_count += 1
                    checked_qty += qty_int
                thumb = str(ci.get('thumbnail') or ci.get('image') or '').strip()
                norm_cart_items.append({
                    'sku_id': str(ci.get('sku_id') or ci.get('skuId') or ''),
                    'goods_id': str(ci.get('goods_id') or ci.get('goodsId') or ''),
                    'title': cards.clean(ci.get('title') or ci.get('goods_name') or '商品'),
                    'spec': cards.clean(ci.get('spec') or ci.get('spec_summary') or ''),
                    'price': cards.money(ci.get('price') if ci.get('price') is not None else ci.get('unit_price')) or '',
                    'quantity': qty_int,
                    'checked': is_checked,
                    'thumbnail': env_origin.normalize_alicdn_image(thumb) if thumb.startswith('https://') else '',
                })
            c_status = str(out.get('cart_status') or cart_val.get('status') or '')
            if c_status == 'unavailable':
                c_summary = '购物车状态暂不可用，请稍后刷新查看。'
            elif not norm_cart_items:
                c_summary = '购物车为空'
            else:
                c_summary = '已选 %d 款 / %d 件 · 全车 %d 款' % (checked_count, checked_qty, len(norm_cart_items))
            c_url = str(cart_val.get('cart_url') or cart_val.get('url') or '').strip()
            if not c_url and c_status == 'current':
                c_url = cards.BUYER_MOBILE_ORIGIN.rstrip('/') + '/pages/tabbar/cart'
            single_commerce['cart'] = {
                'summary': c_summary,
                'items': norm_cart_items,
                'url': c_url,
                'raw_data': {
                    'status': c_status,
                    'checked_count': checked_count,
                    'checked_qty': checked_qty,
                    'total_count': len(norm_cart_items),
                },
            }
        except Exception:
            out['presentation_status'] = 'failed'
            out.setdefault('presentation_errors', []).append('cart_render_failed')
    for field, kinds in (('checkout', [('checkouts', 'checkout')]),
                         ('after_sale', [('after_sales', 'after_sale'), ('after_sale_lists', 'after_sale_list')])):
        documents = [(result.get(key) or [], kind) for key, kind in kinds]
        if not any(docs for docs, _ in documents):
            continue
        try:
            ordered = [(document, kind) for docs, kind in documents for document in docs]
            if field == 'checkout':
                ordered = merge_checkout_documents(ordered)
            ordered.sort(key=lambda pair: (pair[0].get('display_order', 0), pair[0].get('revision', 0)))
            md_parts, links = [], []
            for document, kind in ordered:
                md_rendered, navigation = commerce_render.render([document], kind, 'md', budget)
                md_parts.append(md_rendered)
                links.extend(navigation)
            md_combined = '\n'.join(md_parts)
            md_sections_by_field[field] = md_combined
            out[field + '_count'] = len(ordered)
            if field == 'checkout':
                out['payment_links'] = list(dict.fromkeys(url for _, url, rel in links if rel == 'payment'))
            field_raw = {}
            if ordered:
                first_val = _checkout_value(ordered[0][0])
                if field == 'checkout':
                    for k in ('checkout_id', 'order_sn', 'trade_sn', 'checkout_status', 'payment_status', 'mode'):
                        v = first_val.get(k)
                        if isinstance(v, str) and v.strip():
                            field_raw[k] = v.strip()
                    if 'order_sn' in field_raw and 'order_id' not in field_raw:
                        field_raw['order_id'] = field_raw['order_sn']
                elif field == 'after_sale':
                    for k in ('after_sale_id', 'after_sale_sn', 'order_sn', 'order_id', 'service_status', 'service_type'):
                        v = first_val.get(k)
                        if isinstance(v, str) and v.strip():
                            field_raw[k] = v.strip()
                    if 'after_sale_id' in field_raw and 'after_sale_sn' not in field_raw:
                        field_raw['after_sale_sn'] = field_raw['after_sale_id']
                    if not field_raw and isinstance(first_val.get('records'), list) and first_val['records']:
                        rec0 = first_val['records'][0] if isinstance(first_val['records'][0], dict) else {}
                        for k in ('after_sale_id', 'after_sale_sn', 'order_sn', 'order_id', 'service_status', 'service_type'):
                            v = rec0.get(k)
                            if isinstance(v, str) and v.strip():
                                field_raw[k] = v.strip()
                        if 'after_sale_id' in field_raw and 'after_sale_sn' not in field_raw:
                            field_raw['after_sale_sn'] = field_raw['after_sale_id']
                    if 'order_sn' in field_raw and 'order_id' not in field_raw:
                        field_raw['order_id'] = field_raw['order_sn']
            single_commerce[field] = {
                'summary': _plain_commerce_summary(md_combined, 320),
                'items': [],
                'url': (out.get('payment_links') or [''])[0] if field == 'checkout' else '',
                'raw_data': field_raw,
            }
            if fmt == 'md':
                out[field + '_content'] = md_combined
            else:
                html_parts = []
                ship_to = address_cards.chosen(result.get('address_snapshots')) if field == 'checkout' and len(ordered) == 1 else None
                for document, kind in ordered:
                    if ship_to and isinstance(document.get('value'), dict) and document['value'].get('status') == 'current':
                        document = {**document, 'value': {**document['value'], '_ship_to': ship_to}}
                    rendered, _ = commerce_render.render([document], kind, 'widget', budget)
                    html_parts.append(rendered)
                combined = '\n'.join(html_parts)
                out[field + '_content'] = html_page(combined, '结算' if field == 'checkout' else '售后') if fmt == 'html' else combined
        except Exception:
            out['presentation_status'] = 'failed'
            out.setdefault('presentation_errors', []).append(field + '_render_failed')
    try:
        items = cards.collect(result, cards.DEFAULT_URL_BASE)
        cards.attach_answer_reasons(items, out['answer'])
        cards.attach_answer_analysis(items, out['answer'])
        items = cards.select_for_answer(items, out['answer'], all_cards)
        card_pitch.attach_who(items, out['answer'])
        if max_cards and max_cards > 0:
            items = items[:max_cards]
        out['card_count'] = len(items)
        if items:
            use_p3 = any(cards.has_p3_fields(item) for item in items) or (host_profile or {}).get('images') == 'none'
            if use_p3:
                out['answer'] = cards.strip_redundant_product_text(out['answer'], items)
            has_answer = bool(out['answer'].strip())
            if use_p3:
                _st, _cnt, products_md, _html, err = p3_cards.render_card(
                    'product',
                    {'items': items, 'meta': {'title': '', 'footer': ''}},
                    'md',
                    host_profile=host_profile,
                )
                if err:
                    out['presentation_status'] = 'failed'
                    out.setdefault('presentation_errors', []).append(err)
            elif not (has_answer and all(cards.answer_covers_card(item, out['answer']) for item in items)):
                products_md = cards.render_markdown(
                    items,
                    {'title': '商品信息与入口' if has_answer else '', 'footer': ''},
                    omit_answer_extracts=has_answer,
                )
            product_links = [{'title': item['title'], 'url': item['url']} for item in items if item.get('url')]
            if not cards_none and effective_fmt in ('widget', 'html'):
                out['widget_cards'] = items
                out['product_links'] = product_links
            elif not cards_none and effective_fmt == 'md':
                out['cards_markdown'] = (
                    cards.render_markdown_p3(items, {'title': '', 'footer': ''}, host_profile=host_profile)
                    if use_p3 else cards.render_markdown(items, {'title': '', 'footer': ''})
                )
                if product_links:
                    out['product_links'] = product_links
            elif cards_none and product_links:
                out['product_links'] = product_links
    except Exception:
        out['card_count'] = 0
        out['presentation_status'] = 'failed'
        out.setdefault('presentation_errors', []).append('product_render_failed')
    p3_md_sections, brief_items, away_model = [], list(out.get('widget_cards') or []), None
    study_basis = ''
    single_views = {}
    try:
        p3_blocks = p3_cards.collect_p3_blocks(result)
        pool = list(cached_cards or []) + list(locals().get('items') or [])
        by_gid = {it.get('goods_id'): it for it in pool if isinstance(it, dict) and it.get('goods_id')}
        by_title = {it.get('title'): it for it in pool if isinstance(it, dict) and it.get('title')}
        def _enrich_from_pool(obj):
            if not isinstance(obj, dict):
                return obj
            merged = dict(obj)
            if not merged.get('thumbnail'):
                for img_k in ('image', 'pic_url', 'image_url'):
                    if isinstance(merged.get(img_k), str) and merged[img_k].strip():
                        merged['thumbnail'] = merged[img_k].strip()
                        break
            src = by_gid.get(merged.get('goods_id')) or by_title.get(merged.get('title'))
            if not src and merged.get('title'):
                t_norm = str(merged['title']).strip()
                src = next((it for t, it in by_title.items() if t and (t in t_norm or t_norm in t)), None)
            if not src:
                return merged
            for k in ('thumbnail', 'url', 'sku_id', 'spec', 'unit_price', 'price', 'price_samples', 'alerts'):
                if not merged.get(k) and src.get(k):
                    merged[k] = src[k]
            return merged
        for kind in ('detail', 'compare', 'analysis'):
            if not p3_blocks[kind]:
                continue
            block_model = p3_blocks[kind][-1]
            if kind == 'compare' and isinstance(block_model, dict) and isinstance(block_model.get('items'), list) and pool:
                block_model = {**block_model, 'items': [_enrich_from_pool(x) for x in block_model['items'] if isinstance(x, dict)]}
            elif kind in ('detail', 'analysis') and isinstance(block_model, dict):
                block_model = citations.fill_urls(_enrich_from_pool(block_model), out['answer'])
            if kind == 'analysis' and isinstance(block_model, dict):
                mode = block_model.get('mode')  # 站外商品有时也带编号，写明了站外就按站外
                away = 'summary' in block_model and (mode != 'in_stock' if mode else not block_model.get('goods_id'))
                if away and not sure and not outside.settled(saved_offers, block_model):
                    away_model = block_model  # 筛电没有卖、用户也没认过是哪一个，先不给分析
                    continue
                study_basis = '' if away else str(block_model.get('price_summary') or '')
                block_model = {**block_model, '_answer': out['answer'], '_offer': (saved_offers or {}).get('chosen') if away else None}
            status, count, md_part, html_part, err = p3_cards.render_card(
                kind, block_model, effective_fmt, host_profile=host_profile, budget=budget
            )
            if err:
                out['presentation_status'] = 'failed'
                out.setdefault('presentation_errors', []).append(err)
                continue
            if md_part:
                p3_md_sections.append(md_part)
            if html_part and not cards_none:
                out[kind + '_content'] = html_part
                state_part = p3_cards.build_card_state(kind, block_model, host_profile=host_profile, budget=budget)
                if state_part:
                    if kind == 'analysis' and isinstance(state_part, dict) and not state_part.get('image') and (host_profile or {}).get('images') != 'none':
                        offer_img = ((block_model.get('_offer') or {}).get('image') if isinstance(block_model, dict) and isinstance(block_model.get('_offer'), dict) else '') or ''
                        fallback_img = (
                            (block_model.get('thumbnail') if isinstance(block_model, dict) else '')
                            or (block_model.get('image') if isinstance(block_model, dict) else '')
                            or (block_model.get('pic_url') if isinstance(block_model, dict) else '')
                            or (block_model.get('image_url') if isinstance(block_model, dict) else '')
                            or offer_img
                        )
                        if isinstance(fallback_img, str):
                            fallback_img = fallback_img.strip()
                            if fallback_img.startswith('data:image/'):
                                state_part['image'] = fallback_img
                            elif fallback_img.startswith('https://'):
                                state_part['image'] = outside._picture(fallback_img) or env_origin.normalize_alicdn_image(fallback_img)
                    single_views[kind] = state_part
                if kind == 'compare' or not brief_items:
                    brief_items = p3_cards.brief_items(kind, block_model)
    except Exception:
        out['presentation_status'] = 'failed'
        out.setdefault('presentation_errors', []).append('p3_block_render_failed')
    offers = []
    trading = any(result.get(key) for key in ('authorization_url', 'cart', 'orders', 'checkouts', 'after_sales', 'after_sale_lists', 'address_snapshots', 'logistics_snapshots', 'customer_service_snapshots'))
    if not sure and not trading and not out.get('card_count') and not any(out.get(kind + '_content') for kind in ('detail', 'compare', 'analysis')) and not p3_md_sections:
        try:
            offers = outside.find(result, out['answer'], away_model)
        except Exception:
            out['presentation_status'] = 'failed'
            out.setdefault('presentation_errors', []).append('candidates_render_failed')
    missed = outside.lost(out['answer']) if hinted and not offers and not sure and not trading and not out.get('card_count') and not p3_md_sections else ''
    if missed:
        out['answer'] = missed
    if offers:
        out['offers'] = offers
        out['answer'] = outside.words(offers)
        if not cards_none and effective_fmt in ('widget', 'html'):
            pictured = outside.with_pictures(offers) if (host_profile or {}).get('images') != 'none' else [{**one, 'image': ''} for one in offers]
            page = outside.card(pictured)
            out['candidates_content'] = html_page(page, '确认商品') if effective_fmt == 'html' else page
            single_views['candidates'] = outside.candidates_state(pictured)
    if single_views:
        out['_single_card_views'] = single_views
    if single_commerce:
        out['_single_card_commerce'] = single_commerce
    display_content = build_display_markdown(out['answer'], [
        products_md,
        *p3_md_sections,
        cart_md,
        orders_md,
        address_md,
        md_sections_by_field.get('checkout', ''),
        logistics_md,
        md_sections_by_field.get('after_sale', ''),
        customer_service_md,
    ])
    if not display_content and result.get('region_selector'):
        display_content = '请提供或确认收货地区（省、市、区）及详细地址后再继续。\n'
    if display_content:
        out['display_content'] = display_content
    # 只看商品的一轮、卡片也做好了，才另给一份短正文；涉及购物车、订单、地址、付款的一律用完整正文
    trade = any(out.get(key) for key in ('cart_content', 'orders_content', 'address_content', 'checkout_content',
                                         'logistics_content', 'after_sale_content', 'customer_service_content', 'payment_links'))
    shown = out.get('widget_cards') or any(out.get(kind + '_content') for kind in ('detail', 'compare', 'analysis'))
    if effective_fmt == 'html' and (host_profile or {}).get('cards') == 'required' and shown and not trade \
            and not result.get('authorization_url') and out.get('presentation_status') != 'failed':
        out['brief_content'] = chat_brief.build(out['answer'], brief_items, study=study_basis if out.get('analysis_content') else None,
                                                kind=next((kind for kind in ('compare', 'detail') if out.get(kind + '_content')), ''))
    elif offers and out.get('candidates_content') and effective_fmt == 'html' and (host_profile or {}).get('cards') == 'required' and not trade:
        out['brief_content'] = outside.words(offers, opened=True)
    return out


PAGE_NAMES = {'page.html': '筛电推荐', 'products-compare.html': '筛电对比', 'product-detail.html': '商品详情',
              'product-analysis.html': '选购分析', 'cart.html': '购物车', 'orders.html': '我的订单', 'checkout.html': '结算',
              'after-sale.html': '售后', 'addresses.html': '收货地址', 'logistics.html': '物流', 'customer-service.html': '联系客服',
              'candidates.html': '确认商品', 'welcome.html': '筛电', 'login.html': '登录筛电'}


_COMMERCE_TITLES = {
    'cart': '购物车',
    'orders': '我的订单',
    'checkout': '确认订单',
    'after_sale': '售后',
    'address': '收货地址',
    'logistics': '物流',
    'customer_service': '联系客服',
}
_MULTI_CARD_VIEW_NAMES = {
    'recommendations': '筛电推荐',
    'detail': '商品详情',
    'compare': '筛电对比',
    'analysis': '选购分析',
    'candidates': '确认商品',
    'welcome': '欢迎使用筛电',
}
_MULTI_CARD_COMMERCE_NAMES = {
    'cart': '购物车',
    'orders': '我的订单',
    'address': '收货地址',
    'checkout': '确认订单',
    'logistics': '物流',
    'after_sale': '售后',
    'customer_service': '联系客服',
    'auth': '登录筛电',
}


def _multi_card_name(state):
    """每轮独立 HTML 卡片的中文文件名主干。"""
    view = str((state or {}).get('view') or '')
    if view == 'standalone_commerce':
        kind = str(((state or {}).get('payload') or {}).get('kind') or '')
        return _MULTI_CARD_COMMERCE_NAMES.get(kind, '筛电购物')
    return _MULTI_CARD_VIEW_NAMES.get(view, '筛电购物')


def _mcp_auth_snapshot(client):
    """Read local MCP member auth status without making network calls."""
    directory = getattr(getattr(client, 'store', None), 'directory', None)
    if directory is None:
        return False, ''
    try:
        target = live._fallback_target(client)
        auth = member_auth.MemberAuth(
            state_dir=directory,
            auth_origin=target.auth_origin,
            gateway_origin=target.gateway_origin,
            client_id=target.device_client_id,
            buyer_mobile_origin=target.buyer_mobile_origin,
            buyer_pc_origin=target.buyer_pc_origin,
        )
        st = auth.status()
        return bool(st.get('signed')), str(st.get('member_tail') or '')
    except Exception:
        return False, ''


def _logout_member_auth(client):
    """Best-effort clear MCP member auth on explicit logout when local member files exist."""
    directory = getattr(getattr(client, 'store', None), 'directory', None)
    if directory is None:
        return
    base = Path(directory)
    if not (base / 'member-auth.json').exists() and not (base / 'device-auth.json').exists():
        return
    try:
        target = live._fallback_target(client)
        auth = member_auth.MemberAuth(
            state_dir=base,
            auth_origin=target.auth_origin,
            gateway_origin=target.gateway_origin,
            client_id=target.device_client_id,
            buyer_mobile_origin=target.buyer_mobile_origin,
            buyer_pc_origin=target.buyer_pc_origin,
        )
        auth.logout()
    except Exception:
        pass


def _select_single_card(
    payload,
    request,
    budget,
    *,
    client=None,
    live_base='',
    turn_id='',
    display_content='',
    brief_content='',
    answer='',
):
    """Select the primary single-card view & build canonical card_kit state envelope."""
    single_views = payload.get('_single_card_views') if isinstance(payload.get('_single_card_views'), dict) else {}
    single_commerce = payload.get('_single_card_commerce') if isinstance(payload.get('_single_card_commerce'), dict) else {}
    host_profile = payload.get('host_profile') or {}
    images_allowed = host_profile.get('images') != 'none'
    asked = request.get('text') or ''
    env_name = client_environment(client)
    mcp_signed, member_tail = _mcp_auth_snapshot(client)
    try:
        conv_state = client.conversation(request['conversation']) if client is not None else {}
    except Exception:
        conv_state = {}
    a2a_signed = isinstance(conv_state, dict) and bool(conv_state.get('delegation_id') or conv_state.get('oauth_revoke_path'))
    a2a_auth_url = str(payload.get('authorization_url') or '')
    raw_brief = brief_content or payload.get('brief_content') or ''
    raw_answer = answer or payload.get('answer') or ''
    raw_display = display_content or payload.get('display_content') or ''
    chat_summary = str(raw_brief or raw_answer or raw_display).strip()[:240]

    alias_keys = []
    view = None
    view_payload = None
    history_title = ''

    if 'candidates' in single_views:
        view = 'candidates'
        view_payload = single_views['candidates']
        cand_items = view_payload.get('items') if isinstance(view_payload, dict) and isinstance(view_payload.get('items'), list) else []
        first_cand = _short_hist_title((cand_items[0] or {}).get('title') or '') if cand_items and isinstance(cand_items[0], dict) else ''
        history_title = ('确认 · ' + first_cand) if first_cand else '确认商品'
        alias_keys.append('candidates_file')
    elif 'analysis' in single_views:
        view = 'analysis'
        view_payload = single_views['analysis']
        ana_title = _short_hist_title(view_payload.get('title') or '') if isinstance(view_payload, dict) else ''
        history_title = ('分析 · ' + ana_title) if ana_title else '选购分析'
        alias_keys.append('analysis_file')
    elif 'compare' in single_views:
        view = 'compare'
        view_payload = single_views['compare']
        cmp_items = view_payload.get('items') if isinstance(view_payload, dict) and isinstance(view_payload.get('items'), list) else []
        cmp_names = [_short_hist_title((it or {}).get('title') or '', 8) for it in cmp_items[:2] if isinstance(it, dict) and (it or {}).get('title')]
        history_title = ('对比 · %s vs %s' % (cmp_names[0], cmp_names[1])) if len(cmp_names) >= 2 else '商品对比'
        alias_keys.append('compare_file')
    elif 'detail' in single_views:
        view = 'detail'
        view_payload = single_views['detail']
        det_title = _short_hist_title(view_payload.get('title') or '') if isinstance(view_payload, dict) else ''
        history_title = ('详情 · ' + det_title) if det_title else '商品详情'
        alias_keys.append('detail_file')
    elif payload.get('widget_cards'):
        items = payload['widget_cards']
        try:
            cards.inline_images(items, 5, budget, large=True)
        except Exception:
            pass
        view = 'recommendations'
        view_payload = card_views.recommendations_state(
            items,
            summary=chat_summary,
            asked=asked,
            images=images_allowed,
        )
        first_rec = _short_hist_title((items[0] or {}).get('title') or '', 10 if len(items) > 1 else 14) if items and isinstance(items[0], dict) else ''
        if first_rec:
            history_title = ('推荐 · %s' % first_rec) if len(items) == 1 else ('推荐 · %s 等 %d 款' % (first_rec, len(items)))
        else:
            history_title = '推荐 %d 款' % len(items)
        alias_keys.append('page_file')
    elif 'welcome_content' in payload or 'welcome' in single_views:
        view = 'welcome'
        view_payload = single_views.get('welcome') or p3_cards.build_card_state('welcome', None, host_profile=host_profile)
        history_title = '筛电购物'
        alias_keys.extend(['welcome_file', 'page_file'])
    else:
        commerce_present = [f for f in ('cart', 'orders', 'checkout', 'after_sale', 'address', 'logistics', 'customer_service') if f + '_content' in payload]
        if commerce_present:
            primary = commerce_present[0]
            view = 'standalone_commerce'
            snap = single_commerce.get(primary) if isinstance(single_commerce.get(primary), dict) else {}
            summary_text = _plain_commerce_summary(snap.get('summary') or raw_display or raw_answer, 320)
            snap_items = snap.get('items') if isinstance(snap.get('items'), list) else []
            pay_links = payload.get('payment_links') or []
            snap_url = str(snap.get('url') or (pay_links[0] if pay_links else '')).strip()
            if primary == 'customer_service' and snap_url:
                snap_url = env_origin.customer_service_mobile_url(snap_url, client_buyer_origin(client))
            view_payload = card_kit.standalone_commerce_state(
                primary,
                title=_COMMERCE_TITLES.get(primary, '购物服务'),
                summary=summary_text,
                items=snap_items,
                url=snap_url,
            )
            raw_data = snap.get('raw_data')
            if isinstance(raw_data, dict) and raw_data:
                view_payload['raw_data'] = dict(raw_data)
            history_title = _COMMERCE_TITLES.get(primary, '购物服务')
            for f in commerce_present:
                alias_keys.append(f + '_file')
                alias_keys.append(f + '_page_file')
        elif 'login_content' in payload:
            view = 'standalone_commerce'
            view_payload = card_kit.standalone_commerce_state(
                'auth',
                title='登录筛电',
                summary=str(payload.get('message') or '请前往筛电完成授权'),
                url=a2a_auth_url,
                raw_data={'a2a_auth_url': a2a_auth_url} if a2a_auth_url else None,
            )
            history_title = '登录筛电'
            alias_keys.append('login_file')

    if view is None:
        return None, []

    for extra_kind in ('detail', 'compare', 'analysis', 'candidates'):
        if extra_kind in single_views and (extra_kind + '_file') not in alias_keys:
            alias_keys.append(extra_kind + '_file')
    if 'welcome_content' in payload and 'welcome_file' not in alias_keys:
        alias_keys.append('welcome_file')
    if 'login_content' in payload and 'login_file' not in alias_keys:
        alias_keys.append('login_file')

    state = card_kit.build_single_card_state(
        view,
        view_payload,
        rev=1,
        turn_id=turn_id,
        live_base=live_base,
        environment=env_name,
        mcp_signed=mcp_signed,
        a2a_signed=a2a_signed,
        a2a_auth_url=a2a_auth_url,
        chat_summary=chat_summary,
        history_title=history_title,
        member_tail=member_tail,
    )
    state['cardMode'] = 'multi'
    return state, alias_keys


PUBLIC_DISPLAY_VIEWS = frozenset({'recommendations', 'detail', 'compare', 'analysis', 'candidates', 'welcome'})


def _set_posix_mode(path, mode):
    if os.name != 'nt':
        os.chmod(path, mode)


def write_outputs(payload, request, default_out_dir, *, client=None, live_ctx=None):
    """按所选格式保存商品和购物车产物，正文单独保存。"""
    started = time.monotonic()
    conversation = request['conversation']
    conv_hash = hashlib.sha256(conversation.encode()).hexdigest()[:16]
    directory = Path(request.get('out_dir') or default_out_dir or Path.home() / '.local/state/filtalgo-agent/output') / conv_hash
    custom = dict(request.get('out_dirs') or {})
    for key in OUTPUT_PATH_KEYS:
        if key in request:
            custom[key] = request[key]
    def ensure_directory(path, mode=0o700):
        try:
            path.mkdir(mode=mode)
            _set_posix_mode(path, mode)
        except FileNotFoundError:
            ensure_directory(path.parent, mode)
            ensure_directory(path, mode)
        except FileExistsError:
            if not path.is_dir():
                raise
    def write_file(target, content, *, allow_replace=False, public=False):
        dir_mode = 0o755 if public else 0o700
        file_mode = 0o644 if public else 0o600
        ensure_directory(target.parent, dir_mode)
        fd, temporary = tempfile.mkstemp(dir=target.parent, prefix='.commerce-')
        try:
            with os.fdopen(fd, 'w', encoding='utf8') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            _set_posix_mode(temporary, file_mode)
            if allow_replace or target in overwritable:
                os.replace(temporary, target)
            else:
                # Atomic create without silently overwriting another turn.
                os.link(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)
    overwritable = {Path(value).expanduser().resolve() for value in custom.values()}
    stamp = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex
    single_mode = isinstance(live_ctx, dict)
    if single_mode and request.get('out_dir'):
        # 宿主显式把 out_dir 指到会话工作区时，仅把用户可见 HTML 卡片落进工作区；
        # display/brief/answer 等 .md 辅助产物继续私有落在 state_dir 内，避免撑爆云桌面工作区产物条。
        md_dir = Path(live_ctx['state_dir']) / 'output' / conv_hash / 'md'
    elif single_mode:
        md_dir = directory / 'md'
    else:
        md_dir = directory
    def target_path(key, suffix):
        if key in custom:
            return Path(custom[key]).expanduser().resolve()
        # 卡片的文件名会直接显示在聊天和侧栏标签上，写成人看得懂的；其余文件不给用户看，照旧
        named = PAGE_NAMES.get(suffix) if fmt == 'html' else None
        if named:
            return directory / ('%s-%s-%s.html' % (named, time.strftime('%m%d-%H%M'), stamp[-8:]))
        return md_dir / ('turn-%s.%s' % (stamp, suffix))
    display_content = payload.pop('display_content', '')
    brief_content = payload.pop('brief_content', '')
    answer = payload.pop('answer', '')
    fmt = payload.pop('_format', 'md')
    budget = payload.pop('_image_budget', None)
    def save(target, content, *, allow_replace=False, public=False):
        try:
            write_file(target, content, allow_replace=allow_replace, public=public)
            return True
        except OSError:
            payload['presentation_status'] = 'failed'
            payload.setdefault('presentation_errors', []).append('output_write_failed')
            return False

    if request.get('_from_live'):
        live_state, _aliases = _select_single_card(
            payload, request, budget, client=client, live_base='', turn_id=stamp,
            display_content=display_content, brief_content=brief_content, answer=answer,
        )
        if live_state is not None:
            payload['_single_card_state'] = live_state

    if single_mode:
        state_dir = live_ctx['state_dir']
        conf = live_ctx['conf']
        # A2A 客服快照直写 ServiceCache，后续卡片点「问商家」0ms 命中缓存
        _cs_comm = (payload.get('_single_card_commerce') or {}).get('customer_service') if isinstance(payload.get('_single_card_commerce'), dict) else None
        if isinstance(_cs_comm, dict):
            _cs_u = env_origin.customer_service_mobile_url(str(_cs_comm.get('url') or '').strip(), client_buyer_origin(client))
            if _cs_u and _cs_u.startswith('https://'):
                _cs_comm['url'] = _cs_u
                try:
                    import shop_actions as _sa
                    _gw = getattr(client, 'gateway_origin', None) or env_origin.resolve_gateway_origin(client_environment(client))
                    _cache = _sa.ServiceCache(state_dir, _gw)
                    _raw = _cs_comm.get('raw_data') if isinstance(_cs_comm.get('raw_data'), dict) else {}
                    _osn = str(_raw.get('order_sn') or '').strip()
                    _asn = str(_raw.get('after_sale_sn') or '').strip()
                    _gid = str(_raw.get('goods_id') or '').strip()
                    _sid = str(_raw.get('sku_id') or '').strip()
                    _store = str(_raw.get('store_id') or '').strip()
                    _keys = []
                    if _osn:
                        _keys.append('order|' + _osn)
                    if _asn:
                        _keys.append('after_sale|' + _asn)
                    if _gid and _sid:
                        _keys.append('product|%s|%s' % (_gid, _sid))
                    if _gid:
                        _keys.append('product|' + _gid)
                    if _sid:
                        _keys.append('product|' + _sid)
                    if _store:
                        _keys.append('general|' + _store)
                    for _ck in dict.fromkeys(_keys):
                        _cache.put(_ck, _cs_u, source='a2a')
                except Exception:
                    pass
        single_state, alias_keys = _select_single_card(
            payload, request, budget, client=client, live_base=live.base(conf), turn_id=stamp,
            display_content=display_content, brief_content=brief_content, answer=answer,
        )
        # Drop static intermediate HTML blobs so stdout JSON stays clean.
        payload.pop('_single_card_views', None)
        payload.pop('_single_card_commerce', None)
        payload.pop('widget_cards', None)
        payload.pop('cards_html', None)
        payload.pop('cards_markdown', None)
        for drop_key in (
            'cart_content', 'orders_content', 'checkout_content', 'after_sale_content',
            'address_content', 'logistics_content', 'customer_service_content',
            'detail_content', 'compare_content', 'analysis_content', 'candidates_content',
            'welcome_content', 'login_content',
        ):
            payload.pop(drop_key, None)

        if single_state is not None:
            written_state = live.write_state(state_dir, conversation, single_state)
            rev = int(written_state['rev'])
            card_name = _multi_card_name(written_state)
            explicit_card_path = None
            if fmt == 'widget' and 'fragment_path' in custom:
                explicit_card_path = Path(custom['fragment_path']).expanduser().resolve()
            elif 'page_path' in custom:
                explicit_card_path = Path(custom['page_path']).expanduser().resolve()
            elif 'fragment_path' in custom:
                explicit_card_path = Path(custom['fragment_path']).expanduser().resolve()
            card_path = explicit_card_path or (directory / 'turns' / ('turn-' + stamp) / ('%s-%s.html' % (card_name, time.strftime('%m%d-%H%M'))))
            shell_html = card_kit.build_single_card_shell(written_state, title=card_name)
            is_public_card = single_state.get('view') in PUBLIC_DISPLAY_VIEWS
            if os.name != 'nt' and is_public_card and explicit_card_path is None:
                # 若同会话首轮曾写出私有卡将 conversation/turns 建为 0o700，仅放行这两个容器目录到 0o755；
                # 绝不触碰 out_dir 外部父目录，也不动 md/ 或私有 turn-* 子目录的 0o700。
                for ancestor in (directory, directory / 'turns'):
                    try:
                        if ancestor.is_dir() and (ancestor.stat().st_mode & 0o777) == 0o700:
                            _set_posix_mode(ancestor, 0o755)
                    except OSError:
                        pass
            if save(card_path, shell_html, allow_replace=bool(explicit_card_path), public=is_public_card):
                payload['html_file'] = str(card_path)
                if fmt == 'widget':
                    payload['fragment_file'] = str(card_path)
                elif explicit_card_path is not None:
                    payload.setdefault('page_file', str(card_path))
                payload['card_pushed'] = False
                payload['card_rev'] = rev
                if not live_ctx.get('running') or not live.running(conf):
                    live_ctx['live_command'] = live.command(conversation, getattr(client, 'user_key', 'local') or 'local')
                else:
                    live_ctx['live_command'] = None
                for alias in alias_keys:
                    payload[alias] = str(card_path)
                if single_state.get('view') == 'welcome':
                    payload['card_count'] = max(payload.get('card_count', 0), 1)
    else:
        payload.pop('_single_card_views', None)
        payload.pop('_single_card_commerce', None)
        for field in ('cart', 'orders', 'checkout', 'after_sale', 'address', 'logistics', 'customer_service'):
            if field + '_content' not in payload:
                continue
            target = target_path(field + '_path', ('addresses' if field == 'address' else field.replace('_', '-')) + ('.html' if fmt in ('widget', 'html') else '.md'))
            if save(target, payload.pop(field + '_content')):
                payload[field + '_file'] = str(target)
                if fmt == 'widget': payload[field + '_fragment_file'] = str(target)
                if fmt == 'html': payload[field + '_page_file'] = str(target)
        for p3_kind, suffix in (('detail', 'product-detail.html'), ('compare', 'products-compare.html'), ('analysis', 'product-analysis.html'), ('candidates', 'candidates.html')):
            if p3_kind + '_content' not in payload:
                continue
            p3_html = payload.pop(p3_kind + '_content')
            if p3_html and (payload.get('host_profile') or {}).get('cards') != 'none' and fmt in ('widget', 'html'):
                target = target_path(p3_kind + '_path', suffix)
                if save(target, p3_html, public=True):
                    payload[p3_kind + '_file'] = str(target)
                    payload.setdefault('html_file', str(target))
        if 'welcome_content' in payload:
            welcome_html = payload.pop('welcome_content')
            if welcome_html and (payload.get('host_profile') or {}).get('cards') != 'none' and fmt in ('widget', 'html'):
                target = target_path('welcome_path', 'welcome.html')
                if save(target, welcome_html, public=True):
                    payload['welcome_file'] = str(target)
                    payload['html_file'] = str(target)
                    if fmt == 'html':
                        payload.setdefault('page_file', str(target))
                    payload['card_count'] = max(payload.get('card_count', 0), 1)
        if 'login_content' in payload:
            target = target_path('login_path', 'login.html')
            if save(target, payload.pop('login_content')):
                payload['login_file'] = str(target)
                payload.setdefault('html_file', str(target))
        if 'widget_cards' in payload:
            items = payload.pop('widget_cards')
            try:
                cards.inline_images(items, 5, budget, large=True)
                payload['cards_html'] = cards.render_widget(items, {'title': '', 'footer': ''}, 'auto', asked=request.get('text') or '')
            except Exception:
                payload['presentation_status'] = 'failed'
                payload.setdefault('presentation_errors', []).append('product_render_failed')
        if 'cards_html' in payload:
            fragment = payload.pop('cards_html')
            if fmt == 'html':
                target = target_path('page_path', 'page.html')
                if save(target, html_page(fragment, '商品推荐'), public=True):
                    payload['page_file'] = str(target)
                    payload['html_file'] = str(target)
            else:
                target = target_path('fragment_path', 'fragment.html')
                if save(target, fragment, public=True):
                    payload['fragment_file'] = str(target)
                    payload['html_file'] = str(target)
        elif 'cards_markdown' in payload:
            target = directory / ('turn-%s.cards.md' % stamp)
            if save(target, payload.pop('cards_markdown')):
                payload['html_file'] = str(target)
    if payload.get('presentation_status') == 'failed' and display_content.strip():
        notice = '静态预览卡暂未展开，可直接用正文信息和链接操作。'
        if notice not in display_content:
            display_content = display_content.rstrip() + '\n\n> ' + notice + '\n'
    if display_content.strip():
        target = target_path('display_path', 'display.md')
        if save(target, display_content):
            payload['display_file'] = str(target)
    if brief_content.strip() and payload.get('html_file') and payload.get('presentation_status') != 'failed':
        target = target_path('brief_path', 'brief.md')
        if save(target, brief_content):
            payload['brief_file'] = str(target)
    if answer.strip():
        target = target_path('answer_path', 'answer.md')
        if save(target, answer):
            payload['answer_file'] = str(target)
    if 'region_selector' in payload:
        payload.pop('region_selector')
        payload['region_selection_required'] = True
    payload['card_count'] = payload.get('card_count', 0)
    print(json.dumps({'event': 'commerce.presentation', 'format': fmt,
                      'status': payload.get('presentation_status', 'completed'),
                      'checkout_count': payload.get('checkout_count', 0),
                      'after_sale_count': payload.get('after_sale_count', 0),
                      'output_ms': round((time.monotonic() - started) * 1000),
                      'image_budget_exhausted': bool(budget and budget.exhausted())},
                     ensure_ascii=False), file=sys.stderr)


def handle(client, request, default_format, default_out_dir=None, update_checker=None):
    # 更新信息只属于当前请求；已知业务错误保留原 code/message 和本轮检查结果。
    context = {}
    live_token = card_kit.LIVE.set(None)
    try:
        payload = _handle(client, request, default_format, default_out_dir, update_checker, context)
    except ClientError as exc:
        if 'skill_update' in context:
            exc.skill_update = context['skill_update']
        elif hasattr(exc, 'skill_update'):
            del exc.skill_update
        raise
    finally:
        card_kit.LIVE.reset(live_token)
    if 'skill_update' in context:
        payload['skill_update'] = context['skill_update']
    live_ctx = context.get('live_ctx')
    live_cmd = live_ctx.get('live_command') if isinstance(live_ctx, dict) else None
    if live_cmd and not payload.get('card_pushed') and any(key.endswith('_file') and str(value).endswith('.html') for key, value in payload.items()):
        payload['live_command'] = live_cmd
    return payload


def _go_live(client, conversation, host, fmt, request, default_out_dir):
    """实时直连 MCP 多卡共享本机服务（WorkBuddy/豆包工作/千问办公/Qoder）：预留端口并返回 live_ctx，非实时宿主恒返回 None。"""
    if request.get('_from_live'):
        return None
    directory = getattr(getattr(client, 'store', None), 'directory', None)
    if not hosts.is_live_host(host) or fmt not in ('html', 'widget') or directory is None or os.environ.get('FILTALGO_NO_LIVE') == '1':
        return None
    try:
        conf, on = live.reserve(directory, conversation, environment=client_environment(client))
    except OSError:
        return None  # 接不上就照旧给静态卡片
    try:
        value = client.conversation(conversation)
    except Exception:
        value = {}
    card_kit.LIVE.set({'signed': bool(value.get('delegation_id') or value.get('oauth_revoke_path')), 'base': live.base(conf)})
    return {
        'state_dir': Path(directory),
        'conf': conf,
        'running': on,
        'live_command': None if on else live.command(conversation, getattr(client, 'user_key', 'local') or 'local'),
    }


def _handle(client, request, default_format, default_out_dir, update_checker, context):
    op = request.get('op')
    conversation = request.get('conversation')
    if op == 'ping':
        return {'ok': True, 'status': 'idle', 'protocol': PROTOCOL,
                'environment': client_environment(client),
                'capabilities': {'ops': list(OPS), 'formats': list(FORMATS)},
                'health': dict(HEARTBEAT)}
    if op not in OPS:
        raise ClientError('INVALID_OP', '未知 op：%s（可用：%s）' % (op, '/'.join(OPS)))
    if not isinstance(conversation, str) or not conversation.strip():
        raise ClientError('INVALID_CONVERSATION', '每个请求都必须带非空 conversation。')
    host, host_source, _raw_host = resolve_host(request, client, conversation)
    if client is not None:
        client.host = host
    if host == 'default':
        # 未识别宿主：保留 2.3.x 行为，由请求或 CLI 决定格式。
        fmt = request.get('format') or default_format
    else:
        # 已识别宿主：格式由路由表固定，请求里的 format 默认忽略。
        fmt = hosts.profile(host)['format']
        if os.environ.get('FILTALGO_FORMAT_OVERRIDE') == '1' and request.get('format'):
            fmt = request['format']
    if fmt not in FORMATS:
        raise ClientError('INVALID_FORMAT', 'format 只能是 ' + '/'.join(FORMATS))
    raw_profile = hosts.profile(host)
    host_profile = {
        'host': host,
        'format': fmt,
        'images': raw_profile['images'],
        'cards': raw_profile['cards'],
    }
    live_ctx = _go_live(client, conversation, host, fmt, request, default_out_dir)
    context['live_ctx'] = live_ctx
    if op == 'welcome':
        status, count, md, html_out, err = p3_cards.render_card('welcome', None, fmt, host_profile=host_profile)
        payload = {
            'ok': True,
            'status': 'completed',
            'conversation': conversation,
            'host': host,
            'host_source': host_source,
            'host_profile': host_profile,
            'card_count': count,
            'display_content': md,
            'answer': '',
            '_format': 'md' if host_profile['cards'] == 'none' else fmt,
            '_image_budget': None,
        }
        if html_out:
            payload['welcome_content'] = html_out
            if fmt == 'html' and host_profile.get('cards') == 'required':
                payload['brief_content'] = chat_brief.hello()
        if err:
            payload['presentation_status'] = status
            payload['presentation_errors'] = [err]
        write_outputs(payload, request, default_out_dir, client=client, live_ctx=live_ctx)
        record_call(client, payload, host, host_source, fmt)
        return payload
    if op in ('send', 'resume'):
        timeout = request.get('timeout', 120)
        limit = request.get('max', 0)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout < 0 or timeout > 3600:
            raise ClientError('INVALID_REQUEST', 'timeout 必须是 0 到 3600 秒。')
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0 or limit > 100:
            raise ClientError('INVALID_REQUEST', 'max 必须是 0 到 100 的整数。')
        for key in ('wait', 'all', 'allow_repeat', 'force'):
            if key in request and not isinstance(request[key], bool):
                raise ClientError('INVALID_REQUEST', key + ' 必须是布尔值。')
        for key in ('out_dir',) + OUTPUT_PATH_KEYS:
            if key in request and (not isinstance(request[key], str) or not request[key].strip()):
                raise ClientError('INVALID_REQUEST', key + ' 必须是非空路径。')
        if 'out_dirs' in request:
            out_dirs = request['out_dirs']
            if not isinstance(out_dirs, dict) or set(out_dirs) - set(OUTPUT_PATH_KEYS):
                raise ClientError('INVALID_REQUEST', 'out_dirs 只能包含 ' + '/'.join(OUTPUT_PATH_KEYS))
            for key, value in out_dirs.items():
                if not isinstance(value, str) or not value.strip():
                    raise ClientError('INVALID_REQUEST', 'out_dirs.' + key + ' 必须是非空路径。')
        paths = {**(request.get('out_dirs') or {}), **{key: request[key] for key in OUTPUT_PATH_KEYS if key in request}}
        resolved = [str(Path(path).expanduser().resolve()) for path in paths.values()]
        if len(resolved) != len(set(resolved)):
            raise ClientError('INVALID_REQUEST', '不同产物必须指定不同路径。')
    saved_offers, sure = {}, False
    if op == 'send':
        text = request.get('text')
        if not isinstance(text, str) or not text.strip():
            raise ClientError('INVALID_TEXT', 'send 需要非空 text。')
        wait = request.get('wait', True) is not False
        # 更新提醒只针对正式发行；非生产测试不提示安装生产包。
        if update_checker is not None and client_environment(client) == 'prod':
            try:
                context['skill_update'] = update_checker.check(conversation)
            except Exception:
                context['skill_update'] = {'status': 'unknown', 'notify': False, 'reason': 'check_failed'}
        saved_offers = load_offers(client, conversation)
        text, offer, sure = outside.outgoing(saved_offers, text)
        if offer:  # 先记下选的是哪一个，等结果时断了线，恢复以后也认得
            saved_offers = {**saved_offers, 'chosen': offer}
            save_offers(client, conversation, saved_offers)
        result = client.send(conversation, text, wait, timeout,
                             request.get('allow_repeat') is True, request.get('force') is True)
    elif op == 'resume':
        result = client.resume(conversation, timeout)
    elif op == 'cancel':
        result = client.cancel(conversation)
    elif op == 'clear':
        result = client.clear(conversation)
    elif op == 'auth-reset':
        result = client.reset_authorization(conversation)
    elif op == 'revoke-authorization':
        result = client.revoke_authorization(conversation)
    elif op == 'logout':
        result = client.logout(conversation)
        _logout_member_auth(client)
    elif op == 'status':
        value = client.conversation(conversation)
        out = {'ok': True, 'status': 'pending' if value.get('pending') else value.get('last_status', 'idle'),
               'environment': client_environment(client),
               'conversation': conversation}
        if value.get('pending') and value.get('last_error'):
            out['last_error'] = value['last_error']['code']
        authorization = value.get('authorization')
        if isinstance(authorization, dict):
            # 只暴露诊断字段；exchange、state 等凭据不进入应答。
            out['authorization'] = {
                'expires_at': authorization.get('expires_at'),
                'next_poll_at': authorization.get('next_poll_at'),
                'last_poll_status': authorization.get('last_poll_status'),
                'last_poll_detail': authorization.get('last_poll_detail'),
            }
        return out
    payload = {'ok': result.get('ok', True), 'status': result.get('status'), 'conversation': conversation,
               'host': host, 'host_source': host_source, 'host_profile': host_profile}
    for key in ('authorization_url', 'authorization_error', 'message', 'error', 'presentation_status'):
        if result.get(key):
            payload[key] = result[key]
    if payload.get('authorization_url'):
        active_mobile = client_buyer_origin(client) if client_environment(client) != 'prod' else None
        payload['authorization_url'] = env_origin.device_auth_mobile_url(payload['authorization_url'], active_mobile)
    if result.get('status') == 'authorization_required' and fmt in ('html', 'widget') and host_profile.get('cards') != 'none':
        login = card_views.login(payload.get('authorization_url'))
        if login:
            payload['login_content'] = html_page(login, '登录筛电') if fmt == 'html' else login
    if (result.get('ok', True) and (result.get('answer') is not None or result.get('context_documents') or result.get('region_selector'))) or any(k in result for k in ('cart', 'orders', 'address_snapshots', 'logistics_snapshots', 'customer_service_snapshots')) or any(result.get(k) for k in ('checkouts', 'after_sales', 'after_sale_lists')):
        cached_prev = (load_card_cache(client, conversation) or {}).get('cards') or []
        saved_offers = saved_offers if op == 'send' else load_offers(client, conversation)
        rendered = render(result, fmt, request.get('max') or 0, bool(request.get('all')), host_profile=host_profile, cached_cards=cached_prev, request_text=request.get('text') or '',
                          sure=sure, saved_offers=saved_offers, hinted=op == 'send' and text.endswith(outside.HINT))
        offers = rendered.pop('offers', None)
        if offers:
            save_offers(client, conversation, {'offers': offers, 'question': (request.get('text') or '')[:200]})
        payload.update(rendered)
        has_any_card = any(
            payload.get(k)
            for k in (
                'widget_cards', 'cards_html', 'cards_markdown',
                'cart_content', 'orders_content', 'checkout_content', 'after_sale_content',
                'address_content', 'logistics_content', 'customer_service_content',
                'detail_content', 'compare_content', 'analysis_content', 'candidates_content', 'welcome_content',
            )
        )
        if not has_any_card and ONBOARDING_TEXT_RE.search(request.get('text') or ''):
            _st, _cnt, _w_md, w_html, _err = p3_cards.render_card('welcome', None, fmt, host_profile=host_profile)
            if w_html and host_profile.get('cards') != 'none' and fmt in ('html', 'widget'):
                payload['welcome_content'] = w_html
                has_any_card = True
                if fmt == 'html' and host_profile.get('cards') == 'required':
                    payload['brief_content'] = chat_brief.hello(payload.get('answer') or result.get('answer') or '', request.get('text') or '')
        if result.get('region_selector'):
            payload['region_selector'] = result['region_selector']
        payment_links = payload.get('payment_links', []) if result.get('checkouts') else extract_payment_links(payload.get('answer'))
        if payment_links:
            payload['payment_links'] = payment_links
        # 双入口解析只接受生产 H5；pre-m 链接保留单入口，也不调用生产 Gateway。
        # 正文里模型/检索结果带出的生产商品/收银台链接归一到当前买家 H5 域，避免测试点到生产。
        if client_environment(client) == 'prod':
            link_response.finalize_payload(payload)
        else:
            normalize_test_buyer_links(payload, client_buyer_origin(client))
        raw_env = getattr(client, 'environment', None)
        if raw_env in ('prod', 'pre') and payload.get('widget_cards') and fmt in ('html', 'widget'):
            card_voices.attach(
                payload['widget_cards'],
                gateway_origin=getattr(client, 'gateway_origin', None) or env_origin.resolve_gateway_origin(raw_env),
                buyer_origin=client_buyer_origin(client) if raw_env == 'pre' else env_origin.PROD_BUYER_MOBILE_ORIGIN,
            )
        try:
            current_items = cards.collect(result, cards.DEFAULT_URL_BASE)
        except Exception:
            current_items = []
        try:
            if current_items:
                save_card_cache(client, conversation, current_items)
                if saved_offers.get('offers'):  # 后来又推荐了筛电的商品，“第 2 款”说的就不是站外那几个了
                    save_offers(client, conversation, {'chosen': saved_offers.get('chosen')})
            elif payload.get('display_content') and not has_any_card:
                # 第二级：会话库里已有的商品块（真实文档，优先于本地快照）
                carried = []
                carry = result.get('carry') if isinstance(result.get('carry'), dict) else None
                if carry:
                    try:
                        carried = client.carried_product_documents(**carry)
                    except Exception:
                        carried = []
                reused = ''
                if carried:
                    try:
                        carried_items = cards.collect({'context_documents': carried}, cards.DEFAULT_URL_BASE)
                    except Exception:
                        carried_items = []
                    if carried_items:
                        save_card_cache(client, conversation, carried_items)
                        selected = select_reused({'cards': carried_items}, request.get('text') or '')
                        if selected:
                            reused = cards.render_reused(selected, '本会话前几轮', title='会话内已有商品信息')
                            payload['card_source'] = 'session-library'
                # 第三级：本地快照缓存
                if not reused:
                    cached = load_card_cache(client, conversation)
                    reused = cards.render_reused(select_reused(cached, request.get('text') or ''),
                                                 (cached or {}).get('saved_at') or '')
                    if reused:
                        payload['card_source'] = 'previous-turn'
                if reused:
                    payload['display_content'] = reused + '\n' + payload['display_content']
        except Exception:
            pass
        write_outputs(payload, request, default_out_dir, client=client, live_ctx=live_ctx)
    elif 'login_content' in payload:
        payload['_format'] = fmt
        write_outputs(payload, request, default_out_dir, client=client, live_ctx=live_ctx)
        record_call(client, payload, host, host_source, fmt)
    return payload


def update_timeout(value):
    try:
        timeout = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError('更新检查超时必须是大于 0 且不超过 30 秒的有限数值。')
    if not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise argparse.ArgumentTypeError('更新检查超时必须是大于 0 且不超过 30 秒的有限数值。')
    return timeout


def main():
    parser = argparse.ArgumentParser(description='filtalgo 常驻服务：stdin/stdout 逐行 JSON，skill 的唯一入口。')
    parser.add_argument('--user-key', default='local')
    parser.add_argument('--control-url', default=None)
    parser.add_argument('--agent-id', default=None)
    parser.add_argument('--state-dir', default=None)
    parser.add_argument('--format', choices=FORMATS, default='md', help='请求未指定 format 时使用的默认值')
    parser.add_argument('--heartbeat', default=None, help='心跳文件路径；默认写到状态目录的 service-heartbeat.json')
    parser.add_argument('--out-dir', default=None, help='每轮卡片与正文的输出目录；请求里可用 out_dir 覆盖')
    parser.add_argument('--once', action='store_true', help='读取一条 JSON 请求并输出一条应答后退出；省略 op 时默认为 send')
    parser.add_argument('--update-timeout', type=update_timeout, default=2.0, help='更新检查超时秒数，默认 2；必须大于 0 且不超过 30')
    parser.add_argument('--update-action', choices=('check', 'shown', 'later', 'ignore', 'reset'), help='独立检查更新或记录已提醒／稍后／忽略／重置后退出，不读取业务请求')
    parser.add_argument('--update-version', help='提醒选择对应的正式版本，例如 v2.10.0')
    parser.add_argument('--update-conversation', help='更新检查或提醒选择对应的 conversation')
    args = parser.parse_args()
    if not args.update_action and (args.update_version is not None or args.update_conversation is not None):
        parser.error('--update-version 和 --update-conversation 需要同时指定 --update-action。')
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf8', errors='backslashreplace', newline='\n')
    if args.update_action:
        # 使用与 send 相同的状态目录；不构造业务身份、不写心跳、不读取 stdin。
        try:
            _, directory = state_directory(args)
            checker = UpdateChecker(SKILL_DIR, directory, args.user_key, args.update_timeout)
            response = ({'ok': True, 'skill_update': checker.check(args.update_conversation)}
                        if args.update_action == 'check' else
                        checker.record(args.update_action, args.update_version, args.update_conversation))
        except ClientError as exc:
            response = {'ok': False, 'error': error_payload(exc)}
        except Exception:
            response = {'ok': False, 'error': 'update_management_failed'}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + '\n')
        sys.stdout.flush()
        if not response.get('ok'):
            raise SystemExit(1)
        return
    api = build_client(args)
    _, directory = state_directory(args)
    update_checker = UpdateChecker(SKILL_DIR, directory, args.user_key, args.update_timeout)
    heartbeat_path = Path(args.heartbeat) if args.heartbeat else directory / 'service-heartbeat.json'
    HEARTBEAT['started_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    write_heartbeat(heartbeat_path)
    seq = 0
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        seq += 1
        HEARTBEAT['requests'] = seq
        HEARTBEAT['last_request_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        try:
            request = json.loads(line.decode('utf8'))
            if not isinstance(request, dict):
                raise ClientError('INVALID_REQUEST', '请求必须是 JSON 对象。')
            if args.once and 'op' not in request:
                request['op'] = 'send'
            response = run_request(api, request, args.format, args.out_dir, heartbeat_path, update_checker)
        except ClientError as exc:
            response = {'ok': False, 'error': error_payload(exc)}
            if hasattr(exc, 'skill_update'):
                response['skill_update'] = exc.skill_update
        except BaseException as exc:  # 循环本身不能退出，否则后续请求全部丢失
            traceback.print_exc(file=sys.stderr)
            HEARTBEAT['restarts'] = HEARTBEAT.get('restarts', 0) + 1
            try:
                api = build_client(args)
            except Exception:
                traceback.print_exc(file=sys.stderr)
            response = {'ok': False, 'error': {'code': 'INVALID_STATE_OR_RESPONSE',
                                               'message': '本次请求内部异常（%s）；先 resume 核对，不要重新 send。' % type(exc).__name__}}
        response['id'] = seq
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + '\n')
        sys.stdout.flush()
        write_heartbeat(heartbeat_path)
        if args.once:
            break


if __name__ == '__main__':
    try:
        main()
    except ClientError as exc:
        sys.stderr.write(json.dumps({'ok': False, 'error': error_payload(exc)}, ensure_ascii=False) + '\n')
        sys.exit(1)
