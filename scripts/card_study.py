"""商品详情和选购分析两张卡的 HTML。最上面是结论或这一款，下面用标签页分开放依据：参数、评价、店铺与售后、比价、来源。"""
import re
from datetime import date

import card_alerts
import card_facts
import card_kit as kit
import card_parts as parts
import env_origin
from card_kit import cite, esc
from card_parts import saving, shop_rows
from card_pitch import headline
from citations import covered

STUDY_CSS = '''
.fcard-root .solo.bare{grid-template-columns:minmax(0,1fr)}.fcard-root .solo.bare>*{grid-column:1}
.fcard-root .skus{margin-top:16px}
.fcard-root .fcard-sku-static-list{display:flex;flex-wrap:wrap;gap:8px}
.fcard-root .fcard-sku-static-list li{padding:6px 14px;border-radius:18px;background:var(--lift);box-shadow:inset 0 0 0 1px var(--edge);font-size:13.5px;line-height:20px}
.fcard-root .fcard-sku-static-list .now{box-shadow:inset 0 0 0 1.5px var(--ink);font-weight:500}
.fcard-root .fcard-sku-static-list .out{box-shadow:none;background:none;color:var(--soft);text-decoration:line-through}
.fcard-root .solo .buy+.quiet{grid-column:2}
.fcard-root .offers{display:grid;gap:6px;font-size:14px;line-height:22px}
.fcard-root .offers a{text-decoration:underline;text-decoration-color:var(--edge);text-underline-offset:3px}
.fcard-root .offers b{font-weight:600;color:var(--hot-ink)}
.fcard-root .said{padding:10px 0}.fcard-root .said+.said{border-top:1px solid var(--line)}
.fcard-root .sources li{display:grid;grid-template-columns:22px 1fr;padding:6px 0;font-size:14px}
.fcard-root .sources i{font-style:normal;color:var(--soft)}
.fcard-root .sources a{text-decoration:underline;text-decoration-color:var(--edge);text-underline-offset:3px}
.fcard-root .tabs .minor{margin-top:12px}
.fcard-root .subject{display:grid;grid-template-columns:auto minmax(0,1fr);gap:20px;align-items:start}
.fcard-root .subject .photo{width:148px;height:148px;border-radius:18px}
.fcard-root .subject .name{font-size:13.5px;font-weight:400;line-height:20px;color:var(--soft)}
.fcard-root .verdict{margin-top:4px;font-size:22px;font-weight:600;line-height:31px;letter-spacing:-.015em;text-wrap:pretty}
.fcard-root .rest{margin-top:6px;font-size:15px;color:var(--soft)}
.fcard-root .offer{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px;margin-top:10px}.fcard-root .offer .yen{font-size:26px;line-height:34px}
.fcard-root .figures{display:grid;grid-template-columns:repeat(auto-fit,minmax(96px,1fr));gap:12px;margin-top:18px;padding:14px 18px;border-radius:16px;background:var(--lift)}
.fcard-root .figures>div{min-width:0}
.fcard-root .figures b{display:block;font-size:22px;font-weight:600;line-height:30px;letter-spacing:-.02em;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.fcard-root .figures small{margin-left:2px;font-size:13px;font-weight:500;letter-spacing:0;color:var(--soft)}
.fcard-root .figures span{font-size:12.5px;color:var(--soft)}
.fcard-root .base{margin-top:6px}
.fcard-root .sides{display:grid;gap:20px 32px}
.fcard-root .sides h3{margin-bottom:6px;font-size:13px;font-weight:400;color:var(--soft)}
.fcard-root .says{display:grid;gap:10px;font-size:14.5px;font-weight:500;line-height:22px}
.fcard-root .says li{position:relative;padding-left:21px}
.fcard-root .says svg{position:absolute;left:0;top:0;width:13px;height:22px;stroke:var(--soft);stroke-width:2;overflow:visible}
.fcard-root .says.plus svg{fill:var(--hot);stroke:var(--hot)}
.fcard-root .says p{font-size:13.5px;font-weight:400;line-height:21px;color:var(--soft)}
.fcard-root .tail{margin-top:16px;padding-top:12px;border-top:1px solid var(--line);font-size:14px;color:var(--soft)}
.fcard-root .fcard-depuff-item{padding:11px 0}.fcard-root .fcard-depuff-item+.fcard-depuff-item{border-top:1px solid var(--line)}
.fcard-root .fcard-depuff-item h3{display:flex;flex-wrap:wrap;align-items:center;gap:2px 10px;font-size:15px;font-weight:500;line-height:23px}
.fcard-root .fcard-depuff-item p{font-size:14px;line-height:22px;color:var(--soft)}
.fcard-root .stamp{padding:1px 9px;border-radius:99px;box-shadow:inset 0 0 0 1px var(--edge);font-size:12.5px;font-weight:500;line-height:20px;color:var(--soft)}
.fcard-root .stamp.ok{box-shadow:none;background:color-mix(in srgb,var(--hot) 14%,transparent);color:var(--hot-ink)}
.fcard-root .known .plain{display:block}
.fcard-root .known>div{grid-template-columns:110px minmax(0,1fr)}
@container(min-width:561px){.fcard-root .sides{grid-template-columns:1fr 1fr}}
@container(max-width:560px){.fcard-root .subject{gap:14px}.fcard-root .subject .photo{width:96px;height:96px}.fcard-root .verdict{font-size:19px;line-height:27px}.fcard-root .offer .go{min-height:36px;padding:0 18px;font-size:14px}.fcard-root .figures{padding:12px 14px}.fcard-root .figures b{font-size:18px}.fcard-root .known>div{grid-template-columns:84px minmax(0,1fr)}.fcard-root .solo .buy+.quiet{grid-column:1}}
'''


