"""推荐、对比、欢迎、登录四张卡的 HTML。详情和分析在 card_study.py，共用的零件在 card_parts.py。

一打开只放做决定要看的：照片、一句话、价格、比别家省多少、几个短词、要留意的一句。其余的点开这一款再看。
"""
import re

import card_alerts
import card_asks
import card_voices
import card_kit as kit
import card_parts as parts
import env_origin
from card_kit import cite, esc
from card_parts import saving
from card_pitch import MONEY, headline, telling
from card_study import analysis, analysis_state, detail, detail_state, figures, verdict

__all__ = [
    'analysis', 'analysis_state', 'compare', 'compare_state', 'detail', 'detail_state',
    'figures', 'login', 'product', 'products', 'recommendations_state', 'saving',
    'verdict', 'welcome', 'welcome_state',
]

OPEN = ':is(.v1:checked~.face .c1,.v2:checked~.face .c2,.v3:checked~.face .c3,.fcard-root .solo)'
SLIM = ':is(.v1:checked~.face .trio>:not(.c1),.v2:checked~.face .trio>:not(.c2),.v3:checked~.face .trio>:not(.c3))'
PRODUCTS_CSS = '''
.fcard-root .trio{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));grid-template-rows:repeat(10,auto);gap:0 16px}
.fcard-root .trio>.pick{display:grid;grid-row:1/-1;grid-template-rows:subgrid;animation:rise .42s cubic-bezier(.2,.85,.25,1) backwards}
.fcard-root .trio>.pick:nth-child(2){animation-delay:.05s}.fcard-root .trio>.pick:nth-child(3){animation-delay:.1s}
@keyframes rise{from{opacity:0;transform:translateY(10px)}}
.fcard-root .trio .photo{height:208px}
.fcard-root .trio .buy{justify-self:start;margin-top:14px}
.fcard-root .trio>.pick>.hit{position:absolute;inset:-6px -8px;grid-area:auto;z-index:1;border-radius:18px;transition:background .16s}
.fcard-root .trio>.pick>.hit:hover{background:color-mix(in srgb,var(--ink) 4%,transparent)}
.fcard-root .buy{position:relative;z-index:2}
.fcard-root .hit:hover~.photo img{scale:1.03}
.fcard-root .hit:active~.photo{scale:.975}
.fcard-root .back{display:none;place-items:center;flex:none;width:36px;height:36px;margin:0 -4px 0 -8px;border-radius:50%}
.fcard-root .back::after{content:"";position:absolute;inset:0 0 auto;height:58px;z-index:2}
.fcard-root input:focus-visible~.face .back{background:color-mix(in srgb,var(--ink) 7%,transparent)}
.fcard-root .back svg{width:22px;transition:translate .2s}.fcard-root .back:hover svg{translate:-3px}
.fcard-root input:not(.v0):checked~.face .back{display:grid}
.fcard-root input:not(.v0):checked~.face .trio{display:flex;align-items:flex-start;gap:8px}
.fcard-root input:not(.v0):checked~.face :is(.about,.fcard-more){display:none}
.fcard-root .fcard-more .trio{margin-top:16px}
{OPEN}.pick{flex:1;isolation:isolate;padding:14px;animation:none}
{OPEN}::before{content:"";grid-area:1/1/11/3;z-index:-1;margin:-14px;border-radius:22px;background:var(--lift);box-shadow:var(--shade)}
{OPEN}>.deep{margin:26px calc(var(--b)*-66px) -14px calc(var(--a)*-66px);padding:0;border:0}
.fcard-root .solo>.deep{margin:20px 0 0!important;padding-top:12px!important;border-top:1px solid var(--line)!important}
.fcard-root .solo{padding:0!important}.fcard-root .solo::before{display:none}
{OPEN}.pick>.hit{display:none}
{SLIM}.pick>.hit{inset:0;border-radius:inherit}
{OPEN}>.photo{height:auto!important}
.fcard-root .pick .inn,.fcard-root .pick .marks .inn,{OPEN} .out,{OPEN}>.sub.sub{display:none}{OPEN}.pick>.marks .inn{display:flex}{OPEN}.pick>:is(.say,.save) .inn{display:inline}
{OPEN}>.must{margin-top:10px;padding:10px 14px;border-radius:14px;background:var(--card);font-size:14px;line-height:22px}
{OPEN}.pick>.must .inn{display:block;font-style:normal;font-weight:400;color:var(--ink)}{OPEN}>.must i.inn{font-size:12.5px;line-height:20px;color:var(--soft)}
.fcard-root .fact{display:inline-block;margin-right:20px}
.fcard-root .deep .from{display:block;font-size:12.5px;line-height:19px;color:var(--soft)}
{SLIM}{flex:none;width:58px;height:320px;border-radius:18px;overflow:hidden;animation:none;background:var(--photo)}
{SLIM}>:not(.photo,.hit,.cash){display:none}
{SLIM}>.photo{position:absolute;inset:0;height:100%!important;border-radius:0}
{SLIM}>.photo::after{content:"";position:absolute;inset:auto 0 0;height:84px;background:linear-gradient(transparent,rgba(12,13,16,.72))}
{SLIM} .no{left:17px;bottom:auto;top:10px}
{SLIM}>.cash{position:absolute;inset:auto 0 12px;justify-content:center;color:#fff}
{SLIM}>.cash .yen{font-size:14px;line-height:20px}{SLIM}>.cash small{display:none}
@container(max-width:560px){
.fcard-root .trio{display:block}
.fcard-root .trio>.pick{grid-template:repeat(9,auto) 1fr/112px minmax(0,1fr);column-gap:14px;padding:12px 0}
.fcard-root .trio>.pick+.pick{border-top:1px solid var(--line)}
.fcard-root .trio>.pick:first-child{padding-top:0}.fcard-root .trio>.pick:last-child{padding-bottom:0}
.fcard-root .trio>.pick>*{grid-column:2}
.fcard-root .trio>.pick>.photo{grid-area:1/1/11/2;align-self:start;height:112px}
.fcard-root .trio>.pick>.no.bare{grid-column:1}
.fcard-root .trio>.pick>:is(.who,.say){margin-top:0}
.fcard-root .trio .say{font-size:15px;line-height:22px}.fcard-root .trio .cash{margin-top:1px}.fcard-root .trio .cash .yen{font-size:19px;line-height:26px}
.fcard-root .trio>.pick>.cash{max-width:calc(100% - 112px)}.fcard-root .trio .cash small{flex-basis:100%}.fcard-root .trio .marks{margin-top:4px;font-size:13px}.fcard-root .trio .yes:nth-child(3){display:none}.fcard-root .trio .marks+.marks{margin-top:2px}.fcard-root .trio>.pick>.buy{grid-row:5;justify-self:end;align-self:center;min-height:32px;margin-top:0;padding:0 14px;font-size:13.5px}
.fcard-root input:not(.v0):checked~.face .trio{flex-wrap:wrap}
{SLIM}.pick.pick{order:-1;width:56px;height:56px;padding:0;border:0;border-radius:15px}
{SLIM}.pick>.photo{height:100%!important}{SLIM}>.cash{display:none}{SLIM}>.photo::after{display:none}{SLIM} .no{left:5px;bottom:auto;top:5px;min-width:20px;height:20px;line-height:20px;font-size:11.5px}
{OPEN}.pick.pick{flex:1 1 100%;grid-template:none/minmax(0,1fr);padding:12px 12px 14px;border:0}
{OPEN}::before{grid-area:1/1/13/2!important;margin:-12px -12px -14px}{OPEN}>.deep{margin:16px 0 0;padding-top:12px;border-top:1px solid var(--line)}
{OPEN}.pick>*{grid-column:1}{OPEN}.pick>.photo{grid-area:1/1/2/2}
{OPEN}.pick>.say{font-size:18px;line-height:26px}{OPEN}.pick.pick>.cash{max-width:none}{OPEN}.pick>.cash .yen{font-size:28px;line-height:36px}{OPEN}.pick>.buy{grid-row:11;justify-self:stretch;min-height:42px;margin-top:16px;font-size:15px}{OPEN} .yes:nth-child(3){display:flex!important}}
'''


