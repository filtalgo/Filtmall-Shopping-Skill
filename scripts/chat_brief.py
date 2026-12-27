"""右边已经打开卡片时，聊天里用的短正文：只说结论，不逐款列名称、价格和链接，那些都在卡片里。"""
import re
from difflib import SequenceMatcher

import card_facts
import card_kit as kit
from card_pitch import headline, numbers, who_for
from citations import REF


STOP = re.compile(r'\s*(?:#+\s|[-*]\s|\d+[.、]\s*|\*\*[^*。！？]{1,30}\*\*[：:]?\s*$|\*\*\s*(?:\d+[.、]|第\s*[1-9一二三四五]\s*款)[^*。！？]{1,80}\*\*[：:]?\s*$|!\[|\||---)')


OURS = re.compile('快照|本次检索|部分候选|分析卡|筛选条件里|本轮|本次候选|核验分析|已核验|按在售商品')  # 说的是我们自己怎么查的，用户不用看


def trim(block):
    """去掉讲查询过程的整句。全是这种话时原样留着，不能什么都不说。"""
    def keep(piece):
        if not OURS.search(piece):
            return piece
        if not re.search('第\\s*[1-9一二两三四五]\\s*款', piece):
            return ''
        piece = re.sub('[（(][^（）()]*[）)]', lambda aside: '' if OURS.search(aside.group()) else aside.group(), piece)  # 同一句里还说了选哪款：只去掉讲过程的半句
        return '，'.join(part for part in piece.split('，') if not OURS.search(part))
    pieces = re.findall('[^。！？\n]+[。！？\n]*(?:\\*\\*)?', block)
    kept = ''.join(map(keep, pieces)).strip()
    return (kept.replace('**', '') if kept.count('**') % 2 else kept) or block


def lead(answer, most=160):
    """回答的开头：只留第一个小标题、清单或表格之前的话；太长时最多两段。"""
    kept = []
    for row in REF.sub('', answer or '').strip().split('\n'):
        if STOP.match(row):
            break
        kept.append(row)
    blocks = [block.strip() for block in re.split(r'\n\s*\n', '\n'.join(kept)) if block.strip()]
    if blocks and len(kept) < len((answer or '').strip().split('\n')):  # 引出清单的那一行，清单没了也去掉
        blocks[-1] = re.sub(r'(?:^|\n)[^\n]*[：:]\**$', '', blocks[-1]).strip()
    out = []
    for block in filter(None, blocks):
        if len(out) == 2 and sum(map(len, out)) + len(block) > most:
            break
        out.append(trim(block))
    return '\n\n'.join(out)


SAID = re.compile(card_facts.BUY.pattern + '|更|最|优先|首选|但|不过|建议|偏[高低大小]')
WANT = re.compile('^(?:如果|若|要是|假如)?你?(?=(?:只|更|最)?(?:想|求|要|看重|在意|预算|追求|需要|适合|喜欢|偏好|怕|注重))')
ADVICE = re.compile(r'\s*(?:[-*•]\s*)?\*\*(?:选购|购买|选择|一句话|最后|总的)?(?:建议|结论|总结|怎么选)(?:[：:]\s*\*\*|\*\*\s*[：:])\s*(.{8,})')
CHOOSE = re.compile('(?:优先|首选|建议|就|直接|再|可以?)(?:选|看|买|考虑)|更适合')
PICK = re.compile(r'\s*(?:[-*•]|\d+[.、])\s*(?:\*\*)?([^*：:→]{2,40}?)(?:[：:→]\s*\*\*|\*\*\s*[：:→]?|[：:→])\s*(.+)')


def judged(text):
    """详情和对比的开头常常只是“详情已发布”，或者报一遍名称和价格，这种不算结论，只留有判断的整句。"""
    pieces = re.findall('[^。！？\n]+[。！？\n]*', re.sub('（[^（）]*(?:¥|￥|元)[^（）]*）', '', text))
    out = ''.join(piece for piece in pieces if SAID.search(piece) and not re.search(r'[：:]\**\s*$|差异|侧重', piece)).strip()
    return out.replace('**', '') if out.count('**') % 2 else out


def advice(answer):
    """写在后面的“**建议**：主要为了补水，优先考虑……”，或者最后一段“优先看甲；想省钱就选乙”，最多取两句。"""
    rows = REF.sub('', answer or '').split('\n')
    told = next((hit.group(1) for hit in map(ADVICE.match, rows) if hit), '') or next(
        (row for row in reversed(rows) if not STOP.match(row) and len(CHOOSE.findall(row)) > 1), '')
    return ''.join(re.findall('[^。！？]+[。！？]*', judged(told))[:2])