WHO = {'REGULATORY': '，监管部门公示', 'PUBLIC_REVIEW': '，网友评价'}


TRUE = re.compile('^(?:属实|真实|基本属实|确实|宣称属实)')
UNTRUE = re.compile('未核验到|没有核验到|无法核验|未见|没有公开依据|无公开依据|未给出|不能当作|不代表')
STAMPS = (('属实', TRUE), ('不一致', re.compile('不一致|不符|对不上')), ('无依据', UNTRUE), ('未说全', re.compile('不等于|，不是|不能等同|并非|并不是|不是零添加|不属于')))


def table(groups):
    """groups 是 [(小标题, [(名称, 内容)])]。同一个内容只列一次。"""
    seen, out = set(), ''
    for _, group in groups:
        rows = [row for row in group if row[1] and row[1].lower() not in seen]
        seen.update(value.lower() for _, value in rows)
        if rows:
            out += '<dl class="table fcard-param-grp">%s</dl>' % ''.join('<div><dt>%s</dt><dd>%s</dd></div>' % (esc(label), cite(value)) for label, value in rows)
    return out


def sources(citations):
    """citations 已归一。编号与正文里的角标对应。"""
    rows = []
    for item in sorted(citations, key=lambda one: one['index']):
        title = esc(item['title'])
        if item.get('url'):
            title = '<a href="%s" target="_blank" rel="noopener noreferrer">%s ↗</a>' % (esc(item['url']), title)
        note = '<br><span class="quiet">%s</span>' % esc(item['note']) if item.get('note') else ''
        rows.append('<li id="cite-%d"><i>%d</i><span>%s%s%s</span></li>' % (item['index'], item['index'], title, WHO.get(item['kind'], ''), note))
    return '<ol class="sources">%s</ol>' % ''.join(rows) if rows else ''


def linked(page, citations, place=''):
    """正文里的角标：有原文的点开原文，没有的把“看过的资料”那张卡升上来。"""
    urls = {item['index']: item.get('url') for item in citations}

    def one(found):
        number = int(found.group(1))
        if number not in urls:
            return ''
        if urls[number]:
            inner = '<a href="%s" target="_blank" rel="noopener noreferrer" class="out" aria-label="出处 %d">[%d]</a>' % (esc(urls[number]), number, number)
        else:
            inner = '<label class="cite" for="%s">[%d]</label>' % (place, number) if place else '[%d]' % number
        return '<sup class="fcard-cite-sup">%s</sup>' % inner
    return re.sub(r'<sup class="fcard-cite-sup">\[(\d+)\]</sup>', one, page)