def _css(text):
    return parts.pick_css(OPEN) + MORE_CSS + text.replace('{OPEN}', OPEN).replace('{SLIM}', SLIM)


def product(card, samples, trust, availability, images, number=0, shared=(), asked=''):
    """整理一款要写的内容。返回 dict，摆法在 products 里。asked 是用户这次的原话，提到的要求先对。"""
    name = card['title']
    if card.get('spec') and card['spec'] != '默认' and card['spec'] not in name:
        name += ' ' + card['spec']
    sheet = [*(card.get('dimensions') or []), card.get('reason') or '', card.get('caveat') or '']
    every = [text for text in card_asks.honest(card.get('hit_tags') or [], sheet) if not card_alerts.warns(text)]
    tags = [text for text in telling(every) if text not in shared]
    say = headline(name, card.get('reason') or card.get('analysis') or card.get('overview'), tags)
    if say != name and not card_asks.honest([say], sheet):
        say = headline(name, '', tags)
    no_return = (trust.get('service_guarantees') or {}).get('return_status') == 'NOT_APPLICABLE'
    caveat = card_alerts.left(card.get('caveat'), no_return)  # 单独提醒过的，留意里不再说
    warning = kit.short(caveat)
    must = parts.must(no_return, card_alerts.of(card))
    sizes = [text for text in card.get('dimensions') or [] if not MONEY.search(text) and not card_alerts.warns(text)]
    yes, off = card_asks.check(asked, [*every, *(card.get('dimensions') or []), card['title'], card.get('spec') or ''], [card.get('reason') or '', card.get('analysis') or '', card.get('caveat') or ''])
    if any(card_asks.told(row) in warning for row in off):  # 留意里已经说了的不说两遍
        off = [row for row in off if card_asks.told(row) not in warning]
    pool = card_asks.rest(tags if len(every) > 1 else tags + sizes, yes + off)
    good = (yes + parts.few(pool, say, warning))[:max(len(yes), 3 - len(off))]
    offers = kit.offers(samples)
    certificate = (card.get('certificate') or {}).get('number')
    # 和 MCP、DSH 的详情同一套：不写推荐理由和适合谁（聊天里说过），上面说过的下面不再说
    care = dict(parts.trust_rows(trust))
    facts = [text for text in card.get('dimensions') or [] if not re.match('(价格|售价|参考价)[ ：:]', text) and not (certificate and certificate in text)]
    told = saving(samples, link=False)
    deep = kit.pairs([
        ('参数', ''.join('<span class="fact">%s</span>' % esc(text) for text in kit.fresh(facts, good))),
        ('比价', '' if told and len(samples) == 1 else offers or '暂无同款同规格的比价数据'),
        ('备案' if (card.get('certificate') or {}).get('type') == 'REGISTRATION' else '许可证', esc(certificate or '')),
        ('评价', card_voices.html(card.get('voices'))),
        ('店铺', esc(care.get('店铺') or '')),
    ])
    mind = [text for text in dict.fromkeys(kit.short(part) for part in kit.sentences(caveat)) if text][:3]
    mind = [('', warning)] * bool(warning) + [('inn', text) for text in mind if text != warning]  # 并排时一条，点开后写全
    return {
        'title': name, 'name': name, 'deep': deep,
        'photo': parts.shot(card.get('thumbnail') if images else '', number, room=images),
        'say': esc(name), 'sub': cite(say) if say != name else '',
        'cash': parts.cash(card.get('price'), card.get('unit_price'), card.get('origin_price'), availability),
        'save': parts.two(told, saving(samples)),
        'must': parts.know(must, care, no_return),
        'good': kit.marks(good, off=off), 'mind': kit.minds(mind),
        'buy': parts.buy(card.get('url') or '', name, card.get('price'), card['title']),
    }


