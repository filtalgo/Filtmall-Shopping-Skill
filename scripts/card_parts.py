"""商品卡共用的零件：一款商品怎么摆、比价怎么写、店铺和退换怎么写。推荐、详情、分析都用这里的。"""
import re

import card_kit as kit
from card_kit import cite, esc

BACK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 5.5 8 12l6.5 6.5"/></svg>'
RETURNS = {'SUPPORTED': '支持七天无理由退货', 'NOT_APPLICABLE': '不支持七天无理由退货'}
FREIGHT = '由商家承担退货运费；个人原因由买家承担'

# 一款商品。平时是一列（窄的时候是一行），打开后图在左、字在右。{OPEN} 是“打开着的这一款”
PICK_CSS = '''
.fcard-root .pick{position:relative;row-gap:0;column-gap:24px}
.fcard-root .pick>*{grid-row:var(--r)}
.fcard-root .pick .photo{position:relative;transition:scale .25s}
.fcard-root .pick .photo img{transition:scale .5s cubic-bezier(.2,.85,.25,1)}
.fcard-root .no{position:absolute;left:8px;bottom:8px;min-width:24px;height:24px;border-radius:12px;background:rgba(255,255,255,.94);color:#17181b;font-size:12.5px;font-weight:600;line-height:24px;text-align:center}
.fcard-root .no.bare{position:static;justify-self:start;background:var(--lift);color:var(--ink)}
.fcard-root .who{margin-top:10px;font-size:13px;line-height:18px;color:var(--soft)}
.fcard-root .say{margin-top:9px;font-size:16px;font-weight:600;line-height:23px;text-wrap:pretty}
.fcard-root .who+.say{margin-top:2px}
.fcard-root .sub{margin-top:2px;font-size:13.5px;line-height:20px;color:var(--soft)}
.fcard-root .cash{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 8px;margin-top:4px}
.fcard-root .cash .yen{font-size:21px;line-height:30px}
.fcard-root .cash small{font-size:12.5px;line-height:18px;color:var(--soft)}
.fcard-root .cash .gone{color:var(--warn)}
.fcard-root .pick .marks{margin-top:8px;align-content:start}
.fcard-root .pick .marks+.marks{margin-top:4px}
.fcard-root .deep{display:none}
{OPEN}{display:grid;grid-template:repeat(8,auto) 1fr auto/minmax(0,46%) minmax(0,1fr);align-content:start}
{OPEN}>*{grid-column:2}
{OPEN}>.photo{grid-area:1/1/11/2;align-self:start;aspect-ratio:1;border-radius:18px}
{OPEN}>.no.bare{grid-column:1}
{OPEN}>:is(.who,.say){margin-top:4px}
{OPEN}>.say{font-size:20px;line-height:28px}
{OPEN}>.sub{margin-top:4px;font-size:13.5px;line-height:21px}
{OPEN}>.cash{margin-top:8px}
{OPEN}>.cash .yen{font-size:32px;line-height:42px}
{OPEN}>.save{font-size:13.5px}
{OPEN}>.marks{margin-top:12px;font-size:14px;line-height:22px}
{OPEN}>.marks svg{height:22px}
{OPEN}>.buy{align-self:end;justify-self:start;min-width:min(220px,100%);min-height:42px;margin-top:18px;border-radius:21px;background:var(--ink);color:var(--bg);box-shadow:none;font-size:15px;font-weight:500}
{OPEN}>.buy:hover{background:color-mix(in srgb,var(--ink) 86%,var(--bg))}
.fcard-root .buy.duo{display:flex;gap:10px;min-height:0;padding:0!important;border-radius:0;background:none!important;box-shadow:none!important;pointer-events:none}
.fcard-root .duo>*{pointer-events:auto}.fcard-root .duo .minor{color:var(--ink)}
.fcard-root .trio .duo .see{display:none}
{OPEN}>.duo .see{display:inline-flex!important;flex:1 0 auto}
{OPEN}>.duo .minor{min-height:42px;border-radius:21px;font-size:15px}
{OPEN}>.duo .add{flex:2 0 auto;background:var(--ink);color:var(--bg)!important;box-shadow:none;font-weight:500}
{OPEN}>.duo .add:hover{background:color-mix(in srgb,var(--ink) 86%,var(--bg))}
{OPEN}>.deep{display:block;grid-area:11/1/12/-1;margin-top:18px;padding-top:12px;border-top:1px solid var(--line)}
@container(max-width:560px){
{OPEN}{grid-template:none/minmax(0,1fr)}
{OPEN}>*{grid-column:1}
{OPEN}>.photo{grid-area:1/1/2/2;aspect-ratio:4/3;margin-bottom:12px}
{OPEN}>*:not(.photo){grid-row:calc(var(--r) + 1)}
{OPEN}>.deep{grid-area:12/1/13/2}
{OPEN}>.buy{justify-self:stretch}}
'''


def pick_css(opened):
    return PICK_CSS.replace('{OPEN}', opened)


def saving(samples, link=True):
    """别处同规格里最低的一家卖多少，写在价格下面。没核对过规格、没有日期、采价超过 90 天的不拿来比。link 为假时是并排的小卡，不带来源链接。"""
    same = [one for one in samples if one.get('same_spec', True) and one.get('spec_checked', True) and not kit.old(one)]
    if not same:
        return ''
    one = min(same, key=lambda x: float(x['comparison_price']))
    less = '省 ¥' + esc(one['saving_amount']) if one.get('saving_amount') else '省 %s%%' % esc(str(one['saving_rate']).rstrip('%')) if one.get('saving_rate') else ''
    text = '%s<i>%s同款同规格 ¥%s</i>' % ('<b>%s</b>' % less if less else '', esc(one['platform_name']), esc(one['comparison_price']))
    return '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (esc(one['source_url']), text) if link and one.get('source_url') else text