EMPTY_REVIEWS = ('系统默认好评', '此用户没有填写评价', '默认好评')


def said(reviews):
    """只列写了字的评价。系统默认好评不列，也不拿条数充数。"""
    if not reviews:
        return ''
    written = [one for one in reviews['items'] if one['content'].strip('。 ') not in EMPTY_REVIEWS]
    body = '<p>%s</p>' % cite(reviews['summary']) if reviews.get('summary') else ''
    for one in written:
        tester = one['source_type'] == 'TESTER_FEEDBACK'
        spec = one.get('sku_spec') or ''
        who = [one.get('author_masked') or '', '受邀体验反馈' if tester else '已购', '' if re.match(r'https?://', spec) else spec, one.get('published_at') or '',
               '由%s组织' % one['organizer'] if tester and one.get('organizer') else '', one.get('benefit_disclosure') if tester else '']
        body += '<div class="said"><p>%s</p><p class="quiet">%s</p></div>' % (cite(one['content']), esc('，'.join(text for text in who if text)))
    return body


FIGURE = re.compile(r'(?:约|≥|≤)?\d[\d.]*\s*(?:L|升|kg|g|克|千克|ml|毫升|cm|mm|m|寸|英寸|mAh|W|V|Hz|GB|TB|%|片|支|层|小时|个月)', re.I)


def figures(params):
    """参数里最像“一个数”的几项，放大了看。"""
    found = []
    for _, group in params:
        for label, value in group:
            same = [one for one in found if one[1].lower() == value.lower() and not re.search('[长宽高厚深]', one[0] + label)]
            if len(label) <= 5 and FIGURE.fullmatch(value) and not same:
                found.append((label, value))
    return found[:3]


def merged(lines, told=()):
    """后面的话和前面的几乎一样，就不再列。"""
    kept = []
    for text in lines:
        if card_facts.unsaid([text], [*told, *kept]) and covered(text, ' '.join([*told, *kept])) < 0.8:
            kept.append(text)
    return kept


def split(text):
    """（亮的前半句，淡的解释）。前半句只有数字时，把后一小句也带上。"""
    pieces = re.split(r'(?<=[，；：])(?![^（“]*[）”])', text)
    head = pieces[0]
    for piece in pieces[1:]:
        if len(re.findall('[\u4e00-\u9fff]', head)) >= 5 and not re.search(r'^\D{0,6}\d[^，]*[，；：]$', head) or len(head) + len(piece) > 40:
            break
        head += piece
    return head.rstrip('，；：'), text[len(head):]


def rows(lines, css):
    """一条一段。前半句是结论，写亮；后面的解释写淡。"""
    out = ''
    for text in lines:
        text = kit.everyday(re.sub(r'[。；]\s*((?:\[\d+\])*)$', r'\1', text.strip()))
        head, rest = split(text)
        out += '<li>%s%s%s</li>' % (kit.HEX, cite(head), '<p>%s</p>' % cite(rest) if rest else '')
    return '<ul class="says %s">%s</ul>' % (css, out) if out else ''


def stamp(real):
    """这句宣传查下来怎样。只在查证结果明说时盖章。"""
    return next((word for word, rule in STAMPS if rule.search(real)), '')


def claims(depuffs):
    """商家说的几句，每句下面写查到的是什么。只在查证结果明说时盖章。"""
    out = ''
    for said, real in depuffs:
        word = stamp(real)
        said = said.strip('“”') if said.count('“') == 1 and said[0] == '“' else said
        real = re.sub('^(?:属实|真实)[：:，]', '', real)
        out += '<div class="fcard-depuff-item"><h3>%s%s</h3><p>%s</p></div>' % (cite(said if '“' in said else '“%s”' % said), '<span class="stamp%s">%s</span>' % (' ok' if word == '属实' else '', word) if word else '', cite(real))
    return out