def products(views, summary, theme='auto', footer='', shared=()):
    """三款并排，点一款在原处打开，左上角退回来。第四款起收在最下面。每款都有的特点在最上面说一次。"""
    if len(views) > 1:
        for view, brief in zip(views, kit.names([view['name'] for view in views])):
            view['say'] = parts.two(esc(brief), esc(view['name']))
    style, title = kit.style('.fcard-root', _css(PRODUCTS_CSS), theme), '<h2 class="hide">%s</h2>' % esc(summary)
    foot = '<p class="quiet">%s</p>' % esc(footer) if footer else ''
    if len(views) == 1:
        return '%s<div class="fcard-root">%s<section class="face one">%s%s</section>%s</div>' % (style, title, kit.top('推荐', own=True), parts.pick(views[0], views[0]['deep'], 'solo', 'div'), foot)
    name, first = kit.key(''.join(view['title'] for view in views)), views[:3]
    turns = '<input type="radio" name="%s" id="%s-0" class="v0" checked aria-label="全部推荐">' % (name, name)
    turns += ''.join('<input type="radio" name="%s" id="%s-%d" class="v%d" aria-label="%s">' % (name, name, at, at, esc(view['title'])) for at, view in enumerate(first, 1))
    rows = ''.join(parts.pick(view, view['deep'], 'c%d' % at, hit='<label class="hit" for="%s-%d"></label>' % (name, at), style='--a:%d;--b:%d' % (at - 1, len(first) - at)) for at, view in enumerate(first, 1))
    more = '<details class="fcard-more"><summary>再看 %d 款</summary><ul class="trio" style="--n:3">%s</ul></details>' % (len(views) - 3, ''.join(parts.pick(view) for view in views[3:])) if len(views) > 3 else ''
    top = kit.top('推荐', about=['%d 款均符合' % len(views), *shared] if shared else (), own=True).replace('<h2>', '<label class="back" for="%s-0" aria-label="返回全部推荐">%s</label><h2>' % (name, parts.BACK), 1)
    return '%s<div class="fcard-root">%s%s<section class="face">%s<ul class="trio" style="--n:%d">%s</ul>%s</section>%s</div>' % (style, title, turns, top, len(first), rows, more, foot)


