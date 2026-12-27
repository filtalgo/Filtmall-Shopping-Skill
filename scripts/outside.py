"""筛电没有卖的商品：先把站外的几个摆出来给用户认，认准了才分析。

后台有时单独给一份整理好的候选（带图片、价格、商品页），有时只写在回答里，有时不问就直接分析。
三种情况都在这里变成同一份候选。只搬用已有的内容，认不出来就不摆，不猜。
"""
import base64
import re
import threading
import time
import urllib.parse
import urllib.request

import cards
import card_kit as kit
import env_origin
from card_kit import esc
from citations import alike

SCHEMA = 'filtalgo.external-product-candidates/v1'
SHOPS = {'TAOBAO': '淘宝', 'TMALL': '天猫', 'JD': '京东', 'PDD': '拼多多', 'DOUYIN': '抖音', 'ALIBABA': '1688'}
SHOP = re.compile('淘宝|天猫|京东|拼多多|抖音|1688|唯品会|小红书|苏宁|得物')
SEARCH = {'淘宝': 'https://s.taobao.com/search?q=', '天猫': 'https://s.taobao.com/search?q=', '京东': 'https://search.jd.com/Search?keyword='}
PAGE = re.compile(r'^https://(?:item\.taobao\.com/item\.htm|detail\.tmall\.com/item\.htm|(?:item|item\.m)\.jd\.com/|mobile\.(?:yangkeduo|pinduoduo)\.com/goods|haohuo\.jinritemai\.com/|detail\.1688\.com/offer/)')
LINK = re.compile(r'https://[^\s()（）\[\]<>"\'，。；、]+')

SURE = '用户已经认准是这一款'
ASKED = re.compile('值得(?:买|入)|值不值|怎么样|好不好|好用吗|靠谱吗|测评|评测|优缺点|智商税|成分(?:和|、|怎|安全|分析)|(?:分析|看看|查查)(?:一下)?(?:这|它|成分|口碑)')
OTHER = re.compile('购物车|订单|物流|快递|售后|退款|退货|地址|支付|付款|客服|登录|授权|结算|推荐|筛电')
HERE = re.compile('这款|这个|这件|它|刚才|上面|第.{1,2}[个款]')
HINT = '\n（筛电有这款就直接分析。筛电没有这款时，这一轮先不分析，只列出站外候选让我选，一行一个，写成：1. 名称（平台，价格）商品链接。）'
NONE_HERE = re.compile('(?:没有|未|暂无|无)[^。\n]{0,24}(?:同款|在售|检索到|查到|找到|上架|这款)|候选')
ORDER = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6}


def page_of(value):
    url = cards.comparison_source(value or '')
    return url if PAGE.match(url) else ''


def _entry(title, shop, link='', number=''):
    """有商品页用商品页，有淘宝编号的拼成商品页，都没有就给一个按名称搜的，并写明是搜。"""
    url = page_of(link) or ('https://item.taobao.com/item.htm?id=' + number if re.fullmatch(r'\d{6,20}', number or '') and shop in ('淘宝', '天猫') else '')
    if url:
        return url, '打开商品页'
    return (SEARCH[shop] + urllib.parse.quote(title), '去%s搜' % shop) if shop in SEARCH else ('', '')


def _tidy(raw):
    ref = raw.get('candidate_ref') if isinstance(raw.get('candidate_ref'), dict) else {}
    title = re.sub(r'\s+', ' ', cards.clean(raw.get('title')))
    channel = cards.clean(ref.get('channel_code') or raw.get('channel_code')).upper()
    number = cards.clean(ref.get('source_goods_id'))
    named = SHOP.search(cards.clean(raw.get('platform')))
    shop = named.group(0) if named else SHOPS.get(channel, '站外')
    if not title:
        return None
    url, label = _entry(title, shop, raw.get('detail_url'), number)
    price = cards.money(raw.get('price'))
    raw_pic = raw.get('pic_url') or raw.get('image') or raw.get('image_url') or raw.get('thumbnail') or ''
    return {'title': title, 'shop': shop, 'price': price if re.fullmatch(r'\d+(?:\.\d+)?', price or '') and float(price) > 0 else '', 'url': url, 'open': label,
            'image': env_origin.normalize_alicdn_image(cards.comparison_source(raw_pic)),
            'code': '[product:ext:%s:%s]' % (channel, number) if re.fullmatch('[A-Z0-9_]+', channel) and re.fullmatch(r'[\w-]+', number) else ''}