def facts(lines, version=''):
    """“配料表：牛肉……”拆成名字和内容，没有名字的整段放着。"""
    body = '<div class="fcard-ver-pill"><dt>核对的款式</dt><dd>%s</dd></div>' % cite(version) if version else ''
    for text in lines:
        found = re.match(r'([^：，。；]{2,14}?)(?:（[^）]*）)?：(.+)$', text, re.S)
        body += '<div><dt>%s</dt><dd>%s</dd></div>' % (esc(found.group(1)), cite(found.group(2))) if found else '<div class="plain"><dd>%s</dd></div>' % cite(text)
    return '<dl class="table known">%s</dl>' % body if body else ''


def sides(pros, cons, caveat):
    """左边优点，右边购买前要留意的，对着看。"""
    left = '<div><h3>优点</h3>%s</div>' % rows(pros, 'plus') if pros else ''
    right = '<div><h3>购买前留意</h3>%s%s</div>' % (rows(cons, 'minus'), '<p class="%s">%s</p>' % ('tail' if cons else '', cite(caveat)) if caveat else '') if cons or caveat else ''
    return '<div class="sides">%s%s</div>' % (left, right) if left or right else ''


def detail(view):
    """上面和推荐里打开的那一款是同一个样子，下面几页是完整的依据。"""
    good = [text for text in view['good'] if not card_alerts.warns(text)]
    must = next((value for label, value in shop_rows(view['store']) if label == '退货' and value.startswith('不支持')), '')
    caveat = card_alerts.left(view['caveat'], bool(must))
    warnings = [text for text in kit.sentences(caveat) if text]
    say = headline(view['title'], view['reason'], good)
    skus = ''.join('<li%s>%s</li>' % (' class="now"' if one['now'] else ' class="out"' if one['out'] else '', esc(one['text'])) for one in view['skus'])
    evidence = ''.join('<p>%s%s</p>' % (
        cite(one['summary']) if one['summary'].startswith(one['publisher']) else '%s：%s' % (esc(one['publisher']), cite(one['summary'])),
        ' <a class="out" href="%s" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>' % esc(one['url']) if one['url'] else '') for one in view['evidence']
        if not one['url'] or one['url'] not in [source.get('url') for source in view['citations']])
    brand = view['brand'] or {}
    extra = [text for text in brand.get('qualifications') or [] if text != brand.get('brand_name') and text.strip('。') not in (brand.get('summary') or '')]
    about = ('<p class="said">%s</p>' % cite(brand['summary']) if brand.get('summary') else '') + kit.marks(extra)
    contact = kit.go(view['service_url'], '联系客服 ↗', 'minor') if view['service_url'] else ''
    listed = shop_rows(view['store'])
    reviews = said(view['reviews'])
    pages, places = kit.tabs(view['title'] + 'detail', [
        ('参数', table([('', [('当前规格', view['now'])])] + view['params'] if view['now'] else view['params']) if view['params'] or view['now'] else ''),
        ('宣传核对', '<p>%s</p>' % cite(view['depuff']) if view['depuff'] else ''),
        ('评价', reviews, reviews.count('<div class="said">') or ''),
        ('店铺与售后', table([('', listed)]) + about + contact),
        ('比价', kit.offers(view['samples'], 8), len(view['samples'])),
        ('来源', evidence + sources(view['citations']), max(1, len(view['citations'])))])
    hero = parts.pick({
        'photo': parts.shot(view['image']), 'say': esc(view['title']), 'sub': cite(say) if say != view['title'] else '',
        'cash': parts.cash(view['price'], view['unit_price'], view['origin_price'], view['stock']), 'save': saving(view['samples']),
        'must': parts.must(must, view.get('alerts') or ()), 'good': kit.marks(parts.few(good, say, kit.short(caveat), 6)), 'mind': kit.marks((), warnings[:4]),
        'buy': parts.buy(view['url'], view['title'], view['price'])}, css='solo' + ('' if view['image'] else ' bare'), tag='div')
    reason = '<p class="tail">%s</p>' % cite(view['reason']) if view['reason'] else ''
    body = '<section class="face">%s%s%s%s%s</section>' % (kit.top('商品详情', own=True), hero, '<ul class="skus fcard-sku-static-list">%s</ul>' % skus if len(view['skus']) > 1 else '', reason, pages)
    return linked('%s<article class="fcard-root">%s</article>' % (kit.style('.fcard-root', parts.pick_css('.fcard-root .solo') + STUDY_CSS), body), view['citations'], places.get('来源', ''))


