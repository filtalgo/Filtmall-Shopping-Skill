"""从分析资料里挑出能放大看的数字，去掉重复的话。资料里没写的不补、不算。"""
import re

import card_kit as kit
from citations import alike

PRICEY = re.compile('划算|性价比|物超所值|单价[^，、；]{0,4}[高低贵]|(?:价格|售价|定价)[^，、；\\d]{0,4}(?:高|低|贵|便宜)|价格优势|偏贵|便宜|同价位|中等价位|每克蛋白[^，、；]{0,3}\\d|单片成本|成本最低|溢价|价格[^，、；]{0,4}槽点|官方价')
COMPARED = re.compile('同款同规格|同规格')


def unpriced(text, basis=''):
    """没有同规格的价格可比时，不留“划算”“单价偏高”这类话，同一款不会一次说贵一次说便宜。basis 是有没有比过价的依据。"""
    text = str(text or '')
    if not PRICEY.search(text) or COMPARED.search(basis):
        return text
    out = ''
    for piece in re.findall('[^，；。]+[，；。]?', text):
        body, end = (piece[:-1], piece[-1]) if piece[-1] in '，；。' else (piece, '')
        if PRICEY.search(body):
            turn = re.match('但是?|不过', body)
            kept = [part for part in body[turn.end() if turn else 0:].split('、') if not PRICEY.search(part)]
            if not kept or '、' not in body:
                at = max(out.rfind('；'), out.rfind('。')) + 1
                if re.match(r'\**(?:如果|若|要是|假如|想要?|对)', out[at:]):  # “如果预算敏感，它并不划算”：结论去掉了，前提也不留
                    out = out[:at]
                if end in '；。' and end and out:
                    out = out.rstrip('，；。') + end
                continue
            body = (turn.group(0) if turn else '') + '、'.join(kept)
        out += body + end
    out = out.strip('，； ')
    if out.count('**') % 2:
        out = out.replace('**', '')
    return out if len(re.findall('[\u4e00-\u9fff]', out)) >= 4 else ''


NUMBER = r'(\d+(?:\.\d+)?)\s*'
NUTRIENTS = (
    ('热量', re.compile(NUMBER + r'(千卡|大卡|kcal|千焦|kJ)', re.I)),
    ('蛋白质', re.compile(r'蛋白质?(?:含量)?[约≥:： ]*' + NUMBER + '(g|克)', re.I)),
    ('脂肪', re.compile(r'脂肪(?:含量)?[仅约≤:： ]*' + NUMBER + '(g|克)', re.I)),
    ('钠', re.compile(r'钠(?:含量)?[仅约≤:： ]*' + NUMBER + '(mg|毫克)', re.I)),
    ('碳水', re.compile(r'碳水(?:化合物)?(?:含量)?[仅约≤:： ]*' + NUMBER + '(g|克)', re.I)),
)
PRICE = re.compile(r'(\d+(?:\.\d+)?(?:\s*[–\-~～至]\s*\d+(?:\.\d+)?)?)\s*元(?:\s*[/每]\s*(根|片|包|袋|盒|瓶|支|罐|件|条|个))')


def nutrition(facts):
    """只认同一句里写了“每 100 克”、又至少有两项的营养数字，不把几句话里的拼在一起。"""
    for text in facts:
        found = re.search(r'每\s*100\s*(g|克|ml|毫升)(.*)', text, re.I | re.S)
        if not found:
            continue
        part = re.split('[；;。（(]', re.sub(r'（[^（）]*(?:NRV|\d%)[^（）]*）|^[）)]?[：:]', '', found.group(2)))[0]
        rows = [(name, hit.group(1) + ' ' + hit.group(2)) for name, rule in NUTRIENTS for hit in [rule.search(part)] if hit]
        rows = [(name, '%d 千卡' % round(float(value.split()[0]) / 4.184)) if re.search('kJ|千焦', value, re.I) else (name, value) for name, value in rows]
        if len(rows) >= 2:
            return rows, '100 ' + ('毫升' if found.group(1).lower() in ('ml', '毫升') else '克')
    return [], ''