def from_documents(result):
    """后台整理好的那一份。同一轮有几份时用最新的。"""
    found = []
    for document in sorted((one for one in result.get('context_documents') or [] if isinstance(one, dict)), key=lambda one: one.get('revision') if type(one.get('revision')) is int else 0):
        value = document.get('value') if isinstance(document.get('value'), dict) else {}
        block = value.get('block') if isinstance(value.get('block'), dict) else {}
        payload = block.get('payload') if isinstance(block.get('payload'), dict) else {}
        if block.get('schema') == SCHEMA and isinstance(payload.get('items'), list):
            found = [row for row in (_tidy(one) for one in payload['items'] if isinstance(one, dict)) if row]
    return found[:6]


def from_answer(answer):
    """只写在回答里的。只认带平台名的编号行。"""
    lines = []
    for line in str(answer or '').split('\n'):
        row = re.match(r'\s*(?:[-*]\s+)?(?:\*\*)?\s*(\d{1,2})\s*[.、．)）]\s*(.+?)\s*$', line)
        if row:
            lines.append(row.group(2))
        elif lines and re.match(r'\s*(?:[-*]\s+)?(?:\*\*)?(?:商品)?(?:链接|价格|编号|平台)(?:\*\*)?\s*[：:]', line):
            lines[-1] += '｜' + line.strip()
    found = []
    for line in lines:
        links = LINK.findall(line)
        code = re.search(r'\[product:ext:([A-Z0-9_]+):([\w-]+)\]', line)
        text = re.sub(r'\[product:[^\]]*\]', '', line)
        text = re.sub(r'\[([^\]]*)\]\(https?:[^)]*\)', r'\1', text)
        text = re.sub(r'https?://\S+', '', text).replace('**', '').strip()
        marks = [one for one in re.finditer(r'[（(]([^（）()]*)[）)]|[｜|]\s*(?:平台[：:]\s*)?([^｜|]{2,6}?)\s*(?=$|[｜|])', text) if SHOP.search(one.group(1) or one.group(2) or '')]
        if not marks and not code:
            continue
        mark = marks[-1] if marks else None
        shop = SHOP.search(mark.group(0)).group(0) if mark else SHOPS.get(code.group(1), '站外')
        title = re.sub(r'[\s｜|]+$', '', text[:mark.start()] if mark else re.split(r'[｜|]', text)[0])
        after = text[mark.start():] if mark else ''
        price = re.search(r'[¥￥]\s*(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*元', after)
        number = code.group(2) if code else (re.search(r'(?<!\d)(\d{9,20})(?!\d)', after) or [None, ''])[1]
        if not title:
            continue
        url, label = _entry(title, shop, next((one for one in links if page_of(one)), ''), number)
        found.append({'title': title, 'shop': shop, 'price': (price.group(1) or price.group(2)) if price else '', 'url': url, 'open': label, 'image': '', 'code': code.group(0) if code else ''})
    return found[:6]


def from_analysis(model):
    """没问就分析了的：只摆出它分析的是哪一个，等用户认。"""
    title = cards.clean(model.get('title'))
    if not title:
        return []
    price = re.search(r'(\d+(?:\.\d+)?)\s*元|[¥￥]\s*(\d+(?:\.\d+)?)', cards.clean(model.get('price_summary')))
    url = next((page_of(one.get('url')) for one in model.get('citations') or [] if isinstance(one, dict) and page_of(one.get('url'))), '')
    shop = '淘宝' if 'taobao' in url else '天猫' if 'tmall' in url else '京东' if 'jd.com' in url else ''
    raw_pic = model.get('thumbnail') or model.get('image') or model.get('pic_url') or model.get('image_url') or ''
    return [{'title': title, 'shop': shop, 'price': (price.group(1) or price.group(2)) if price else '', 'url': url, 'open': '打开商品页' if url else '',
             'image': env_origin.normalize_alicdn_image(cards.comparison_source(raw_pic)), 'code': ''}]