def verdict(text, answer=''):
    """总的判断：大字一句，后面最多再跟一句。回答里明说了值不值得买就用它。资料开头是一串数字时，用回答里的结论；也没有就跳过数字那几句。"""
    lines = [line.strip() for line in re.sub(r'\*+|\s*\[\d+\]', '', answer or '').split('\n') if line.strip()]
    ended = next((re.split('结论是?[：:]', line, maxsplit=1)[1] for line in lines[:4] if re.search('结论是?[：:]', line)), '')  # 结论有时在第二段，或者在一句话的后半截
    text = card_facts.undash(text)
    opening = card_facts.undash(card_facts.unpriced((ended or (lines or [''])[0]).rstrip('。 '), text))
    opening = re.sub('^[^。；]{0,24}看你[^。；：]{0,12}：(?=如果|若|要是)', '', opening)  # “值得买，但要看你想要什么：如果……”只留后面具体的
    each = card_facts.by_person(opening) if opening else None
    if each:
        return each
    plainly = card_facts.bluntly(opening) or card_facts.judgement(opening) if opening else None
    if ended and not plainly:  # 结论第一句就是判断
        first, _, after = re.split('[；。]', opening)[0].partition('，')
        plainly = (first, after) if card_facts.BUY.search(first) and len(first) <= 34 else None
    if plainly and not card_facts.flipped(plainly[0], opening) and re.search('值得|不建议|不推荐|可以买|可以考虑|别买' + ('|适合' if ended else ''), plainly[0]) and plainly[0].count('“') == plainly[0].count('”') and not re.search('值不值|能不能|不能|所以|先说明|(?:看|来说|而言|来讲)$', plainly[0]):
        return plainly[0], '' if '值不值' in plainly[1] or plainly[1].count('“') != plainly[1].count('”') else plainly[1]
    clean = re.sub(r'\s*\[\d+\]', '', text).rstrip('。 ')
    judged = card_facts.by_person(clean) or card_facts.judgement(clean)
    if judged and not card_facts.flipped(judged[0], clean):
        return judged
    if len(re.findall(r'\d+(?:\.\d+)?\s*(?:g|mg|克|毫克|kJ|千焦|千卡|大卡|kcal|ml|%)', re.split('[，；。]', clean)[0], re.I)) >= 2:
        said = re.sub(r'\*+', '', answer).strip().split('\n')[0].rstrip('。 ')
        judged = card_facts.bluntly(said) or card_facts.judgement(said) if said else None
        # 借回答里的话要稳：反问、否定“给结论”、引号被切断的都不用
        if judged and card_facts.BUY.search(judged[0]) and judged[0].count('“') == judged[0].count('”') and not re.search('值不值|能不能|不能|所以|先说明', ' '.join(judged)):
            return judged
        clean = re.sub('^(?:而且|并且|且|但是?|不过)', '', '，'.join(part for part in re.split('[，；。：]', clean) if part.strip() and not re.search(r'\d', part))) or clean
    overall = re.search(r'(?:^|[，；。])(?:整体|总体|总的来说|综合来看)(?:来看|上)?，?(?:属于|是)?([^；。]{4,60})$', clean)
    if not overall and len(clean) <= 60:
        parts = re.split(r'[，；。]', clean, maxsplit=1)
        return parts[0], parts[1] if len(parts) > 1 else ''
    lead, _, rest = (overall.group(1) if overall else kit.short(clean, 8)).partition('，')
    last = re.split(r'[，；。]', clean)[-1]
    if not overall and kit.LIMITS.search(last) and last not in lead + rest:  # 结尾的限制不能丢
        rest = '，'.join(text for text in (rest, last) if text)
    return re.sub(r'^“([^“”]+)”$', r'\1', lead), rest


def old_price(text):
    """比价日期超过 90 天的，说明是旧价。"""
    dates = [date(*map(int, found)) for found in re.findall(r'(20\d\d)-(\d\d)-(\d\d)', text or '')]
    return text + '。比价数据较早，仅供参考。' if dates and (date.today() - min(dates)).days > 90 else text