def metrics(view):
    """最多四个大字：网上价（写了每根、每盒才放，没说多大一份的不放；筛电有卖时标题旁已有价格）加营养数字。返回（指标，说明）。"""
    rows, base = nutrition(view['facts'])
    price = None if view['in_stock'] else PRICE.search(view['price_summary'] or '')
    if price:
        rows = [('网上价，每' + price.group(2), re.sub(r'\s', '', price.group(1)) + ' 元')] + rows
    if len(rows) < 2:
        return [], ''
    outside = any(re.search('第三方[^，。；]{0,8}(?:数据库|数据|平台)|食物数据库', text) for text in view['facts'] + [view['caveat'] or ''])
    return rows[:4], '每 %s的含量%s' % (base, '，数字来自第三方数据库，以包装为准' if outside else '') if base else ''


BUY = re.compile('值得买|值得考虑|可以考虑|值得入|可以买|可以入|适合|划算|推荐买|不建议|不推荐|别买|谨慎|再决定')


IF = re.compile('^(?:如果|若|要是|假如|只要|作为|当作|当成)')


def on_condition(text):
    """“如果当加餐，值得买；如果靠它减肥，期望要降低”：条件和结论一起放大，另一半跟在后面，不能只剩“值得买”。"""
    sentence = re.split('。', kit.plain(text))[0]
    halves = [half.strip() for half in re.split('；|，?但是?|，?不过', sentence) if half.strip()]
    parts = halves[0].split('，') if halves else []
    at = next((at for at, part in enumerate(parts[1:3], 1) if BUY.search(part)), 0)
    if not at or not IF.match(parts[0]):
        return None
    lead = re.sub('^(?:如果|若|要是|假如)(?:你)?(?:(?:是|只是)?把[^，]{1,16}?(?=当作|当成|作为))?', '', '，'.join(parts[:at + 1]))
    if len(lead) > 40:
        lead = '，'.join(parts[:at + 1])
    return lead, '；'.join(part for part in ['，'.join(parts[at + 1:])] + halves[1:] if part)


AGAINST = re.compile('不建议|不推荐|不适合|不划算|不值得|不太?值|别买|没必要|谨慎|慎')
FAVOUR = re.compile('值得|可以(?:买|考虑|入)|合理|适合|推荐|放心买')
WHO = re.compile('^(?:想|需要|追求|看重|更看重|在意|预算|喜欢)|(?:的人|人群|皮|肌|党)(?:，|、|可以|值得|适合|$)')


def by_person(text):
    """“如果你是干皮，入手合理；油皮，不建议买”：看人的结论。大字写适合谁，后面写不适合谁，不能只剩“不建议买”。"""
    text = re.sub(r'^\s*(?:先给结论|先说结论|一句话结论|整体结论|结论)[：:，]?\s*', '', kit.plain(text))
    halves = [re.sub('^(?:但是?|不过|而)', '', half.strip()) for half in re.split('[；。]', text) if half.strip()]
    good = next((half for half in halves if FAVOUR.search(half) and not AGAINST.search(half) and (IF.match(half) or WHO.search(half))), '')
    bad = next((half for half in halves if AGAINST.search(half) and (IF.match(half) or WHO.search(half))), '')
    if not good or not bad or re.search('当作|作为|当成', good.split('，')[0]):
        return None
    strip = lambda half: re.sub('^(?:如果|若|要是|假如)你?', '', half)
    parts, who = strip(good).split('，'), []
    for part in parts:
        if FAVOUR.search(part):
            break
        who.append(part)
    who = '，'.join(who)
    if not who:
        lead = parts[0]
    elif who.startswith('是'):
        lead = '适合' + who[1:]
    else:
        lead = '适合' + who + ('' if re.search('(?:的人|人群|皮|肌|党)$', who) else '的人')
    return (lead, strip(bad)) if len(lead) <= 40 else None


def flipped(lead, text):
    """大字只剩“不建议买”，原话却是有人适合、有人不适合。"""
    return bool(re.fullmatch('(?:也|就|则)?(?:不建议|不推荐|不值得|不适合|别)(?:购买|入手|买|入)?', lead) and any(
        FAVOUR.search(half) and not AGAINST.search(half) for half in re.split('[；。，]', kit.plain(text))))


def bluntly(text):
    """“可以买，但更适合当解馋小零食，而不是……”：开头那几个字太短，把后面那半句一起放大。"""
    text = re.sub(r'^\s*(?:先给结论|先说结论|一句话结论|结论)[：:，]?\s*', '', kit.plain(text))
    parts = [part.strip() for part in re.split('，', re.split('[。；]', text)[0]) if part.strip()]
    if len(parts) < 2 or len(parts[0]) > 6 or not BUY.search(parts[0]) or len(parts[1]) > 26:
        return None
    return parts[0] + '，' + parts[1], '，'.join(parts[2:])