def must(no_return, alerts):
    """不点开也要看到的提醒，一条一行：不能退、过敏原、慎用人群、临期。"""
    return '<br>'.join(esc(text) for text in ([RETURNS['NOT_APPLICABLE']] if no_return is True else [no_return] if no_return else []) + list(alerts))


def know(must, care, no_return):
    """点开后的“买前先看”：能不能退、发货和安全提醒合在一处。care 是店铺和退换那几行。"""
    back = '' if no_return else care.get('退货') or ''
    if back == RETURNS['SUPPORTED'] and '个人原因由买家承担' in (care.get('退货运费') or ''):
        back += '，自己不想要时运费自付'
    rest = ''.join('<b class="inn">%s</b>' % esc(text) for text in (back, care.get('发货')) if text)
    return '<i class="inn">买前先看</i>%s%s' % (must, rest) if must or rest else ''


def two(folded, opened):
    """同一处，并排时和点开后写得不一样。"""
    return folded if folded == opened else ('<span class="out">%s</span>' % folded if folded else '') + ('<span class="inn">%s</span>' % opened if opened else '')


def cash(price, unit='', origin='', stock=''):
    """价格，旁边最多两样：单价或原价，再加库存紧张之类。"""
    if not price:
        return ''
    small = '<small>%s</small>' % esc(unit) if unit else '<small><s>¥%s</s></small>' % esc(origin) if origin else ''
    return kit.yen(price) + small + ('<small class="gone">%s</small>' % esc(stock) if stock else '')


def shot(src, number=0, room=False):
    """照片，左下角是第几款，和聊天里说的“第 2 款”是同一个数。room 为真时，图没下来也留着位置，几款才对得齐。"""
    if room and number and not src:
        return '<div class="photo"><span class="no" aria-label="第 %d 款，图片暂不可用">%d</span></div>' % (number, number)
    mark = '<span class="no%s" aria-label="第 %d 款">%d</span>' % ('' if src else ' bare', number, number) if number else ''
    return ('<div class="photo fcard-detail-hero"><img src="%s" alt="">%s</div>' % (esc(src), mark)) if src else mark


ROWS = ('photo', 'who', 'say', 'sub', 'cash', 'save', 'must', 'good', 'mind', 'buy')


def pick(view, deep='', css='', tag='li', hit='', style=''):
    """view 里是一款商品的各样内容（已经是 HTML）。每样占固定的一行，几款并排时同一行说同一件事。"""
    out = hit
    for at, name in enumerate(ROWS, 1):
        inner = view.get(name)
        if not inner:
            continue
        if name in ('photo', 'good', 'mind', 'buy'):  # 自己带着标签，把第几行写进去
            out += re.sub(r'^<(\w+)', r'<\1 style="--r:%d"' % at, inner)
        else:
            out += '<p class="%s" style="--r:%d">%s</p>' % (name, at, inner)
    return '<%s class="pick%s"%s>%s%s</%s>' % (tag, ' ' + css if css else '', ' style="%s"' % style if style else '', out, '<div class="deep">%s</div>' % deep if deep else '', tag)


def goods_of(url):
    """加购要的两个编号只从商品链接里取。没有规格编号的不能直接加购，得先去商品页选规格。"""
    found = {name: value for name, value in re.findall(r'[?&](goodsId|skuId)=(\d{6,32})(?=&|#|$)', str(url or ''))}
    return found if len(found) == 2 else None


def add(url, title, price, css='minor'):
    ids = goods_of(url) if price else None
    return kit.act('add', '加入购物车', css + ' add', '加入购物车 ' + title, goods=ids['goodsId'], sku=ids['skuId'], title=title, price=price) if ids else ''


def buy(url, about='', price='', title=''):
    """能直接加购时，主按钮是加入购物车，去商城看放在旁边。"""
    main = add(url, title or about, price)
    if main:
        return '<div class="buy duo">%s%s</div>' % (main, kit.go(url, css='minor see', about='查看商品 ' + about if about else ''))
    return kit.go(url, css='minor buy fcard-detail-cta', about='查看商品 ' + about if about else '') or kit.NO_LINK


def few(tags, said, warning, limit=3):
    """最多留几个短词，前面说过的、要留意里又提到的不留。"""
    tags = [text for text in tags if len(text) <= 20 and text not in said and text not in warning]
    return kit.fresh(tags, [said])[:limit]


def shop_rows(rows):
    """平台统一的退货运费说明很长，意思就这一句。"""
    out = []
    for label, value in rows:
        if '由商家承担' in value and '由用户承担' in value:
            causes = [say for word, say in (('质量', '质量问题'), ('错发', '发错'), ('漏发', '漏发')) if word in value] or ['商家的原因']
            value = '、'.join(causes) + FREIGHT + ('；无运费险' if '暂不提供运费险' in value else '')
        out.append((label, value))
    return out


def trust_rows(trust):
    """推荐卡里点开一款时的店铺和退换。平台没给的不写。"""
    care = trust.get('service_guarantees') or {}
    shop = '，'.join(text for text in (trust.get('store_name') or '', '营业执照已核验' if trust.get('license_verified') else '') if text)
    rows = [('店铺', shop), ('退货', RETURNS.get(care.get('return_status'), '')), ('退货运费', care.get('freight_responsibility') or ''), ('发货', care.get('shipping_promise') or '')]
    return [(label, value) for label, value in shop_rows(rows) if value]