PRICED = re.compile(r'(?:在售|售价|价格|在?卖|筛电|站内|参考价|标价)[^\d。；]{0,12}(?:[¥￥]\s*(\d+(?:\.\d+)?)|(?<!\d)(\d+(?:\.\d+)?)\s*元)|^\s*[¥￥]\s*(\d+(?:\.\d+)?)|^\s*(\d+(?:\.\d+)?)\s*元')
GRAVE = re.compile('过敏|致敏|刺痛|泛红|爆痘|不支持|处罚|召回|孕|高血压|儿童')


def cost_of(view):
    """价格先用商品自己的字段，没有就从价格说明、再从回答里找。“¥59.9”和“59.9 元”都认。"""
    if view.get('price'):
        return view['price']
    for text in (view['price_summary'], view.get('answer') if view['in_stock'] else ''):
        found = PRICED.search(re.sub(r'\*+', '', text or ''))
        if found:
            return next(value for value in found.groups() if value)
    return ''


def outside_offer(offer, cost):
    """站外商品：价格、在哪个平台、打开商品页。只有认准过的才有链接。"""
    if not cost and not offer.get('url'):
        return ''
    where = offer.get('shop') or '站外参考价'
    return '<div class="offer">%s<span class="quiet">%s</span>%s</div>' % (kit.yen(cost) if cost else '', esc(where), kit.go(offer.get('url'), (offer.get('open') or '打开商品页') + ' ↗', 'minor'))


def advice(caveat):
    """“以上是站外资料；下单前确认……”：说怎么做的那一句放在外面，其余的收到后面。"""
    lines = kit.sentences(caveat)
    told = next((text for text in lines if re.search('建议|确认|核对|先|慎|避免|不要|控制', text)), lines[0] if lines else '')
    return told, [text for text in lines if text != told]


def analysis(view):
    """最上面是判断和几个大数字。优点与不足、宣传核对、事实、资料来源各一页。"""
    lead, rest = verdict(view['summary'], view.get('answer') or '')
    offer, cost = view.get('offer') or {}, cost_of(view)
    cost = cost if view['in_stock'] else offer.get('price') or cost
    pros, cons = view['pros'][:2], sorted(view['cons'], key=lambda text: not GRAVE.search(text))[:3]
    say, left = advice(view['caveat'])
    extra = ['其他优点：' + re.sub('。$', '', text) for text in view['pros'][2:]] + ['其他留意：' + re.sub('。$', '', text) for text in view['cons'] if text not in cons] + ['其他提醒：' + text for text in left]
    numbers, base = card_facts.metrics(view)
    told = [text for text in view['pros'] + view['cons'] + [real for _, real in view['depuffs']] + [view['caveat']] if text]
    more = merged([text for text in view['facts'] + ['价格：' + old_price(view['price_summary']) if view['price_summary'] else ''] if text], told)
    if covered(view['summary'], ' '.join(told + more + [lead + rest])) < 0.75:  # 总的那段话里还有别处没说到的，留着
        more.append('总结：' + view['summary'])
    pages, places = kit.tabs(view['title'] + view['summary'], [
        ('优点与不足', sides(pros, cons, say)), ('宣传核对', claims(view['depuffs']), len(view['depuffs'])),
        ('查到的事实', facts(more + extra, view['version'])), ('来源', sources(view['citations']), len(view['citations']))])
    cash = '<div class="offer">%s%s</div>' % (kit.yen(cost) if cost else '', (parts.add(view['url'], view['title'], cost, 'go') and parts.add(view['url'], view['title'], cost, 'go') + kit.go(view['url'], css='minor')) or kit.go(view['url']) or kit.NO_LINK) if view['in_stock'] else outside_offer(offer, cost)
    face = '<div class="subject">%s<div><h3 class="name">%s</h3><h2 class="verdict">%s</h2>%s%s</div></div>%s' % (
        kit.photo(view['image']) or '<span></span>', esc(view['title'] if view['in_stock'] else re.sub(r'\s*[（(][^（）()]*(?:淘宝|天猫|京东|[¥￥])[^（）()]*[）)]\s*$', '', view['title'])), cite(lead), '<p class="rest">%s</p>' % cite(rest) if rest else '', cash,
        card_facts.figures_row(numbers, base))
    body = '<section class="face">%s%s%s</section>' % (kit.top('选购分析', '筛电在售' if view['in_stock'] else '筛电未上架', own=view['in_stock']), face, pages)
    return linked('%s<article class="fcard-root study">%s</article>' % (
        kit.style('.fcard-root', parts.pick_css('.fcard-root .solo') + STUDY_CSS), body), view['citations'], places.get('来源', ''))


