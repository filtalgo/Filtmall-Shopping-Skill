"""Private customer service entry cards; never opens or fetches links."""
import html
import json
import re
import time
from urllib.parse import urlsplit, parse_qsl, quote
import commerce_ui
import card_kit
import runtime_env
from logistics_cards import text, escaped

IDS = ('store_id', 'goods_id', 'sku_id', 'order_sn', 'after_sale_sn')
SCENES = {'product': ('store_id', 'goods_id'), 'order': ('order_sn',), 'after_sale': ('after_sale_sn',), 'general': ('store_id',)}
AUTH = {'authorization_binding', 'authorization_expires_at', 'link_origins'}


def unavailable(status='unavailable', reason=None):
    return dict(status=status, query=None, fetched_at=None, reason=reason, entry=None)


def group_key(query):
    if not isinstance(query, dict) or set(query) != {'scene', *IDS} or not isinstance(query.get('scene'), str) or query['scene'] not in SCENES:
        return None
    if any(v is not None and not text(v, 256, True) for k, v in query.items() if k != 'scene'):
        return None
    scene = query['scene']
    if any(not query[k] for k in SCENES[scene]): return None
    keys = (*SCENES[scene], 'sku_id') if scene == 'product' else SCENES[scene]
    return json.dumps([scene, *(query[k] for k in keys)], ensure_ascii=False, separators=(',', ':'))


def safe_url(value, origins, origin_only=False):
    if not text(value, 4096, True) or re.search(r'[\\\s\x00-\x1f\x7f]', value) or '#' in value or re.search(r'%(?![0-9a-fA-F]{2})', value): return False
    try:
        p = urlsplit(value)
        if p.scheme != 'https' or not p.hostname or p.username is not None or p.password is not None or p.port == 0: return False
        hostname = p.hostname.encode('ascii').decode('ascii').lower()
        if '%' in hostname: return False
        hostname = '[' + hostname + ']' if ':' in hostname else hostname
        origin = 'https://' + hostname + (':' + str(p.port) if p.port not in (None, 443) else '')
        if origin_only: return value == origin
        if origins is not None and origin not in origins: return False
        forbidden = {'access_token', 'refresh_token', 'token', 'authorization', 'api_key', 'password', 'client_secret'}
        return not any(k.lower() in forbidden for k, _ in parse_qsl(p.query, keep_blank_values=True, encoding='utf-8', errors='strict'))
    except (ValueError, UnicodeError): return False


def validate(v):
    try:
        return _validate(v)
    except (TypeError, ValueError, UnicodeError, OverflowError):
        return False


def _validate(v):
    if not isinstance(v, dict): return False
    base = {'status', 'query', 'fetched_at', 'reason', 'entry'}
    if not base <= set(v) or set(v) - base - AUTH - {'publication'}: return False
    if 'publication' in v:
        p = v['publication']
        if not isinstance(p, dict) or set(p) != {'task_id', 'call_id'} or any(not text(p[k], 256, True) for k in p): return False
    if len(json.dumps(v, ensure_ascii=False).encode('utf-8')) > 255*1024: return False
    if v['query'] is not None and group_key(v['query']) is None: return False
    if v['status'] != 'current':
        return (v['status'] in ('unavailable', 'authorization_required') and v['entry'] is None and v['fetched_at'] is None and not AUTH.intersection(v) and v['reason'] in (None, 'query_failed', 'invalid_data', 'payload_too_large', 'no_entry') and (v['reason'] != 'no_entry' or v['status'] == 'unavailable'))
    if v['reason'] is not None or v['query'] is None: return False
    if type(v['fetched_at']) is not int or not 0 < v['fetched_at'] <= 253402300799999: return False
    origins = None
    if AUTH.intersection(v):
        if not AUTH <= set(v): return False
        if not isinstance(v['authorization_binding'], str) or not re.fullmatch('[0-9a-f]{64}', v['authorization_binding']): return False
        if type(v['authorization_expires_at']) is not int or not 0 < v['authorization_expires_at'] <= 253402300799999: return False
        if v['authorization_expires_at'] <= time.time()*1000: return False
        origins = v['link_origins']
        if not isinstance(origins, list) or not 1 <= len(origins) <= 2 or any(not safe_url(o, [], True) for o in origins) or len(set(origins)) != len(origins): return False
    e = v['entry']; q = v['query']
    if not isinstance(e, dict) or set(e) != {'scene', *IDS, 'store_name', 'default_channel', 'channels'}: return False
    if e['scene'] != q['scene'] or any(not text(e[k], 256, k == 'store_id') for k in IDS) or not text(e['store_name'], 2048): return False
    if any(e[k] != q[k] for k in SCENES[q['scene']]): return False
    if q['scene'] == 'product' and q['sku_id'] is not None and e['sku_id'] != q['sku_id']: return False
    channels = e['channels']
    if e['default_channel'] not in ('pc_web', 'mobile_h5') or not isinstance(channels, dict) or not channels or set(channels) - {'pc_web', 'mobile_h5'}: return False
    return all(isinstance(c, dict) and set(c) == {'url'} and safe_url(c['url'], origins) for c in channels.values())