MORE_CSS = '''
.fcard-root .fcard-more{margin-top:16px}
.fcard-root .fcard-more>summary{padding:8px 16px;border-radius:18px;background:color-mix(in srgb,var(--ink) 6%,transparent);font-size:14px}
.fcard-root .fcard-more>summary:hover{background:color-mix(in srgb,var(--ink) 11%,transparent)}
'''
COMPARE_CSS = '''
.fcard-root .row{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:0 16px}
.fcard-root .heads .photo{height:208px}
.fcard-root .names{margin-top:10px;font-size:16px;font-weight:600;line-height:23px}
.fcard-root .names small{display:block;font-size:12.5px;font-weight:400;line-height:19px;color:var(--soft)}
.fcard-root .prices{margin-top:4px}.fcard-root .prices .yen{font-size:21px;line-height:30px}
.fcard-root .facts{margin-top:14px}
.fcard-root .fact{padding:9px 0 10px;border-top:1px solid var(--line)}
.fcard-root .fact>span{font-size:12.5px;line-height:18px;color:var(--soft)}
.fcard-root .fact .row{font-size:14.5px;line-height:21px}
.fcard-root .buts{padding-top:10px;border-top:1px solid var(--line)}
.fcard-root .buys{margin-top:14px}.fcard-root .buys .minor{padding:0 16px}
.fcard-root .fcard-more .row b{font-size:16px}.fcard-root .fcard-more>.row{padding:14px 0 6px}
.fcard-root .fcard-more .marks{gap:6px}
.fcard-root .cmp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
.fcard-root .cmp-img{flex:none;width:64px;height:64px;border-radius:10px;object-fit:cover}
.fcard-root .cmp-dims>div{display:grid;grid-template-columns:5.4em minmax(0,1fr);gap:8px}
.fcard-root .cmp-dims dt{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fcard-root .cmp-dims dd{text-align:left;overflow-wrap:anywhere}
@container(max-width:560px){.fcard-root .row{gap:0 10px}.fcard-root .heads .photo{height:auto;aspect-ratio:1}.fcard-root .names{font-size:14px;line-height:19px}.fcard-root .fact .row{font-size:13px;line-height:18px}
.fcard-root .row .marks{font-size:12.5px;line-height:18px}.fcard-root .row .marks svg{display:none}.fcard-root .prices .yen{font-size:17px}.fcard-root .buys .minor{width:100%;padding:0 6px;font-size:13px}}
@container(max-width:520px){.fcard-root .cmp-grid{grid-template-columns:1fr}.fcard-root .row{gap:0 8px}.fcard-root .row>div{min-width:0;overflow-wrap:anywhere}.fcard-root .prices .yen{font-size:16px}}
'''


def _cell(value):
    """一格里只放头一项。“8GB+256GB”这种是一个整体，不拆。"""
    return re.split(r'[，；]|\+(?=[\u4e00-\u9fff])', kit.plain(value))[0].strip()


def _label(label, values):
    """“保质期/备案”只放得下前一项时，名字也只写前一项。"""
    return label.split('/')[0] if '/' in label and any('，' in value for value in values) else label


