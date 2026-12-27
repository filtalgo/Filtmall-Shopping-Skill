"""买之前必须先知道的几件事：过敏原、慎用人群、临期。只照商品资料写了的说，资料没写就不提，也不说“不含”。"""
import re

ALLERGEN = '大豆|黄豆|豆类|花生|坚果|核桃|杏仁|腰果|榛子|芝麻|小麦|含?麸质的?谷物|麸质|谷物|牛奶|乳制品|乳|奶|鸡蛋|蛋类|蛋|鱼类|鱼|虾|蟹|甲壳(?:纲|类)(?:动物|水产)?|贝类|芒果|亚硫酸盐'
ONE = r'(?:%s)(?:及其?(?:制品|产品)|类?制品)?' % ALLERGEN
LIST = r'%s(?:(?:、|，|,|/|和|及|与|或)\s*%s)*' % (ONE, ONE)
NONE = re.compile('^(?:无|没有|暂无|不适用|见|详见|请|以|[-—/]|$)')
LABEL = re.compile(r'(?:过敏原|致敏原|致敏物质?|过敏物质?|(?:致敏|过敏)(?=信息|提示|说明|声明))(?:信息|提示|说明|声明)?\s*(?:[:：]|为|是|有)?\s*(.*)$')
PLAIN = re.compile(r'^(?:注意|提示|温馨提示)?[:：]?(?:本品|本产品|产品|商品|配料|配料表|可能)?中?(?:可能)?(?:含有?|包含)(%s)(?:等)?(?:成分|配料|(?:过敏|致敏)(?:原|物质?|提示|信息)*)?$' % LIST)
WHO = ('孕妇|孕期|孕产妇|备孕|哺乳期?|经期|婴幼?儿|幼儿|儿童|小孩|孩子|青少年|未成年人|老年?人|过敏体质|过敏者|敏感肌|敏感皮肤|破损皮肤|'
       '糖尿病|高血压|高血脂|痛风|肾病|肝病|心脏病|胃病|吞咽|咀嚼|人群|患者')
CARE = '慎用|慎食|慎服|慎买|慎选|禁用|禁食|禁止|不宜|不适宜|不适合|不建议|不推荐|(?:不能|不可|不要|避免)(?:过量|大量|长期|直接|单独|多|经常)?(?:摄入|食用|使用|服用|饮用|接触|吃|喝|用)|请勿|切勿|少吃|少食|少喝|谨慎|需在成人|须在成人|先咨询|咨询医生|遵医嘱'
STRONG = '慎用|慎食|禁用|禁食|禁止|不宜|不适宜|不适合|不建议|不推荐|请勿|切勿'
CAREFUL = re.compile('(?:%s).*(?:%s)|(?:%s).*(?:%s)' % (WHO, CARE, STRONG, WHO))
NOT_CARE = re.compile('错过|挑食|盐油糖|(?:不含|不添加|未添加|无添加|没有添加|零添加|0添加)[^，。；]*(?:禁用|慎用)')
MARKED = re.compile('(?:包装|标签|页面|商家|说明书|商品页)[^，。；]{0,4}(?:提示|标注|注明|写明|标明|标有)')
GUESS = re.compile('(?<!不)建议|咨询|确认|核对|介意|判断|推测')
UNSAID = re.compile('(?:未见|暂无|缺少|未提供)|(?:未|没有?|无)(?:逐项|单独|明确|专门|特别)?(?:说明|标注|注明|标明|写明|写|单列|提到|提及|公示|给出|标|需|须)|无需|不必|不用担心|是否|能否')
NEAR = re.compile('临期|临近(?:保质期|效期|到期)|近效期|即将(?:到期|过期)')
FRESH = re.compile('(?:非|不是|不属于|无|没有|绝无|不发|不卖|拒绝|杜绝|并非|避免)[^，。；]{0,4}(?:临期|近效期)|(?:临期|近效期)[^，。；]{0,4}(?:包退|包赔|必赔|可退)')
PARTS = re.compile(r'[；;。！!\n]+')


def _rows(card, names, lists=()):
    out = [card.get(key) for key in names]
    for name in lists:
        for row in card.get(name) if isinstance(card.get(name), list) else []:
            if isinstance(row, dict):
                for one in row.get('items') if isinstance(row.get('items'), list) else [row]:
                    if isinstance(one, dict):
                        out.append('%s：%s' % (one.get('label') or one.get('name') or one.get('key') or '', one.get('value') or one.get('text') or ''))
            else:
                out.append(row)
    return [re.sub(r'\s*\[\d+\]|\*+|^✓\s*', '', str(text)).strip() for text in out if isinstance(text, str) and text.strip()]


def _filed(card):
    """商家登记的：标题、规格和参数，写了什么就算什么。"""
    return _rows(card, ('title', 'subtitle', 'spec', 'spec_summary'), ('dimensions', 'full_params', 'param_groups', 'key_params_3'))


def _noted(card):
    """后台写的标签和留意，会跟着用户的问法变。转述包装或明说慎用的才算，给建议的不算。推荐理由完全不看。"""
    return _rows(card, ('caveat', 'overview'), ('hit_tags', 'tags'))


def _names(text):
    """“含麸质谷物制品及大豆制品”拆成一样一样的，只留认得出的。"""
    names = []
    for name in re.findall(ONE, text):
        if not any(name in had for had in names):
            names = [had for had in names if had not in name] + [name]
    return names


