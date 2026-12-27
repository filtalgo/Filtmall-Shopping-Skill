"""用户这次提的要求，每款逐条对：符合、不符合，还是页面没写。只对商品资料里已有的字和数，没写的就说没写。"""
import re

import card_kit as kit

PER = r'(?:含量)?(?:仅|约|为|只有|低至|高达)?[：: ]*(\d+(?:\.\d+)?)\s*(mg|毫克|g|克)'
# 要求里的说法，资料里叫什么，怎样算符合。界线取自 GB 28050 对固体食品的规定（每 100 克）
NUTRIENTS = (
    (re.compile('无糖|0糖|零糖'), '糖', r'(?<![\u4e00-\u9fff])(?:含)?糖', lambda grams: grams <= .5),
    (re.compile('低糖|少糖|控糖|糖(?:分)?(?:少|低)'), '糖', r'(?<![\u4e00-\u9fff])(?:含)?糖', lambda grams: grams <= 5),
    (re.compile('低脂|少油|脂肪(?:少|低)'), '脂肪', r'(?<!饱和)脂肪', lambda grams: grams <= 3),
    (re.compile('低钠|低盐|少盐|控盐|控钠|不咸'), '钠', '钠', lambda grams: grams <= .12),
    (re.compile('高蛋白|蛋白(?:质)?高'), '蛋白质', '蛋白质?', lambda grams: grams >= 12),
)
SMALL = re.compile('小包装|独立包装|小袋|独立小包|单独包装|一包一包')
PACKED = re.compile(r'独立(?:小)?(?:包|袋|条)?装|独立(?:小)?(?:包|袋|条)|小袋分装|(?<![\d.])[1-4]?\d(?:\.\d+)?\s*(?:g|克)\s*[×xX*]\s*(?:[2-9]|\d{2,})|每(?:小)?[包袋]\s*\d+(?:\.\d+)?\s*(?:g|克)')
UNSAID = re.compile('(?:未|没有?)(?:注明|标注|写明|公示|提及|说明)')
DULL = re.compile('^按.{0,3}(?:计量|计价|分享)$|^开袋即食$|^开盖即食$|^即食$|^单袋|^现货$')
CLAUSE = re.compile('[，,；;。（）()\n]')


def _amount(value, unit):
    return float(value) / 1000 if unit in ('mg', '毫克') else float(value)


def _nutrient(name, rule, lines):
    for line in lines:
        found = re.search(rule + PER, line)
        if found:
            return found.group(1) + ('mg' if found.group(2) in ('mg', '毫克') else 'g'), _amount(found.group(1), found.group(2))
    return '', None


def check(text, lines, prose=()):
    """text 是用户原话，lines 是这款商品的标签、参数和名称，prose 是成段的说明。包装只认前者，说明里常拿别的款来比。返回（符合的，不符合或没写的），一条一句。"""
    text, lines = str(text or ''), [re.sub(r'\s*\[\d+\]', '', kit.everyday(line)) for line in lines if line]
    prose = [re.sub(r'\s*\[\d+\]', '', kit.everyday(line)) for line in prose if line]
    yes, no, done = [], [], set()
    for asked, name, rule, fine in NUTRIENTS:
        if not asked.search(text) or name in done:
            continue
        done.add(name)
        shown, grams = _nutrient(name, rule, [*lines, *prose])
        want = asked.search(text).group(0)
        if grams is None:
            no.append('未注明%s含量' % name)
        elif fine(grams):
            yes.append('%s %s/100g' % (name, shown))
        else:
            no.append('%s %s/100g，不算%s' % (name, shown, want if want[0] in '低无高' else {'钠': '低钠', '糖': '低糖', '脂肪': '低脂'}.get(name, want)))
    if SMALL.search(text):
        parts = [part for line in lines for part in CLAUSE.split(line) if part.strip()]
        good = [part for part in parts if PACKED.search(part) and not UNSAID.search(part) and not re.search('自行分装|自备|[不非无没]|而是', part)]
        sized = next((re.search(r'\d+(?:\.\d+)?\s*(?:g|克)\s*[×xX*]\s*\d+\s*(?:独立)?(?:小)?(?:袋|包)?', part) for part in good if re.search(r'\d\s*(?:g|克)\s*[×xX*]\s*\d', part)), None)
        if good:
            yes.append('独立小包装' + ('，' + re.sub(r'\s', '', sized.group(0)).replace('独立', '') if sized else ''))
        elif any(re.search('(?:而非|不是|并非|非|没有|无)(?:独立)?(?:小包|小袋|独立包)', line) for line in [*lines, *prose]):
            no.append('不是独立小包装')
        elif not any(PACKED.search(part) for line in prose for part in CLAUSE.split(line) if not re.search('第.款|相比|分装[^，]*自', part) and not UNSAID.search(part)):
            no.append('未注明独立小包装')  # 说明里像是有、标签里没写的，两边都不说
    return yes, no


def honest(tags, lines):
    """标签里的“低糖”“低钠”要参数对得上才留。后台有时把碳水当成糖，或者把几款里相对低的写成低钠。"""
    lines, kept = [kit.everyday(line) for line in lines if line], []
    for tag in tags:
        claims = [(rule, fine, _nutrient(name, rule, lines)[1]) for asked, name, rule, fine in NUTRIENTS if name != '蛋白质' and asked.search(tag)]
        if all(grams is not None and fine(grams) for _, fine, grams in claims):
            kept.append(tag)
    return kept


def told(row):
    """这一条说的是哪一样，用来去掉重复的。"""
    return next((name for name in ('糖', '脂肪', '钠', '蛋白', '小包装') if name in row), row)


def rest(tags, rows):
    """要求之外的短词。没用的、和要求说的是同一样的不留。"""
    seen = {told(row) for row in rows}
    return [text for text in tags if not DULL.search(text) and told(text) not in seen and not ('独立' in text and '小包装' in seen) and not any(text in row for row in rows)]