def undash(text):
    """“钠偏高——值得买”：破折号一边是判断，就当逗号，不能和前一句连着放大。"""
    def turn(found):
        return found.group(1) + ('，' if BUY.search(found.group(1)) or BUY.search(found.group(2)) else '——')
    return re.sub('([^，；。—]*)——+(?=([^，；。—]*))', turn, text or '')


def judgement(text):
    """长结论里挑出“值不值得买、适合谁”的那半句放大，转折的另一半跟在后面。

    开头那半句已经是判断，或者整段没有这类话，就返回空，照原来的办法取。
    """
    text = re.sub(r'^\s*(?:先给结论|先说结论|一句话结论|结论)[：:，]?\s*', '', text or '')
    text = re.sub(r'(值得买|值得入|不建议买|不建议|不推荐|不值得买)[：:]', r'\1，', kit.plain(text))
    conditional = on_condition(text)
    if conditional:
        return conditional
    parts = [re.sub('^它?(?=属于)', '', part.strip()) for part in re.split('[，；。]', text) if part.strip()]
    if len(parts) > 1 and re.match('(?:按|根据|从|就|基于|综合)[^，]{0,12}(?:看|来说|而言|资料|信息|数据)$', parts[0]):
        parts = parts[1:]
    told = re.compile('(?:无同款|没有|未上架).*在售|(?:商城|商品库).*(?:未|没有?)(?:检索|查|找)到')  # “筛电没有卖”上面已经写了
    left = [part for at, part in enumerate(parts) if not (at < 2 and told.search(part))]
    if left and len(left) < len(parts) and not any(BUY.search(part) for part in left):
        return left[0], left[-1] if len(left) > 1 else ''
    if not parts or BUY.search(parts[0]):
        return None
    at = next((at for at, part in enumerate(parts) if BUY.search(part)), len(parts))
    if at + 1 < len(parts) and re.match('前提|只要', parts[at + 1]) and len(parts[at] + parts[at + 1]) <= 38:  # “值得买，前提是……”：前提跟结论一起放大，前面说的好坏放后面
        before = re.split('[；。]', text.split(parts[at])[0])[-1].strip('， ')
        return parts[at] + '，' + parts[at + 1], before if len(before) <= 40 else kit.short(before)
    found = [re.sub('^(?:但是?|不过|而|整体|总体)', '', part) for part in parts if BUY.search(part)]
    if not found or len(found[0]) > 34:
        return None
    turn = re.search('[，；。]?(但是?|不过)([^；。]{4,})', text)  # 说完适合谁，接着说不好的那半句，比再夸一句有用
    bad = turn.group(2).split(found[0])[0].strip('， ') if turn else ''  # 判断那句本来就在后半截里时，只取它前面的
    if len(bad) >= 6 and not BUY.search(bad.split('，')[0]):
        return found[0], '但' + kit.short(bad, 6, 26)
    return found[0], found[1] if len(found) > 1 else kit.short(parts[0])


def figures_row(rows, note):
    if not rows:
        return ''
    def big(value):  # 数大、单位小，四个才排得下一行
        found = re.fullmatch(r'([约≥≤]?[\d.]+(?:\s*[–\-~～至]\s*[\d.]+)?)\s*(\D+)', value)
        return '%s<small>%s</small>' % (kit.esc(found.group(1)), kit.esc(found.group(2))) if found else kit.esc(value)
    cells = ''.join('<div><b>%s</b><span>%s</span></div>' % (big(value), kit.esc(label)) for label, value in rows)
    return '<div class="figures">%s</div>%s' % (cells, '<p class="quiet base">%s</p>' % kit.esc(note) if note else '')


NO_PROOF = re.compile('未核验到|没有核验到|无法核验|未见(?:诸|到)?|没有公开依据|无公开依据|未给出|不能当作')


def proof(reality):
    """查证结果里明说没查到依据的才标出来，其余不替它下判断。"""
    return '没查到依据' if NO_PROOF.search(reality) else ''


def unsaid(texts, told):
    """去掉前面几乎原样说过的：数字全部出现过，而且字面重合过半。没有数字的一律留着。"""
    return [text for text in texts if len(kit._figures(text)) < 1 or kit.fresh([text], told) or max([alike(text, one) for one in told] or [0]) < 0.5]