def find(result, answer, model=None):
    """这一轮该摆给用户认的几个。model 是站外商品的分析；筛电有卖的不会走到这里。"""
    return from_documents(result) or (from_answer(answer) if NONE_HERE.search(answer or '') else []) or (from_analysis(model) if model else [])


BROKEN = re.compile('超时|失败|没能|未能|暂时无法|出错|异常')


def lost(answer):
    """站外这次没查成时说的话。没查成和没有这款是两回事。查到了、或者说的是别的事，返回空。"""
    if not (NONE_HERE.search(answer or '') and BROKEN.search(answer)):
        return ''
    return '筛电没有卖这款。去别的平台找的时候这次没查成，不代表没有这款。\n\n可以让我再找一次，或者发商品链接给我，直接分析那一款。\n'


# —— 用户选了哪一个 ——

def _tight(text):
    return re.sub(r'[\W_]+', '', str(text or '').lower())


def picked(offers, text):
    """“第 2 个”“就看这个：名称”。名称对得上最优先；带了名称却对不上的，可能点的是旧卡片，不按序号猜。"""
    text = str(text or '').strip()
    if not offers or not text:
        return None
    want = _tight(text)
    hits = [one for one in offers if len(_tight(one['title'])) >= 6 and (_tight(one['title']) in want or _tight(one['title'])[:40] in want)]
    if hits:
        return max(hits, key=lambda one: len(one['title']))
    if len(text) > 24 or re.search('不是|都不|别的|其他|换', text):
        return None
    found = re.search('第\\s*([一二两三四五六1-6])\\s*(?:个|款|件|条)?', text) or re.fullmatch('(?:选|看|要|就)?\\s*([1-6])\\s*(?:号|吧|。)?', text)
    if found:
        number = ORDER.get(found.group(1)) or int(found.group(1))
        return offers[number - 1] if number <= len(offers) else None
    if len(offers) == 1 and re.match('(?:是的?|对的?|嗯|没错|就是|就看|就这|确认|可以)', text):
        return offers[0]
    return None


def ask_about(offer, question=''):
    """交给后台的话。名称、平台、价格和链接都写上，免得又分析成别的一款。"""
    about = '，'.join(part for part in (offer.get('shop'), '¥' + offer['price'] if offer.get('price') else '') if part)
    page = offer.get('url') if offer.get('open') == '打开商品页' else ''
    question = re.sub(r'\s+', ' ', str(question or '')).strip()[:200]
    return '%s，直接分析，不用再列候选：%s%s %s %s\n用户想知道：%s' % (SURE, offer['title'], '（%s）' % about if about else '', offer.get('code') or '', page, question or '值不值得买，宣传和实际是不是一致，口碑怎么样')


def outgoing(saved, text):
    """这句话该怎么交给后台。返回（要发的话，选中的那一个，是不是已经认准）。"""
    offer = picked((saved or {}).get('offers'), text)
    if offer:
        return ask_about(offer, saved.get('question')), offer, True
    if any(page_of(one) for one in LINK.findall(str(text or ''))) or SURE in str(text or ''):
        return text, None, True
    if ASKED.search(text) and not OTHER.search(text) and not HERE.search(text):
        return text + HINT, None, False
    return text, None, False


def settled(saved, model):
    """之前认准过的就是这一款，接着问时不用再认一遍。"""
    chosen = (saved or {}).get('chosen') or {}
    return bool(chosen) and alike(chosen.get('title'), model.get('title')) >= 0.3


# —— 图 ——

_ALICDN_IMG_HOSTS = frozenset({'img.alicdn.com', 'gw.alicdn.com'})
_ALICDN_IMG_PATH_RE = re.compile(r'^/(?:i[1-4]|img|bao|imgextra|tfscom)/')
_JD_IMG_HOST_RE = re.compile(r'^(?:img\d*|m)\.360buyimg\.com$')