def compare(items):
    """照片、一句话、价格，再加差得最明白的三项。完整的参数和要留意的地方在下面两页。"""
    labels = []
    for item in items:
        labels += [label for label, _ in item['facts'] if label and label not in labels]
    values = {label: [dict(item['facts']).get(label) or '' for item in items] for label in labels}
    brief = {label: [_cell(value) for value in values[label]] for label in labels}
    plain = [label for label in labels if not re.search('价格|[手售]价|^单?价$', label) and '库存' not in label and all(brief[label]) and len(set(brief[label])) > 1]
    front = [label for label in plain if label in sorted(plain, key=lambda name: max(map(len, brief[name])))[:3]] or [label for label in labels if len(set(values[label])) > 1][:3]

    def row(cells, css=''):
        return '<div class="row%s">%s</div>' % (' ' + css if css else '', ''.join('<div>%s</div>' % text for text in cells))

    def fact(label, source):
        name = _label(label, values.get(label, ())) if source is brief else label
        return '<div class="fact"><span>%s</span>%s</div>' % (esc(name), row([cite(value) or '—' for value in source[label]]))

    says, briefs = [headline(item['title'], item['reason'], item['good']) for item in items], kit.names([item['title'] for item in items])
    heads = row([kit.photo(item['image'], item['url'], 'photo fcard-cmp-col-img') or '<div class="photo fcard-cmp-col-img"></div>' for item in items], 'heads') if any(item['image'] for item in items) else ''
    names = row(['%s%s' % (esc(brief), '<small>%s</small>' % cite(say) if say != item['title'] else '') for brief, say, item in zip(briefs, says, items)], 'names')
    prices = row(['<p class="cash">%s</p>%s' % (parts.cash(item['price'], item['unit_price']) or '<span class="quiet">价格未提供</span>', '<p class="save">%s</p>' % saving(item['samples']) if saving(item['samples']) else '') for item in items], 'prices')
    buts = row([kit.marks((), [kit.short(item['caveat'])]) if item['caveat'] else '' for item in items], 'buts') if any(item['caveat'] for item in items) else ''
    buys = row([parts.add(item['url'], item['title'], item['price']) or kit.go(item['url'], css='minor', about='查看商品 ' + item['title']) or kit.NO_LINK for item in items], 'buys') if any(item['url'] for item in items) else ''
    heading = row(['<b>%s</b>' % kit.yen(item['price']) if item['price'] else esc(item['title']) for item in items])
    line = lambda name, cells: '<div class="fact"><span>%s</span>%s</div>' % (name, row([cite(text) or '—' for text in cells])) if any(cells) else ''
    whole = line('推荐理由', [item['reason'] for item in items]) + line('符合的条件', ['、'.join(item['good']) for item in items]) + ''.join(fact(label, values) for label in labels)
    warn = row([kit.marks((), kit.sentences(item['caveat'])) or '—' for item in items]) if any(len(kit.sentences(item['caveat'])) > 1 for item in items) else ''
    more = heading + whole + ('<div class="fact"><span>购买前留意</span>%s</div>' % warn if warn else '')
    pages = '<details class="fcard-more"><summary>全部参数</summary>%s</details>' % more if whole or warn else ''
    facts = ''.join(fact(label, brief) for label in front)
    return '%s<div class="fcard-root"><section class="face" style="--n:%d">%s%s%s%s%s%s%s%s</section></div>' % (
        kit.style('.fcard-root', parts.pick_css('.fcard-root .solo') + MORE_CSS + COMPARE_CSS), len(items), kit.top('对比', '%d 款' % len(items), own=True), heads, names, prices,
        '<div class="facts">%s</div>' % facts if facts else '', buts, buys, pages)


HELLO_CSS = '''
.fcard-root .hello{padding:36px 32px 32px}
.fcard-root .sieve{width:44px;height:44px;margin-bottom:20px;fill:var(--hot);stroke:none}
.fcard-root .hello h2{font-size:26px;line-height:36px;font-weight:600;letter-spacing:-.02em;word-break:keep-all}
.fcard-root .hello h2+p{margin-top:8px;color:var(--soft);max-width:36em}
.fcard-root .tries{margin-top:24px}
.fcard-root .tries li{padding:13px 0;border-top:1px solid var(--line)}
.fcard-root .tries b{display:block;font-size:16px;font-weight:500;line-height:24px}
.fcard-root .login{display:grid;justify-items:center;padding:52px 28px 44px;text-align:center}
.fcard-root .login .sieve{margin-bottom:18px}
.fcard-root .login .off{min-height:36px;margin-top:6px;padding:0 14px;border-radius:18px;font-size:14px;color:var(--soft)}.fcard-root .login .off:hover{background:color-mix(in srgb,var(--ink) 6%,transparent)}
.fcard-root .login .go{min-width:min(260px,100%);margin:26px 0 14px}
@container(max-width:560px){.fcard-root .hello{padding:26px 20px 18px}.fcard-root .hello h2{font-size:22px;line-height:31px}.fcard-root .login{padding:40px 20px 34px}}
'''