def detail_state(view):
    """Structured state payload for WorkBuddy single-card Detail view."""
    ids = parts.goods_of(view.get('url') or '') or {}
    flat_params = []
    if view.get('now'):
        flat_params.append(['当前规格', str(view['now'])])
    for _, grp in view.get('params') or ():
        for k, v in grp or ():
            if k and v:
                flat_params.append([str(k), str(v)])
    return {
        'goods_id': str(view.get('goods_id') or ids.get('goodsId') or ''),
        'sku_id': str(view.get('sku_id') or ids.get('skuId') or ''),
        'title': str(view.get('title') or ''),
        'spec': str(view.get('now') or ''),
        'price': str(view.get('price') or ''),
        'unit_price': str(view.get('unit_price') or ''),
        'origin_price': str(view.get('origin_price') or ''),
        'availability': str(view.get('stock') or ''),
        'image': env_origin.normalize_alicdn_image(view.get('image') or '') if view.get('image') else '',
        'url': str(view.get('url') or ''),
        'skus': list(view.get('skus') or ()),
        'specs': list(view.get('skus') or ()),
        'params': flat_params,
        'samples': list(view.get('samples') or ()),
        'alerts': list(view.get('alerts') or ()),
        'caveat': str(view.get('caveat') or ''),
        'good': list(view.get('good') or ()),
        'service_url': str(view.get('service_url') or ''),
        'brand': view.get('brand') or {},
        'citations': list(view.get('citations') or ()),
    }


def analysis_state(view):
    """Structured state payload for WorkBuddy single-card Analysis view (A9 / A11)."""
    lead, rest = verdict(view.get('summary') or '', view.get('answer') or '')
    offer = view.get('offer') or {}
    cost = cost_of(view)
    cost = cost if view.get('in_stock') else (offer.get('price') or cost)
    numbers, base = card_facts.metrics(view)
    ids = parts.goods_of(view.get('url') or '') or {}
    depuffs = []
    for said_txt, real_txt in view.get('depuffs') or ():
        depuffs.append({'claim': str(said_txt), 'reality': str(real_txt), 'stamp': stamp(real_txt)})
    raw_img = (
        view.get('image')
        or (offer.get('image') if isinstance(offer, dict) else '')
        or view.get('thumbnail')
        or ''
    )
    if isinstance(raw_img, str) and raw_img.startswith('https://'):
        raw_img = env_origin.normalize_alicdn_image(raw_img)
    elif not (isinstance(raw_img, str) and raw_img.startswith('data:image/')):
        raw_img = ''
    return {
        'in_stock': bool(view.get('in_stock')),
        'goods_id': str(view.get('goods_id') or ids.get('goodsId') or ''),
        'sku_id': str(view.get('sku_id') or ids.get('skuId') or ''),
        'title': str(view.get('title') or ''),
        'version': str(view.get('version') or ''),
        'verdict_lead': lead,
        'verdict_rest': rest,
        'summary': str(view.get('summary') or ''),
        'price': str(cost or ''),
        'image': raw_img,
        'url': str(view.get('url') or offer.get('url') or ''),
        'figures': [[str(k), str(v)] for k, v in numbers],
        'figures_note': base,
        'pros': list(view.get('pros') or ()),
        'cons': list(view.get('cons') or ()),
        'depuffs': depuffs,
        'facts': list(view.get('facts') or ()),
        'caveat': str(view.get('caveat') or ''),
        'citations': list(view.get('citations') or ()),
    }
