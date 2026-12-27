"""推荐卡里“评价”那一行：一条写得最具体的站内评价，查不到就没有这一行。

推荐的数据里不带评价，这里出卡时顺带匿名查一次公开网关，只发商品名，不带任何凭证。
几款同时查，最多等 LIMIT 秒；慢了、断了、对不上，都当作没有，不影响出卡。
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait

import env_origin
import link_response
import runtime_env
from card_kit import cite, esc

LIMIT = 2.5
MOST = 5
LONG = 80
AMOUNT = re.compile(r'\d+(?:\.\d+)?\s*(?:kg|g|ml|l|克|千克|公斤|毫升|升)(?![a-z])', re.I)
SPEC_TAIL = re.compile(r'\s*\d+(?:\.\d+)?\s*(?:kg|g|ml|l|克|千克|公斤|毫升|升)(?:\s*[/*×xX][^\s]*)?$', re.I)
COUNT = re.compile(r'(?:约|各|共)?\s*[\d一二两三四五六七八九十]+\s*(?:片|盒|瓶|袋|包|支|罐|条|枚|个|件)?装?')
EMPTY = re.compile('^(?:系统默认好评|默认好评|此用户没有填写评价)')
UNEASY = re.compile('刺痛|刺激|疼|泛红|发红|红肿|爆痘|长痘|闷痘|过敏|起疹|发痒|拉肚子|变质|异味|发霉')


def plain_title(title, specs=None):
    """剥离标题末尾的规格词和净含量后缀，使 product_feedback_get 命中商品主名称。"""
    full = re.sub(r'\s+', ' ', str(title or '')).strip()
    if not full:
        return ''
    if isinstance(specs, dict):
        raw_specs = [re.sub(r'\s+', ' ', str(v or '')).strip() for v in specs.values()]
    elif isinstance(specs, (list, tuple)):
        raw_specs = [re.sub(r'\s+', ' ', str(v or '')).strip() for v in specs]
    elif isinstance(specs, str):
        raw_specs = [re.sub(r'\s+', ' ', specs).strip()]
    else:
        raw_specs = []
    spec_values = [v for v in raw_specs if v and v != '默认']
    stripped = full
    candidates = ([' '.join(spec_values)] if len(spec_values) > 1 else []) + spec_values
    for suffix in candidates:
        if suffix and stripped.endswith(suffix):
            stripped = stripped[:-len(suffix)].strip()
    stripped = SPEC_TAIL.sub('', stripped).strip()
    return stripped or full


def _bare(text):
    return re.sub(r'\s+', '', str(text or '')).lower()


def _only_size(text):
    """去掉数量和标点就什么都不剩，说明这几个字只是规格。"""
    return not re.sub(r'[\W_x]+|[片盒瓶袋包支罐条枚]装?|每|约|默认', '', COUNT.sub('', AMOUNT.sub('', text)))


def _size(text):
    found = AMOUNT.search(str(text or ''))
    value = _bare(found.group()) if found else ''
    for old, new in (('千克', 'kg'), ('公斤', 'kg'), ('毫升', 'ml'), ('克', 'g'), ('升', 'l')):
        value = value.replace(old, new)
    return value


def same_goods(name, card):
    """网关按名字模糊找，会带出别的商品。名字一样，或只差结尾的规格，才算同一款。"""
    name, title = _bare(name), _bare(card.get('title'))
    if not name or not title.startswith(name):
        return False
    rest = title[len(name):]
    for word in sorted(re.split(r'\s+', str(card.get('spec') or '')), key=len, reverse=True):
        rest = rest.replace(_bare(word), '') if word else rest
    return _only_size(rest)


def uneasy(text):
    """用着不舒服的。“没有刺激感”不算。"""
    return bool(UNEASY.search(re.sub(r'(?:没有?|不会?|无|未)[^，。；！\n]{0,16}', '', text)))


def choose(records, card):
    """留一条写得最具体的，已购的先于受邀体验的。有人用着不舒服，在后面再补一条，好的坏的都不单独拿出来。"""
    known = {_size(found.group()) for text in (card.get('title'), card.get('spec'), *(text for text in card.get('dimensions') or [] if re.match('规格|净含量|容量', str(text)))) for found in AMOUNT.finditer(str(text or ''))}
    rows = []
    for one in records if isinstance(records, list) else []:
        if not isinstance(one, dict) or not same_goods(one.get('goodsName'), card):
            continue
        words, spec = re.sub(r'\s+', ' ', str(one.get('content') or '')).strip(), str(one.get('skuSpec') or '').strip()
        spec = '' if re.match('https?:', spec) else spec
        kind = {'TESTER_FEEDBACK': '受邀体验', 'PLATFORM_BUYER_REVIEW': '已购评价'}.get(one.get('sourceType'))
        if not kind or not words or EMPTY.match(words) or spec and not _only_size(spec) and _bare(spec) not in _bare(str(card.get('title')) + str(card.get('spec'))):
            continue  # 规格里写着别的东西（面膜底下记着面霜），不是这一款的
        rows.append({'other': bool(_size(spec) and known and _size(spec) not in known),  # 同一款的另一个规格，可以给看，但要写明
                     'words': words, 'spec': spec, 'kind': kind, 'day': str(one.get('publishedAt') or '')[:10], 'edited': one.get('contentNature') == 'EDITED',
                     'by': str(one.get('organizer') or '').strip()[:40], 'paid': str(one.get('benefitDisclosure') or '').strip()[:20]})
    if not rows:
        return None
    rank = lambda row: (not uneasy(row['words']), not row['other'], row['kind'] == '已购评价' and len(row['words']) >= 8, len(row['words']) <= LONG, len(row['words']) if len(row['words']) <= LONG else -len(row['words']))
    best = max(rows, key=rank)
    bad = [] if uneasy(best['words']) else [row for row in rows if uneasy(row['words'])]
    return {'rows': [best, *([max(bad, key=rank)] if bad else [])], 'total': len(rows)}


def html(voices):
    if not voices:
        return ''
    out, first = [], voices['rows'][0]
    for at, row in enumerate(voices['rows']):
        words = row['words']
        if len(words) > LONG:
            cut = max(words.rfind(mark, 0, LONG) for mark in '。！？；')
            words = words[:cut + 1 if cut > 30 else LONG] + '……'
        tester = row['kind'] == '受邀体验'
        about = [row['kind'], '体验的是另一规格 ' * row['other'] + row['spec'], row['day'], '由%s组织' % row['by'] if tester and row['by'] and (at == 0 or row['by'] != first['by']) else '', row['paid'] if tester and (at == 0 or row['paid'] != first['paid']) else '', '文字经过整理' if row['edited'] else '',
                 '共 %d 条' % voices['total'] if at == 0 and voices['total'] > 1 else '']
        out.append('%s%s<span class="from">%s</span>' % ('也有人不适应：' if at else '', cite(words), esc('，'.join(text for text in about if text))))
    return '<br>'.join(out)


def _ask(title, gateway_origin=None):
    data = link_response.call(
        'product_feedback_get',
        {'goodsName': title, 'type': 'tester_review', 'pageNumber': 1, 'pageSize': 20},
        LIMIT,
        gateway_origin,
    )
    return ((data or {}).get('result') or {}).get('records')


def _resolve_origins(gateway_origin=None, buyer_origin=None):
    if buyer_origin is not None:
        active_buyer = str(buyer_origin).strip().rstrip('/')
    elif gateway_origin is not None:
        active_buyer = env_origin.resolve_buyer_mobile_origin(gateway_origin)
    else:
        active_buyer = runtime_env.buyer_mobile_origin().rstrip('/')
    if gateway_origin is not None:
        active_gateway = str(gateway_origin).strip().rstrip('/')
    elif buyer_origin is not None:
        active_gateway = env_origin.resolve_gateway_origin(active_buyer)
    else:
        active_gateway = runtime_env.gateway_origin().rstrip('/')
    return active_gateway, active_buyer


def attach(cards, ask=None, limit=LIMIT, gateway_origin=None, buyer_origin=None):
    """给前几款加上 voices。支持 prod 与 pre，任何一款没查到都不报错。"""
    active_gateway, active_buyer = _resolve_origins(gateway_origin, buyer_origin)
    buyer_prefix = active_buyer + '/'
    wanted = [
        card for card in cards[:MOST]
        if card.get('title') and str(card.get('url') or '').startswith(buyer_prefix)
    ]
    if not wanted:
        return
    def query(card):
        name = plain_title(card.get('title'), card.get('spec'))
        return ask(name) if ask is not None else _ask(name, active_gateway)
    end, pool = time.monotonic() + limit, ThreadPoolExecutor(max_workers=len(wanted))
    jobs = {pool.submit(query, card): card for card in wanted}
    done, _ = wait(jobs, timeout=max(0, end - time.monotonic()))
    pool.shutdown(wait=False, cancel_futures=True)
    for job in done:
        try:
            jobs[job]['voices'] = choose(job.result(), jobs[job])
        except Exception:
            pass