STYLE = card_kit.style('.fm-customer-service', '''
.fm-customer-service .fm-service-card{padding:20px;border-radius:var(--commerce-card-radius);background:var(--card)}
.fm-customer-service .fm-service-card+.fm-service-card{margin-top:12px}
.fm-customer-service h2{font-size:13.5px;font-weight:400;line-height:20px;color:var(--soft)}
.fm-customer-service h3{font-size:19px;font-weight:600;line-height:28px}
.fm-customer-service dl{display:grid;grid-template-columns:auto 1fr;gap:2px 14px;margin-top:8px;font-size:14px}
.fm-customer-service dt,.fm-customer-service .fm-caption{color:var(--soft)}
.fm-customer-service .fm-caption{margin-top:8px;font-size:13.5px}
.fm-customer-service .fm-actions{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-top:18px}
.fm-customer-service .fm-actions a{display:inline-flex;align-items:center;justify-content:center;min-height:42px;padding:0 20px;border-radius:21px;background:var(--lift);box-shadow:inset 0 0 0 1px var(--edge);font-size:14.5px}
.fm-customer-service .fm-actions a:hover{box-shadow:inset 0 0 0 1.5px var(--ink)}
.fm-customer-service .fm-actions .fm-primary{min-width:180px;background:var(--ink);color:var(--bg);box-shadow:none;font-weight:500}
@container(max-width:480px){.fm-customer-service .fm-actions a{flex:1 1 100%}}
''')


def render(snapshots, fmt='md'):
    values = snapshots if isinstance(snapshots, list) and 0 < len(snapshots) <= 16 else [unavailable()]
    values = [v if validate(v) else unavailable() for v in values]
    status = 'unavailable' if any(v['status'] == 'unavailable' for v in values) else 'authorization_required' if any(v['status'] == 'authorization_required' for v in values) else 'current'
    parts = []; markdown = []; count = 0
    seen_non_current = set()
    for v in values:
        if v['status'] != 'current':
            q = v.get('query') if isinstance(v.get('query'), dict) else {}
            dedup_key = (v['status'], q.get('scene'), q.get('goods_id'), q.get('order_sn'), q.get('after_sale_sn'))
            if dedup_key in seen_non_current:
                continue
            seen_non_current.add(dedup_key)
            message = '查看客服入口需要会员授权。' if v['status'] == 'authorization_required' else '客服入口暂不可用，请重新查询。'
            fallback_html = ''
            fallback_md = ''
            if v['status'] == 'unavailable':
                origin = runtime_env.buyer_mobile_origin().rstrip('/')
                if q.get('goods_id'):
                    params = 'goodsId=' + quote(q['goods_id'], safe='')
                    if q.get('sku_id'):
                        params += '&skuId=' + quote(q['sku_id'], safe='')
                    fb_url = origin + '/pages/goods/product/detail?' + params
                    fallback_html = '<div class="fm-actions"><a href="%s" target="_blank" rel="noopener noreferrer">前往商品详情页联系商家 ↗</a></div>' % html.escape(fb_url, quote=True)
                    fallback_md = '\n\n[前往商品详情页联系商家](%s)' % fb_url
                elif q.get('order_sn'):
                    fb_url = origin + '/pages/mine/order/detail?sn=' + quote(q['order_sn'], safe='')
                    fallback_html = '<div class="fm-actions"><a href="%s" target="_blank" rel="noopener noreferrer">前往订单详情页查看 ↗</a></div>' % html.escape(fb_url, quote=True)
                    fallback_md = '\n\n[前往订单详情页查看](%s)' % fb_url
            parts.append('<article class="fm-service-card"><h2>客服入口</h2><p class="fm-caption">%s</p>%s</article>' % (message, fallback_html))
            markdown.append('## 客服入口\n\n' + message + fallback_md); continue
        count += 1; e = v['entry']
        heading = {'general': '店铺客服', 'product': '商品客服', 'order': '订单客服', 'after_sale': '售后客服'}[e['scene']]
        store = e['store_name'] or '商家客服'
        card = ('<article class="fm-service-card"><header class="fm-service-heading">'
                '<div class="fm-heading-copy"><h2>%s</h2><h3>%s</h3></div></header>') % (heading, escaped(store))
        lines = ['## ' + heading, escaped(store, True)]
        references = []
        labels = {'order_sn': '关联订单', 'after_sale_sn': '关联售后单'}
        for key in labels:
            if e[key]:
                masked = commerce_ui.mask_identifier(e[key])
                references.append('<dt>%s</dt><dd>%s</dd>' % (labels[key], escaped(masked, identifier=True)))
                lines.append(labels[key] + '：' + escaped(masked, True, identifier=True))
        if references: card += '<dl>' + ''.join(references) + '</dl>'
        card += '<div class="fm-actions">'
        seen = set()
        for channel in dict.fromkeys([e['default_channel'], 'pc_web', 'mobile_h5']):
            c = e['channels'].get(channel)
            if not c or c['url'] in seen: continue
            label = '联系客服' if not seen else '用电脑联系客服' if channel == 'pc_web' else '用手机联系客服'
            primary = not seen
            seen.add(c['url'])
            url = html.escape(c['url'], quote=True)
            link = '<a%s href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (' class="fm-primary"' if primary else '', url, label)
            card += link
            lines.append('[%s](%s)' % (label, quote(c['url'], safe=':/?=&%#@+;,~')))
        parts.append(card + '</div></article>')
        markdown.append('\n\n'.join(lines))
    if fmt == 'md': return status, count, '\n\n'.join(markdown) + '\n'
    content = STYLE + '<section class="fm-customer-service">' + ''.join(parts) + '</section>'
    return status, count, commerce_ui.html_page(content, '客服入口') if fmt == 'html' else content