def welcome(title, intro, tries):
    rows = ''.join('<li><b>%s</b><span class="quiet">%s</span></li>' % (esc(line), esc(note)) for line, note in tries)
    return '%s<article class="fcard-root"><div class="face hello">%s<h2>%s</h2><p>%s</p><ul class="tries">%s</ul></div></article>' % (
        kit.style('.fcard-root', HELLO_CSS), kit.SIEVE, esc(title), esc(intro), rows)


def login(url):
    """需要登录时的一张。链接只来自服务返回，这里不改写。"""
    if not re.match(r'https://[^\s<>"\x00-\x1f]+$', str(url or '')):
        return ''
    live = kit.LIVE.get() is not None
    return '%s<article class="fcard-root"><div class="face hello login"%s>%s<h2>登录筛电</h2><p>购物车、订单、收货地址和下单需要登录后使用</p>%s%s%s</div></article>' % (
        kit.style('.fcard-root', HELLO_CSS), ' data-login' if live else '', kit.SIEVE, kit.go(url, '前往登录'),
        '' if live else '<p class="hint">登录完成后，在对话中回复“已登录”，将继续刚才的操作</p>', kit.act('cancel', '取消登录', 'off'))


def welcome_state(title, intro, tries):
    """Structured state payload for WorkBuddy single-card welcome view."""
    return {
        'title': str(title or '筛电购物'),
        'intro': str(intro or ''),
        'tries': [[str(line), str(note)] for line, note in (tries or ())],
    }


def _availability_label(card):
    """Normalize availability: never emit raw English `in_stock` / `有货`; return (label, sold)."""
    raw = str(card.get('availability') or '').strip()
    code = str(card.get('availability_code') or raw).strip().lower()
    if code in ('', 'in_stock', 'available', '有货', '现货', '有库存'):
        return '', False
    if code in ('low_stock', 'limited', 'scarce'):
        return '库存紧张', False
    if code in ('out_of_stock', 'sold_out', 'unavailable', '暂时无货', '无货', '缺货'):
        return '暂时无货', True
    if code in ('off_shelf', '已下架'):
        return '已下架', True
    if raw.lower() in ('in_stock', 'available', '有货', '现货', '有库存'):
        return '', False
    return raw, False


def _short_peeking_tag(card, good):
    """Pick a concise <=8 char tag for Deck peeking strips so it never crowds the price."""
    for cand in (card.get('tag'), card.get('who'), *(good or ())):
        text = str(cand or '').strip()
        if text and len(text) <= 8:
            return text
    for cand in (*(good or ()), card.get('who')):
        raw = str(cand or '').strip()
        if not raw:
            continue
        segs = [s.strip() for s in re.split(r'[、，,；;·\s]+', raw) if s.strip()]
        for seg in segs:
            if 1 < len(seg) <= 8:
                return seg
        return raw[:6]
    return ''