def _picture(url):
    """站外商品小图：严格白名单（淘宝/天猫 alicdn 与京东 360buyimg），不跟跳转。"""
    normalized = env_origin.normalize_alicdn_image(url or '')
    if not normalized or re.search(r'[\x00-\x20\x7f]', normalized):
        return ''
    try:
        parsed = urllib.parse.urlsplit(normalized)
        port = parsed.port
    except ValueError:
        return ''
    if parsed.scheme != 'https' or parsed.username is not None or parsed.password is not None or port is not None:
        return ''
    host = (parsed.hostname or '').lower()
    unquoted = urllib.parse.unquote(parsed.path or '')
    if not unquoted.startswith('/') or '..' in unquoted.split('/') or '\\' in unquoted or re.search(r'[\x00-\x20\x7f]', unquoted):
        return ''
    if host in _ALICDN_IMG_HOSTS and _ALICDN_IMG_PATH_RE.match(unquoted):
        return 'https://%s%s' % (host, urllib.parse.quote(unquoted, safe='/!._-') + ('' if re.search(r'_\d+x\d+[^/]*$', unquoted) else '_300x300.jpg'))
    if _JD_IMG_HOST_RE.fullmatch(host) and len(unquoted) > 1:
        return 'https://%s%s' % (host, urllib.parse.quote(unquoted, safe='/!._-'))
    return ''


def _fetch(url, seconds, limit=120_000):
    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    try:
        request = urllib.request.Request(url, headers={'User-Agent': 'filtalgo-render-cards/1'})
        with urllib.request.build_opener(Stay()).open(request, timeout=seconds) as response:
            data = response.read(limit + 1)
    except (OSError, ValueError):
        return ''
    kind = cards.image_type(data, None)
    return 'data:%s;base64,%s' % (kind, base64.b64encode(data).decode('ascii')) if kind and len(data) <= limit else ''


def with_pictures(offers, seconds=4):
    """几张一起下，到点就不等了；拉取失败时保留已校验的白名单 HTTPS 图，非白名单一律置空。"""
    done, fallback, until, jobs = {}, {}, time.monotonic() + seconds, []
    for at, offer in enumerate(offers):
        raw_img = str(offer.get('image') or '').strip()
        if raw_img.startswith('data:image/'):
            done[at] = raw_img
            continue
        url = _picture(raw_img)
        if url:
            fallback[at] = url
            job = threading.Thread(target=lambda at=at, url=url: done.__setitem__(at, _fetch(url, seconds)), daemon=True)
            job.start()
            jobs.append(job)
    for job in jobs:
        job.join(max(0, until - time.monotonic()))
    ready = dict(done)
    return [{**offer, 'image': ready.get(at) or fallback.get(at) or ''} for at, offer in enumerate(offers)]


# —— 给用户看的 ——

CSS = '''
.fcard-root .ask{margin:-4px 0 6px;font-size:14px;line-height:22px;color:var(--soft)}
.fcard-root .offers-list li{display:grid;grid-template-columns:72px minmax(0,1fr) auto;gap:4px 14px;align-items:center;padding:12px 0;border-top:1px solid var(--line)}
.fcard-root .offers-list li.bare{grid-template-columns:minmax(0,1fr) auto}
.fcard-root .offers-list .photo{width:72px;height:72px;border-radius:14px}
.fcard-root .offers-list b{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;font-size:14.5px;font-weight:500;line-height:21px}
.fcard-root .offers-list p{display:flex;flex-wrap:wrap;gap:2px 10px;font-size:13px;line-height:20px;color:var(--soft)}
.fcard-root .offers-list p .yen{font-size:14px;color:var(--ink)}
.fcard-root .offers-list p a{color:var(--ink);text-decoration:underline;text-decoration-color:var(--edge);text-underline-offset:3px}
.fcard-root .offers-list~.quiet{padding-top:12px;border-top:1px solid var(--line)}
@container(max-width:560px){.fcard-root .offers-list li{grid-template-columns:64px minmax(0,1fr)}.fcard-root .offers-list li.bare{grid-template-columns:minmax(0,1fr)}.fcard-root .offers-list .photo{width:64px;height:64px}.fcard-root .offers-list li>.minor{grid-column:2;justify-self:start;min-height:32px;margin-top:4px;padding:0 14px;font-size:13.5px}.fcard-root .offers-list li.bare>.minor{grid-column:1}}
'''