def _written(clause, noted):
    """“过敏原：”后面的一小句。商家登记的照原文列，不认识的也不能漏；从“不含”“未见”起往后都不要。"""
    clause = re.split('不含|不添加|未|无|没有|非', re.sub('及其?(?=制品|产品)', '', clause))[0]
    out = []
    for piece in re.split('[、/和与]|及(?!其)', clause):
        piece = re.sub('^(?:可能)?(?:含有?|包含)|(?:等|等成分|成分)$', '', piece.strip(' 。.：:'))
        out += [piece] if 0 < len(piece) <= 8 and not noted and not re.search('[先请勿需如试应可见按查]|注意|敏感|配料', piece) else _names(piece)
    return out


def _add(kept, names):
    for name in names:
        if not any(name in had for had in kept):
            kept[:] = [had for had in kept if had not in name] + [name]


def allergens(rows, noted=False):
    """返回（写明含的，写明可能含的）。noted 是后台写的留意：没见到标注、自己推测的不算。"""
    sure, maybe = [], []
    for row in rows:
        for piece in PARTS.split(row):
            if noted and (UNSAID.search(piece) or GUESS.search(piece)):
                continue
            piece = re.sub(r'（[^（）]*）|\([^()]*\)', '', piece)
            told, before = LABEL.search(piece), ''
            if told:
                before = piece[:told.start()]
            named = told and not NONE.match(told.group(1).strip()) and not UNSAID.search(before[-6:]) and not re.search('(?:无|不含|没有|零|0)(?:任何|常见|已知)?$', before)
            for part in re.split('[，,]', piece):
                plain = PLAIN.match(re.sub('^[^：:]{0,8}[：:]', '', part.strip()))
                if plain:
                    _add(maybe if '可能' in part else sure, _names(re.sub('及其?(?=制品|产品)', '', plain.group(1))))
            for clause in re.split('[，,]', told.group(1)) if named else []:
                _add(maybe if re.search('可能|生产线|同线|共线|共用', clause) else sure, _written(clause, noted))
    return sure, [name for name in maybe if not any(name in had or had in name for had in sure)]


def _clause(row, rule):
    """整句里只取说这件事的那一小句，太长的到第一个能断开的地方为止。"""
    for piece in PARTS.split(row):
        if not rule.search(piece):
            continue
        for part in re.split('[，,]', piece):
            if rule.search(part):
                return part.strip()
        two = re.split('[，,]', piece)
        if len(two) == 2 and not re.search('适合|适用|可用|专用|都能', two[0]) and re.match('(?:请|应)?(?:%s)' % CARE, two[1].strip()):  # “孕妇及哺乳期妇女，请先咨询医生”
            return piece.strip()
    return ''


def careful(rows, noted=False):
    out = []
    for row in rows:
        for piece in PARTS.split(row):
            text = _clause(piece, CAREFUL)
            if not text or UNSAID.search(text) or NOT_CARE.search(text) or len(text) > 40:
                continue
            if noted and (GUESS.search(piece) or not MARKED.search(piece) and not re.search(STRONG, text)):
                continue
            text = re.sub('^(?:(?:适用|不适用|慎用|禁忌|特殊)?人群|注意事项|温馨提示|注意|提示|标签|包装提示|包装标注|页面提示|商家提示)\\s*[：: ]?\\s*(?=.{4})', '', text)
            if not any(text in had or had in text for had in out):
                out.append(text)
    return out[:2]


def near_expiry(rows):
    return any(NEAR.search(piece) and not FRESH.search(piece) and not UNSAID.search(piece) for row in rows for piece in re.split('[，,；;。\n]', row))


def of(card):
    """返回几句可以直接显示的提醒。已经算好存着的直接用。"""
    filed, noted = _filed(card), _noted(card)
    out = [text for text in card.get('alerts') or [] if isinstance(text, str)]
    found = allergens(filed)
    for lead, names in zip(('含过敏原：', '可能含过敏原：'), found if any(found) else allergens(noted, True)):
        if names and not any(text.startswith(lead) for text in out):
            out.append(lead + '、'.join(names))
    for text in careful(filed) + careful(noted, True):
        if not any(text in had or had in text for had in out):
            out.append(text)
    if near_expiry(filed + noted) and '临期商品' not in out:
        out.append('临期商品')
    return out


def warns(text):
    """这一条参数或标签本身就是提醒，不能当成优点打勾。"""
    return bool(of({'dimensions': [text]}))


def left(caveat, no_return=False):
    """留意里去掉已经单独提醒过的那几句，同一件事不说两遍。"""
    pieces = [piece.strip() for piece in PARTS.split(str(caveat or '')) if piece.strip()]
    kept = [piece for piece in pieces if not _told(piece) and not (no_return and _returns(piece))]
    return str(caveat or '') if len(kept) == len(pieces) else '；'.join(kept)


def _returns(piece):
    """整小句都在说不能退和运费，上面已经提醒了，运费在店铺与售后里。"""
    return '无理由' in piece and '不支持' in piece and all(re.search('无理由|退货|退换|运费', part) for part in re.split('[，,]', piece) if part.strip())


def _told(piece):
    """这一小句除了提醒的事，没有说别的。"""
    parts = [part for part in re.split('[，,]', piece) if part.strip()]
    return bool(parts) and all(any(allergens([part], True)) or careful([part], True) or near_expiry([part]) for part in parts)