def recommendations_state(cards_list, summary='', shared=(), asked='', images=True):
    """Structured state payload for WorkBuddy single-card Deck recommendations view."""
    briefs = kit.names([str(c.get('title') or '') for c in (cards_list or ())]) if len(cards_list or ()) > 1 else [str(c.get('title') or '') for c in (cards_list or ())]
    items = []
    for idx, (card, brief) in enumerate(zip(cards_list or (), briefs), 1):
        ids = parts.goods_of(card.get('url') or '') or {}
        goods_id = str(card.get('goods_id') or ids.get('goodsId') or '')
        sku_id = str(card.get('sku_id') or ids.get('skuId') or '')
        trust = card.get('trust') if isinstance(card.get('trust'), dict) else {}
        no_return = (trust.get('service_guarantees') or {}).get('return_status') == 'NOT_APPLICABLE'
        sheet = [*(card.get('dimensions') or []), card.get('reason') or '', card.get('caveat') or '']
        every = [t for t in card_asks.honest(card.get('hit_tags') or [], sheet) if not card_alerts.warns(t)]
        tags = [t for t in telling(every) if t not in shared]
        yes, off = card_asks.check(asked, [*every, *(card.get('dimensions') or []), card.get('title') or '', card.get('spec') or ''], [card.get('reason') or '', card.get('analysis') or '', card.get('caveat') or ''])
        caveat = card_alerts.left(card.get('caveat'), no_return)
        warning = kit.short(caveat)
        good = (yes + parts.few(card_asks.rest(tags, yes + off), card.get('title') or '', warning))[:max(len(yes), 3 - len(off))]
        full_name = str(card.get('title') or '')
        if card.get('spec') and card['spec'] != '默认' and card['spec'] not in full_name:
            full_name += ' ' + str(card['spec'])
        say = headline(full_name, card.get('reason') or card.get('analysis') or card.get('overview'), tags)
        if say != full_name and not card_asks.honest([say], sheet):
            say = headline(full_name, '', tags)
        raw_img = card.get('thumbnail') if images else ''
        avail_text, is_sold = _availability_label(card)
        items.append({
            'rank': card.get('rank') or idx,
            'goods_id': goods_id,
            'sku_id': sku_id,
            'title': str(card.get('title') or ''),
            'short_name': brief,
            'sub': str(say) if say and say != full_name and say != str(card.get('title') or '') else '',
            'spec': str(card.get('spec') or ''),
            'price': str(card.get('price') or ''),
            'unit_price': str(card.get('unit_price') or ''),
            'origin_price': str(card.get('origin_price') or ''),
            'availability': avail_text,
            'sold': is_sold,
            'image': env_origin.normalize_alicdn_image(raw_img) if raw_img else '',
            'url': str(card.get('url') or ''),
            'who': str(card.get('who') or ''),
            'tag': _short_peeking_tag(card, good),
            'good': good,
            'off': off,
            'but': [warning] if warning else [],
            'caveat': str(caveat or ''),
            'alerts': card_alerts.of(card),
            'samples': list(card.get('price_samples') or ()),
            'dimensions': list(card.get('dimensions') or ()),
            'trust': trust,
            'return_status': (trust.get('service_guarantees') or {}).get('return_status') or '',
            'shipping_scope': str(card.get('shipping_scope') or ''),
            'free_shipping': card.get('free_shipping'),
            'voices': card.get('voices'),
            'certificate': card.get('certificate'),
            'kinds': int(card.get('kinds') or len(card.get('specs') or ()) or 1),
            'specs': list(card.get('specs') or ()),
        })
    return {
        'summary': str(summary or ''),
        'shared': list(shared or ()),
        'items': items,
    }


def compare_state(items):
    """Structured state payload for WorkBuddy single-card Compare view."""
    labels = []
    for item in items or ():
        for label, _ in item.get('facts') or ():
            if label and label not in labels:
                labels.append(label)
    values = {label: [dict(item.get('facts') or ()).get(label) or '' for item in items or ()] for label in labels}
    brief = {label: [_cell(v) for v in values[label]] for label in labels}
    plain_labels = [l for l in labels if not re.search('价格|[手售]价|^单?价$', l) and '库存' not in l and all(brief[l]) and len(set(brief[l])) > 1]
    front = [l for l in plain_labels if l in sorted(plain_labels, key=lambda n: max(map(len, brief[n])))[:3]] or [l for l in labels if len(set(values[l])) > 1][:3]

    out = []
    for item in items or ():
        ids = parts.goods_of(item.get('url') or '') or {}
        fact_map = dict(item.get('facts') or ())
        out.append({
            'goods_id': str(item.get('goods_id') or ids.get('goodsId') or ''),
            'sku_id': str(item.get('sku_id') or ids.get('skuId') or ''),
            'title': str(item.get('title') or ''),
            'image': env_origin.normalize_alicdn_image(item.get('image') or '') if item.get('image') else '',
            'price': str(item.get('price') or ''),
            'unit_price': str(item.get('unit_price') or ''),
            'url': str(item.get('url') or ''),
            'reason': str(item.get('reason') or ''),
            'caveat': str(item.get('caveat') or ''),
            'good': list(item.get('good') or ()),
            'samples': list(item.get('samples') or ()),
            'front_facts': [[_label(l, values.get(l, ())), _cell(fact_map.get(l) or '')] for l in front if fact_map.get(l)],
            'facts': [[str(k), str(v)] for k, v in (item.get('facts') or ()) if k and v],
        })
    return {'items': out}