def careful(offers):
    """从价格就能看出来要当心的。"""
    prices = sorted(float(one['price']) for one in offers if one.get('price'))
    return '价格从 ¥%s 到 ¥%s，差得比较多，可能是小样或不同规格，先打开看看。' % (('%g' % prices[0]), ('%g' % prices[-1])) if len(prices) > 1 and prices[-1] >= prices[0] * 1.8 else ''


def card(offers):
    one, live = len(offers) == 1, kit.LIVE.get() is not None
    rows = ''
    for number, offer in enumerate(offers, 1):
        line = ''.join(part for part in ('' if one else '<span>第 %d 个</span>' % number, '<span>%s</span>' % esc(offer['shop']) if offer['shop'] else '',
                                         kit.yen(offer['price']) if offer['price'] else '<span>未提供价格</span>',
                                         '<a href="%s" target="_blank" rel="noopener noreferrer" aria-label="%s">%s ↗</a>' % (esc(offer['url']), esc(offer['open'] + '：' + offer['title']), esc(offer['open'])) if offer['url'] else '') if part)
        rows += '<li%s>%s<div><b>%s</b><p>%s</p></div>%s</li>' % ('' if offer['image'] else ' class="bare"', kit.photo(offer['image']), esc(offer['title']), line,
                                                                 kit.act('study', '分析这个', 'minor', '分析这个：' + offer['title'], no=number, title=offer['title']))
    tail = '都不是的话，在对话中发商品链接。' if not one else '不是的话，在对话中发商品链接。'
    if not live:
        tail = ('在对话中回复“第几个”，再开始分析。' if not one else '是的话，在对话中回复“就是这个”。') + tail
    return '%s<article class="fcard-root"><section class="face">%s<p class="ask">筛电没有卖这款。%s认准了再分析，大约一分钟。%s</p><ul class="offers-list">%s</ul><p class="quiet">%s</p></section></article>' % (
        kit.style('.fcard-root', CSS), kit.top('是这一个吗？' if one else '你要看的是哪一个？'), '下面是在别的平台找到的，', esc(careful(offers)), rows, tail)


def candidates_state(offers):
    """Structured state payload for WorkBuddy single-card Candidates view (A10)."""
    items = []
    for no, offer in enumerate((offers or ())[:6], 1):
        img = offer.get('image') or ''
        items.append({
            'no': no,
            'title': str(offer.get('title') or ''),
            'shop': str(offer.get('shop') or ''),
            'price': str(offer.get('price') or ''),
            'url': str(offer.get('url') or ''),
            'open': str(offer.get('open') or ''),
            'image': env_origin.normalize_alicdn_image(img) if img.startswith('https://') else img,
            'code': str(offer.get('code') or ''),
        })
    return {'items': items, 'warning': careful(offers or ())}


def words(offers, opened=False):
    """聊天里的话。卡片打开了就不再逐个列。"""
    one = len(offers) == 1
    head = '筛电没有卖这款。在别的平台找到%s，先确认一下：' % ('一个' if one else ' %d 个' % len(offers)) if not opened else '筛电没有卖这款。在别的平台找到%s，在卡片里%s，再开始分析。' % (('一个', '确认是不是它') if one else (' %d 个' % len(offers), '选一个'))
    out = [head]
    if not opened:
        out.append('\n'.join('%d. **%s**%s%s' % (number, offer['title'].replace('*', ''), '（%s）' % '，'.join(part for part in (offer['shop'], '¥' + offer['price'] if offer['price'] else '未提供价格') if part),
                                                 ' · [%s](%s)' % (offer['open'], offer['url']) if offer['url'] else '') for number, offer in enumerate(offers, 1)))
    if careful(offers):
        out.append(careful(offers))
    out.append(('是的话回复“就是这个”' if one else '也可以直接回复“第几个”' if opened else '回复“第几个”') + '；%s，发商品链接给我。分析大约一分钟。' % ('不是的话' if one else '都不是的话'))
    return '\n\n'.join(out) + '\n'
