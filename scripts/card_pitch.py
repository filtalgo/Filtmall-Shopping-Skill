"""几款放在一起时，每款该说什么：适合谁、和别款差在哪、共同点有哪些。只搬用回答和标签里已有的字。"""
import re

import card_kit as kit

NUMBERS = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5}
CHOICE = re.compile(
    r'(?P<why>[^。；;\n]{2,70}?)(?:的(?:是)?|就|可以?|建议|直接|优先|首选|则|，)*(?:看|选|考虑|买|是)\s*\**第\s*(?P<number>[1-9一二两三四五])\s*款')
WISH = re.compile('^(?:如果|若|要是|假如|你)?(?=想|要|看重|更看重|在意|更在意|偏好|喜欢|预算|追求|需要|注重|怕|东西|经常|日常|通勤|送|给|优先|重视)')
MONEY = re.compile(r'(?:\d|[一二三四五六七八九十百千])\s*元|[¥￥]\s*\d')

NOT = re.compile('(?:不|别|勿|没必要)(?:要|建议|推荐|适合|太适合|能|必|该|用|会)?$')  # “不建议选第 2 款”不能当成推荐


def _why(text):
    """“三款都在 100 元以内：想最省钱、主打补水” -> “想最省钱、主打补水”。取不出短话就返回空。"""
    text = re.sub(r'[（(][^（）()]*[）)]|\*+|\s*\[\d+\]', '', text)
    text = re.split('[：:]', text)[-1].strip('，、 ')
    pieces = [piece.strip() for piece in text.split('，') if piece.strip()]
    starts = [at for at, piece in enumerate(pieces) if WISH.match(piece)]
    if not starts:
        return ''
    text = re.sub('^(?:如果|若|要是|假如)你?', '', '，'.join(pieces[starts[-1] if len('，'.join(pieces)) > 18 else starts[0]:]))
    while len(text) > 18 and re.search('[，、]', text):
        text = re.split('[，、](?=[^，、]*$)', text)[0]
    return text if 3 <= len(text) <= 18 else ''


def who_for(answer):
    """回答里“要轻便省事优先看第 1 款”这样的话，按款号取出前半句。同一款说了几次用第一次的。"""
    found = {}
    for hit in CHOICE.finditer(answer or ''):
        number = NUMBERS.get(hit['number']) or int(hit['number'])
        why = '' if NOT.search(hit['why']) else _why(hit['why'])
        if why and number not in found:
            found[number] = why
    return found


def numbers(items):
    """卡片上写第几款：后端给的次序不重复就用它，这样和回答里的“第 2 款”对得上。"""
    ranks = [item.get('rank') for item in items]
    fine = all(type(rank) is int and 0 < rank < 100 for rank in ranks) and len(set(ranks)) == len(ranks)
    return ranks if fine else list(range(1, len(items) + 1))


CHEAP = re.compile('预算(?:更|最|较)?(?:省|紧|低|有限)|价格(?:更|最)低|便宜|省钱')


def _cheapest(items):
    prices = {}
    for at, item in enumerate(items):
        try:
            prices[at] = float(item.get('price') or '')
        except ValueError:
            return set()
    return {at for at, price in prices.items() if price == min(prices.values())}


def attach_who(items, answer):
    """说“预算紧”“最便宜”的，只有卡片上这款真是最便宜的才留；回答可能说的是另一个规格的价。"""
    told, cheapest = who_for(answer), _cheapest(items)
    for at, (number, item) in enumerate(zip(numbers(items), items)):
        why = told.get(number, '')
        if at not in cheapest:
            why = '、'.join(part for part in re.split('[、，]', why) if not CHEAP.search(part)) if CHEAP.search(why) else why
        item['who'] = why if len(why) >= 3 else ''


def telling(tags):
    """价格旁边已经写了钱数，标签里的“300元以内”不再占地方。"""
    return [text for text in tags if not MONEY.search(text)]


def common(items):
    """每一款都有的标签，只在最上面说一次。"""
    if len(items) < 2:
        return []
    rows = [telling(item.get('hit_tags') or []) for item in items]
    return [text for text in rows[0] if all(text in row for row in rows[1:])]


# 离开原来的句子就读不通：“既标注独立小包装”（后半句没了）、“这一款在糖上最轻”、“不想敷布膜时可选”
HALF = re.compile('^(?:筛电|既|又|同时|而且|并且|也|还|但|虽|因|由于|除了|这|该|本|它|其|属于|商品|包装明确|主打的?是|不想|偏好|希望|更?看重)|(?:可选|的话|(?<!小)时|、|(?<!温)和|与|及|那类.{0,4})$')


def headline(title, reason, tags=()):
    """商品名下面那句卖点：理由的头一句够短、单独也读得通就用它，否则用两个符合点，都没有才返回商品名（就是不写）。只写了价钱的不算一句话。"""
    lead = kit.short(reason, 4, 16).split('：')[0]
    if MONEY.search(lead) or re.match('[两三四五几]款[^，]{0,4}(?:都|均)|(?:都|均)', lead):  # 几款都一样的，不算这款的特点
        lead = ''
    if lead and len(lead) <= 16 and not HALF.search(lead) and not re.search('^(?:如果|若|想|适合[^，]*$)|最(?:清晰|专业|贴合|明确|合适)|数据|表现|标题|页面', lead):
        return lead
    return '，'.join(telling(tags)[:2]) or lead or title