def named(said, items):
    """“想省预算：科薇嫚面膜（19.9 元），……”说的是哪一款：只认开头那个名字，对不上或者分不清就不算。"""
    name = re.split('[（(，,；;。：:—]', said.replace('**', ''))[0].strip()
    name = re.sub('^(?:建议|推荐|优先|首选|直接)?[选看买]?', '', name).strip()
    number = re.match(r'第\s*[1-9一二两三四五]\s*款', name)
    if number and number.end() == len(name):
        return name
    name = name[number.end():].strip(' 「」') if number else name
    plain, sizes = re.sub(r'\s', '', name), []
    for item in items:
        title = re.sub(r'\s', '', item.get('title') or '')
        sizes.append(SequenceMatcher(None, plain, title, autojunk=False).find_longest_match(0, len(plain), 0, len(title)).size)
    best = max(sizes, default=0)
    return name if best >= 4 and best * 2 >= len(plain) and sizes.count(best) == 1 else ''


def choices(answer, items, every=False):
    """要什么就选哪款，合成一句。只搬回答里写明的，凑不够两款就不用。every：每一款都要说到。"""
    found = []
    for row in REF.sub('', answer or '').split('\n'):
        hit = PICK.match(row)
        name = named(hit.group(2), items) if hit and WANT.match(hit.group(1)) else ''
        if name:
            found.append('%s，选%s' % (WANT.sub('', hit.group(1)), name))
    if every and len(found) < len(items):
        return ''
    if len(found) < 2:
        found = ['%s，选第 %d 款' % (why, number) for number, why in sorted(who_for(answer).items())]
    return '；'.join(found) + '。' if len(found) > 1 else ''


def points(items, kind=''):
    """回答里没有现成的结论：说每款的特点，不重复卡片里的价格、参数和链接。只有一款时加上要留意的。"""
    says = [headline(item['title'], item.get('reason'), item.get('hit_tags') or ()) for item in items]
    if len(items) == 1:
        care = '；'.join(filter(None, [*(items[0].get('must') or []), kit.short(items[0].get('caveat'))]))
        rows = ['特点：%s。' % says[0] if says[0] != items[0]['title'] else '', '留意：%s。' % care if care else '']
        return REF.sub('', '\n\n'.join(filter(None, rows)))
    names = [kit.short_name(item['title']) for item in items]  # 对比卡上没有写第几款，用名字；名字太长或者一样才用次序
    named_well = kind == 'compare' and max(map(len, names), default=0) <= 16 and len(set(names)) == len(names)
    rows = ['%s：%s' % (names[at] if named_well else '第 %d 款' % number, say)
            for at, (number, item, say) in enumerate(zip(numbers(items), items, says)) if say != item['title']]
    return REF.sub('', '；'.join(rows) + '。') if rows else ''


KIND = re.compile(r'\s*[-*•]\s*\**([^：:*，。、\s]{2,10})\**[：:]')
WORK = re.compile('查|核验|办理|对比|分析|推荐|服务|售后|订单|购物|咨询|下单|事务|物流')


def sorts(answer):
    """回答里逐行列的品类，只取每行开头的大类，合成一句。“能做什么”那几行不是品类，从写着品类的小标题往下取。"""
    rows, best = (answer or '').split('\n'), []
    for at, row in enumerate(rows):
        if KIND.match(row) or not re.search('品类|类目', row):
            continue
        heads = []
        for line in rows[at + 1:]:
            found = KIND.match(line)
            if found:
                heads.append(found.group(1))
            elif line.strip():
                break
        best = heads if len(heads) >= 3 else best
    best = [head for head in best if not WORK.search(head)]
    return '现在有%s等。' % '、'.join(best) if len(best) >= 3 else ''


ABLE = '筛电能帮你挑商品、比价、查成分和口碑，选好了可以直接下单，也能查订单、物流和售后。'
KINDS = '食品、滋补品、个人护理、箱包、宠物食品都有。'


def hello(answer='', ask=''):
    """引导卡已经打开时的短回答：先说能做什么，再说有哪些品类，品类以后台这次列的为准。用户这句问的是别的，留回答的开头。"""
    known, opening = sorts(answer), lead(answer)
    if opening and not known and not re.search('做什么|干嘛|怎么用|使用|功能|指南|品类|类目', ask):
        return opening + '\n\n怎么问可以看打开的卡片。\n'
    return ABLE + '\n\n' + (known or KINDS) + '想买什么，直接说预算和要求，卡片里有几句例子。\n'


def build(answer, items, study=None, kind=''):
    """没有结论也没有商品时返回空，由完整正文承担。kind 是 detail 或 compare 时，开头要真有判断才用。"""
    opening = lead(answer)
    if study is not None:  # 分析：只留第一段。study 是比价依据，没有就不评价贵贱
        blocks = opening.split('\n\n')
        told = next((block for block in blocks if '结论' in block), next((block for block in blocks if card_facts.BUY.search(block)), blocks[0]))
        opening = card_facts.unpriced(re.sub('（[^（）]{16,}）', '', told), study)
    elif kind:
        opening = judged(opening)
    if not opening and not items:
        return ''
    if kind == 'compare':  # 对比先说怎么选，每款都说到的最好
        opening = choices(answer, items, every=True) or advice(answer) or choices(answer, items) or opening
    elif not opening:
        opening = (advice(answer) if kind else '') or (choices(answer, items) if len(items) > 1 else '')
    opening = opening or points(items, kind)
    return '\n\n'.join(part for part in (opening, '图片、参数和依据在打开的卡片里。') if part) + '\n'
