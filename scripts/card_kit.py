"""所有静态卡片共用的一套样子：颜色、字号、照片、六边形标记、比价行、按钮。

只拼 HTML，不取数、不联网、不输出脚本。换颜色或字号只改这个文件。
"""
import hashlib
import html
import json
from pathlib import Path
import re
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

# 右侧能不能直接操作。能的时候是 {'signed': 是否登录过}，这时才画加购、改数量这些按钮；平时是 None，卡片照旧是静态的
LIVE = ContextVar('live', default=None)

FONT = 'var(--font-sans,-apple-system,"PingFang SC","HarmonyOS Sans SC","Microsoft YaHei",system-ui,sans-serif)'

# 和 WorkBuddy 连接器、DSH 插件同一套颜色。前两列是浅色、深色，第三列是宿主自己的颜色变量（有就跟着宿主走）
COLORS = {
    'bg': ('#ffffff', '#141414', 'color-background-primary'),
    'card': ('#f4f5f6', '#202022', ''),
    'lift': ('#ffffff', '#2b2b2e', ''),    # 灰底上面垫高的一块：地址、次要按钮、展开的那一款
    'photo': ('#e9ebee', '#2b2b2e', ''),
    'ink': ('#15171b', '#f1f2f4', 'color-text-primary'),
    'soft': ('#5c626c', '#a0a5af', 'color-text-secondary'),
    'line': ('rgba(20,24,32,.10)', 'rgba(255,255,255,.11)', ''),
    'edge': ('rgba(20,24,32,.20)', 'rgba(255,255,255,.22)', ''),
    'hot': ('#ee6a2c', '#ff7f42', ''),
    'hot-ink': ('#b84610', '#ff9460', ''),
    'warn': ('#975014', '#ffc58e', ''),
    'shade': ('0 1px 2px rgba(18,22,30,.05),0 12px 32px -12px rgba(18,22,30,.17)', '0 1px 2px rgba(0,0,0,.3),0 18px 44px -12px rgba(0,0,0,.7)', ''),
}


def tokens(selector, theme='auto'):
    """给 selector 定义颜色变量。theme 为 light / dark 时固定一种，auto 时跟随系统。"""
    column = 1 if theme == 'dark' else 0
    rows = []
    for name, value in COLORS.items():
        fallback = 'var(--sd-%s,%s)' % (name, value[0]) if theme == 'auto' else value[column]
        rows.append('--%s:%s' % (name, 'var(--%s,%s)' % (value[2], fallback) if value[2] else fallback))
    css = '%s{%s;--commerce-card-radius:24px}' % (selector, ';'.join(rows))
    if theme == 'auto':
        dark = ';'.join('--sd-%s:%s' % (name, value[1]) for name, value in COLORS.items())
        css += '@media(prefers-color-scheme:dark){%s{%s}}' % (selector, dark)
    return css


BASE = '''
.sd{font-family:%s;font-size:14.5px;line-height:1.6;color:var(--ink);-webkit-font-smoothing:antialiased;container-type:inline-size;max-width:100%%;min-width:0;overflow-wrap:anywhere;text-align:left}
.sd *{box-sizing:border-box;min-width:0}
.sd :where(p,h1,h2,h3,h4,ul,ol,dl,dd,figure,blockquote){margin:0;padding:0}
.sd :where(ul,ol){list-style:none}
.sd a{color:inherit;text-decoration:none}
.sd svg{display:block;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.sd :where(button){margin:0;padding:0;border:0;background:none;color:inherit;font:inherit;letter-spacing:inherit}
.sd :is(a,button,summary,label){cursor:pointer;-webkit-tap-highlight-color:transparent}
.sd button:disabled{cursor:default;opacity:.55}
.sd :is(a,button,summary,label):focus-visible{outline:2px solid var(--hot);outline-offset:3px}
.sd .hide,.sd input{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%%);white-space:nowrap;opacity:0;pointer-events:none}
.sd .face{position:relative;padding:0 20px 20px;border-radius:var(--commerce-card-radius);background:var(--card);overflow:hidden}
.sd+.sd,.sd .face+.face{margin-top:12px}
.sd .top{display:flex;align-items:center;gap:12px;min-height:58px}
.sd .top h2{flex:none;max-width:100%%;font-size:18.5px;font-weight:600;line-height:26px;letter-spacing:-.01em}
.sd .top .aside{margin-left:auto;font-size:14px;color:var(--soft);text-align:right}
.sd .mine{display:flex;flex:none;gap:6px;margin:0 0 0 auto}
.sd .aside+.mine{margin-left:4px}
.sd .mine button{position:relative;z-index:3;display:inline-flex;align-items:center;gap:6px;min-height:34px;padding:0 13px;border-radius:17px;background:color-mix(in srgb,var(--ink) 5%%,transparent);font-size:14px;font-weight:500;white-space:nowrap;transition:background .16s,scale .2s}
.sd .mine button:hover{background:color-mix(in srgb,var(--ink) 10%%,transparent)}.sd .mine button:active{scale:.96}
.sd .mine svg{width:18px;height:18px}
.sd .mine i{margin-right:-4px;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:var(--hot);color:#fff;font-style:normal;font-size:11.5px;font-weight:600;line-height:18px;text-align:center}.sd .mine i:empty{display:none}
.sd .home{position:relative;z-index:3;display:grid;place-items:center;flex:none;width:38px;height:38px;margin:0 -8px 0 -9px;border-radius:50%%;transition:background .16s}.sd .home:hover{background:color-mix(in srgb,var(--ink) 7%%,transparent)}.sd .home svg{width:22px}
.sd .about{display:flex;overflow:hidden;font-size:14px;color:var(--soft)}
.sd .about span{white-space:nowrap}
.sd .about span+span{margin-left:10px;padding-left:10px;box-shadow:inset 1px 0 var(--edge)}
.sd .photo{display:block;border-radius:16px;background:var(--photo);overflow:hidden}
.sd .photo img{display:block;width:100%%;height:100%%;object-fit:cover}
.sd .yen{font-weight:600;letter-spacing:-.02em;font-variant-numeric:tabular-nums;white-space:nowrap}
.sd .yen u{margin-right:1px;font-size:.84em;text-decoration:none}
.sd .save{font-size:12.5px;line-height:19px;color:var(--soft)}
.sd .save b{margin-right:6px;font-weight:600;color:var(--hot-ink)}
.sd .save i{font-style:normal}
.sd .save a:hover i{text-decoration:underline;text-underline-offset:3px}
.sd .marks{display:grid;gap:4px;font-size:13.5px;line-height:20px}
.sd .marks li{display:flex;gap:8px}
.sd .marks svg{flex:none;width:13px;height:20px;stroke-width:2;overflow:visible}
.sd .marks .yes svg{fill:var(--hot);stroke:var(--hot)}
.sd .marks .but{color:var(--soft)}
.sd .marks .but i{margin-right:5px;font-style:normal;font-weight:600;color:var(--ink)}
.sd .must{font-size:12.5px;font-weight:500;line-height:19px;color:var(--hot-ink)}
.sd :is(.go,.minor){display:inline-flex;align-items:center;justify-content:center;gap:8px;white-space:nowrap;transition:background .16s,box-shadow .16s,scale .2s}
.sd :is(.go,.minor):active{scale:.97}
.sd .go{min-height:42px;padding:0 26px;border-radius:21px;background:var(--ink);color:var(--bg);font-size:15px;font-weight:500}
.sd .go:hover{background:color-mix(in srgb,var(--ink) 86%%,var(--bg))}
.sd .minor{min-height:36px;padding:0 16px;border-radius:18px;background:var(--lift);box-shadow:inset 0 0 0 1px var(--edge);font-size:14px}
.sd .minor:hover{box-shadow:inset 0 0 0 1.5px var(--ink)}
.sd .acts{display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:10px;margin-top:18px}
.sd .acts .hint{flex:1 1 200px}
.sd :is(.quiet,.hint){font-size:13px;line-height:20px;color:var(--soft)}
.sd .tile{padding:14px 16px;border-radius:16px;background:var(--lift)}
.sd .table>div{display:grid;grid-template-columns:76px minmax(0,1fr);gap:16px;padding:5px 0;font-size:14px;line-height:22px}
.sd .table dt{color:var(--soft)}
.sd .bill>div{display:flex;align-items:baseline;justify-content:space-between;gap:16px;padding:3px 0;font-size:14px;font-variant-numeric:tabular-nums}
.sd .bill dt{flex:none;color:var(--soft)}
.sd .bill dd{text-align:right}
.sd .bill .sum{margin-top:6px;padding-top:9px;border-top:1px solid var(--line)}
.sd .bill .sum dd{font-size:26px;line-height:34px}
.sd .goods li{display:grid;grid-template-columns:60px minmax(0,1fr) auto;gap:14px;align-items:center;padding:7px 0}
.sd .goods .thumb{display:grid;place-items:center;width:60px;height:60px;border-radius:14px;background:var(--lift);overflow:hidden;font-size:12px;color:var(--soft)}
.sd .goods .thumb img{display:block;width:100%%;height:100%%;object-fit:cover}
.sd .goods b{display:block;font-size:14.5px;font-weight:500;line-height:21px}
.sd .goods small{display:block;font-size:13px;line-height:20px;color:var(--soft)}
.sd .goods .yen{font-size:16px}
.sd .trail li{position:relative;padding:0 0 16px 24px;font-size:14px;line-height:22px;color:var(--soft)}
.sd .trail li::after{content:"";position:absolute;left:6px;top:24px;bottom:-1px;border-left:1px solid var(--edge)}
.sd .trail li:last-child{padding-bottom:0}.sd .trail li:last-child::after{display:none}
.sd .trail svg{position:absolute;left:0;top:3px;width:13px;height:15px;stroke:var(--soft);stroke-width:2;overflow:visible}
.sd .trail li:first-child{color:var(--ink)}
.sd .trail li:first-child svg{fill:var(--hot);stroke:var(--hot)}
.sd .two{display:grid;gap:16px 32px}
.sd .fcard-cite-sup{margin-left:1px;font-size:.72em;line-height:0;color:var(--soft);vertical-align:.4em}
.sd .fcard-cite-sup .out{color:var(--hot-ink)}.sd .cite{cursor:pointer}
.sd summary{width:max-content;cursor:pointer;list-style:none;-webkit-tap-highlight-color:transparent}
.sd summary::-webkit-details-marker{display:none}
.sd .tabs{margin-top:18px;padding-top:6px;border-top:1px solid var(--line)}
.sd .tabs>nav{display:flex;gap:4px;margin:0 -12px 6px;overflow:auto hidden;scrollbar-width:none}
.sd .tabs>nav label{flex:none;position:relative;padding:8px 12px 10px;border-radius:10px;font-size:15px;line-height:22px;color:var(--soft);cursor:pointer;-webkit-tap-highlight-color:transparent}
.sd .tabs>nav label:hover{color:var(--ink)}
.sd .tabs>nav label i{margin-left:5px;font-style:normal;font-size:12.5px;font-variant-numeric:tabular-nums}
.sd .tabs>section{display:none;padding-top:6px}
@container(min-width:561px){.sd .two{grid-template-columns:1.15fr 1fr}.sd .acts .go{min-width:200px}}
@container(max-width:560px){.sd .face{padding:0 16px 16px}.sd .top{min-height:52px}.sd .acts .go{flex:1 1 100%%}.sd .acts .hint{flex-basis:100%%}.sd .table>div{grid-template-columns:66px minmax(0,1fr);gap:12px}}
@media(prefers-reduced-motion:reduce){.sd *{animation:none!important;transition:none!important}}
''' % FONT


def style(selector, extra='', theme='auto'):
    return '<style>%s%s%s</style>' % (tokens(selector, theme), BASE.replace('.sd', selector), extra)


def esc(value):
    return html.escape(str(value or ''), quote=True)


JARGON = ((re.compile(r'(?<![A-Za-z])SPU(?:整体|级)?(?![A-Za-z])', re.I), '整个型号'), (re.compile(r'(?<![A-Za-z])SKU(?![A-Za-z])', re.I), '规格'),
          (re.compile('该确切单品|该(?:商品|产品|单品|款)'), '这款'), (re.compile(r'站内在售\s*'), '筛电在卖，'), (re.compile(r'（(?:\d+%\s*NRV|NRV\s*\d+%)）'), ''), (re.compile(r'(?<![≥≤\d])(\d+)%\s*NRV'), r'占一天所需的 \1%'),
          (re.compile('站内(?=评价|反馈|目前)'), '筛电上的'), (re.compile('为?APPROVED(?:状态)?'), '已通过'), (re.compile('站内(?=价格|比价|无)'), '筛电'),
          (re.compile('没查到|未检索到|没有核验到'), '未查到'), (re.compile('不宜'), '不适合'), (re.compile('口碑样本'), '评价'))


def everyday(text):
    """后端文字里的内部词换成人话。"""
    text = str(text or '')
    for rule, word in JARGON:
        text = rule.sub(word, text)
    return re.sub(r'[，、](?=\s*[）)。；，、]|\s*$)', '', re.sub(r'(?<=[\u4e00-\u9fff]) +(?=规格|整个型号|这款)|(?<=规格|这款) +(?=[\u4e00-\u9fff])', '', text))  # 换词以后多出来的标点和空格


def cite(value):
    """转义正文，并把 [1] 换成角标。"""
    return re.sub(r'\s*\[(\d{1,2})\]', r'<sup class="fcard-cite-sup">[\1]</sup>', html.escape(everyday(value)))


HEX = '<svg viewBox="0 0 14 16" aria-hidden="true"><path d="M7 1.2 12.9 4.6v6.8L7 14.8 1.1 11.4V4.6z"/></svg>'


def marks(good=(), but=(), off=()):
    """实心六边形是符合的地方，空心的是要留意的，第一条写明“留意”。off 是用户提了、但不符合或没写的，也用空心。"""
    rows = ['<li class="yes fcard-hit">%s<span>%s</span></li>' % (HEX, cite(re.sub(r'^✓\s*', '', text))) for text in good]
    rows += ['<li class="but">%s<span>%s</span></li>' % (HEX, cite(text)) for text in off]
    rows += ['<li class="but">%s<span>%s%s</span></li>' % (HEX, '' if at else '<i>留意</i>', cite(text)) for at, text in enumerate(but)]
    return '<ul class="marks">%s</ul>' % ''.join(rows) if rows else ''


def minds(rows):
    """要留意的。rows 是（类名，内容）：inn 只在点开后出现，空的一直在。"""
    out = ''.join('<li class="but%s">%s<span>%s%s</span></li>' % (' ' + css if css else '', HEX, '' if at else '<i>留意</i>', cite(text)) for at, (css, text) in enumerate(rows))
    return '<ul class="marks">%s</ul>' % out if out else ''


def sentences(text):
    """把一长句“注意”按分号和句号拆开，一条一行。"""
    return [part.strip() for part in re.split(r'[；;。]\s*', str(text or '')) if part.strip()]


def _figures(text):
    return set(re.findall(r'(?:[长宽高厚深]\s*)?\d+(?:\.\d+)?\s*[A-Za-z%\u4e00-\u9fff]', str(text).lower().replace('英寸', '寸').replace('/100g', '').replace('/100ml', '')))


def fresh(candidates, said):
    """去掉已经说过的参数：里面的数字和单位都在前面出现过，就不再重复。"""
    told = set().union(*(_figures(text) for text in said)) if said else set()
    return [text for text in candidates if not _figures(text) or not _figures(text) <= told]


def first_words(text, least=4):
    """一段话的头一句，当作没点开时的答案。"""
    out = ''
    for piece in re.findall(r'[^，；;。]+[，；;。]?', re.sub(r'\s*\[\d+\]', '', str(text or ''))):
        out += piece
        if len(out.strip('，；;。 ')) >= least:
            break
    return out.strip('，；;。 ')


def key(seed):
    """同一页里可能有几组单选按钮，名字不能撞。"""
    return 'p' + hashlib.md5(seed.encode()).hexdigest()[:7]


def tabs(seed, pages):
    """标签页：pages 是 [(名字, 内容, 数量)]，没有内容的不出现。只用单选按钮和 CSS，没有脚本。返回（HTML，{名字: 编号}）。"""
    pages = [page for page in pages if page and page[1]]
    if not pages:
        return '', {}
    name = key(seed)
    ids = ['%s-%d' % (name, at) for at in range(len(pages))]
    css = ''.join('#%s:checked~section.%s{display:block}#%s:checked~nav [for=%s]{color:var(--ink);font-weight:600;box-shadow:none}'
                  '#%s:checked~nav [for=%s]::after{content:"";position:absolute;left:12px;right:12px;bottom:3px;height:2.5px;border-radius:2px;background:var(--hot)}'
                  '#%s:focus-visible~nav [for=%s]{background:color-mix(in srgb,var(--ink) 6%%,transparent)}' % ((one,) * 8) for one in ids)
    picks = ''.join('<input type="radio" name="%s" id="%s"%s aria-label="%s">' % (name, one, '' if at else ' checked', esc(page[0])) for at, (one, page) in enumerate(zip(ids, pages)))
    names = ''.join('<label for="%s">%s%s</label>' % (one, esc(page[0]), '<i>%s</i>' % page[2] if len(page) > 2 and page[2] else '') for one, page in zip(ids, pages))
    body = ''.join('<section class="%s"><h2 class="hide">%s</h2>%s</section>' % (one, esc(page[0]), page[1]) for one, page in zip(ids, pages))
    return '<style>%s</style><div class="tabs">%s<nav>%s</nav>%s</div>' % (css, picks, names, body), dict(zip([page[0] for page in pages], ids))


BAG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5.2 8.5h13.6l1 11.2H4.2zM8.6 11V7.4a3.4 3.4 0 0 1 6.8 0V11"/></svg>'


def act(kind, label, css='go', about='', **data):
    """在卡片里直接办的事。右侧没有接上本机服务时不画，免得放一个点了没反应的按钮。label 已经是 HTML。"""
    if LIVE.get() is None:
        return ''
    more = ''.join(' data-%s="%s"' % (name, esc(value)) for name, value in data.items())
    return '<button type="button" class="%s" data-act="%s"%s%s>%s</button>' % (css, kind, more, ' aria-label="%s"' % esc(about) if about else '', label)


def mine():
    """右上角的登录和购物车。登录过就只剩购物车。"""
    if LIVE.get() is None:
        return ''
    return '<nav class="mine" aria-label="我的">%s%s</nav>' % ('' if LIVE.get().get('signed') else act('login', '登录', ''), act('cart', BAG + '购物车<i></i>', ''))


def top(title, aside='', about=(), own=False):
    """卡片最上面一行：标题，跟着几个条件，右边一句说明。"""
    terms = '<p class="about">%s</p>' % ''.join('<span>%s</span>' % esc(text) for text in about) if about else ''
    return '<header class="top"><h2>%s</h2>%s%s%s</header>' % (esc(title), terms, '<span class="aside">%s</span>' % esc(aside) if aside else '', mine() if own else '')


def tidy(value):
    """¥344.00 写成 ¥344，有零头的照写。"""
    return re.sub(r'(\d)\.00(?!\d)', r'\1', str(value or ''))


def yen(value):
    """价格。钱的符号小一点。"""
    text = tidy(value)
    return '<span class="yen">%s</span>' % (re.sub(r'^([¥$€£])', r'<u>\1</u>', esc(text)) if text[:1] in '¥$€£' else '<u>¥</u>' + esc(text)) if text else ''


def pairs(rows, css='table', group=''):
    """名称和内容一行一对。rows 的内容已经是 HTML。"""
    out = ''.join('<div><dt>%s</dt><dd>%s</dd></div>' % (esc(label), value) for label, value in rows if value)
    return '<dl class="%s%s">%s</dl>' % (css, ' ' + group if group else '', out) if out else ''


SIEVE = '<svg class="sieve" viewBox="0 0 24 24" aria-hidden="true"><path d="%s"/></svg>' % ''.join(
    'M' + ' '.join('%.1f %.1f' % (12 + x + a, 12 + y + b) for a, b in ((0, -3.9), (3.4, -1.95), (3.4, 1.95), (0, 3.9), (-3.4, 1.95), (-3.4, -1.95))) + 'z'
    for x, y in ((0, 0), (0, -8.2), (7.1, -4.1), (7.1, 4.1), (0, 8.2), (-7.1, 4.1), (-7.1, -4.1)))


# 带这些字的半句是条件或限制，删了意思就变了
LIMITS = re.compile(r'^(?:且|但|不过|否则|除非|除了|仅|只|如果|若|不)|不能|不可|不支持|不适合|不建议|不含|未|没')


def plain(text):
    """去掉角标和补充说明的括号。括号里是条件的留着，比如“（拆封后不支持）”。"""
    text = re.sub(r'\s*\[\d+\]', '', everyday(text))
    return re.sub(r'（([^（）]*)）|\(([^()]*)\)', lambda found: found.group(0) if re.search('[不非未没仅只除需]|以[上下内外]', found.group(1) or found.group(2) or '') else '', text)


def short(text, least=6, whole=28, most=34):
    """一条长说明只留头一句。整句不长就留整句，后半句是条件的也留着。"""
    sentence = re.split(r'[；;。]', plain(text).strip('；;。 '))[0].strip()
    if len(sentence) > whole:
        out = first_words(sentence, least)
        for piece in re.split('，', sentence[len(out):].lstrip('，')):
            if not LIMITS.search(piece.strip()) or len(out) + len(piece) > most:
                break
            out += '，' + piece.strip()
        sentence = out
    return re.sub(r'^(?:参数标注的|规格类型(?=标注)|标注为(?!“))', '', sentence)


def names(titles):
    """几款并排时的标题：都用短名；短名撞了就都用全名，不然分不清哪款是哪款。"""
    brief = [short_name(title) for title in titles]
    return brief if len(set(brief)) == len(brief) else list(titles)


def short_name(title):
    """长标题只取前面几个词，够认出是哪款就行。"""
    out = ''
    for word in str(title or '').split():
        out = (out + ' ' + word).strip()
        if len(out) >= 6:
            break
    return out


def photo(src, url='', css='photo'):
    if not src:
        return ''
    image = '<img src="%s" alt="" referrerpolicy="no-referrer">' % esc(src)
    if url:
        return '<a class="%s" href="%s" target="_blank" rel="noopener noreferrer" tabindex="-1" aria-hidden="true">%s</a>' % (css, esc(url), image)
    return '<div class="%s">%s</div>' % (css, image)


def go(url, label='查看商品', css='go', about=''):
    """about 是读屏时念的完整说法，几个按钮字一样时用来分清是哪一款。"""
    return '<a class="%s" href="%s" target="_blank" rel="noopener noreferrer"%s>%s</a>' % (css, esc(url), ' aria-label="%s"' % esc(about) if about else '', esc(label)) if url else ''


NO_LINK = '<p class="quiet">暂无商品链接</p>'


BEIJING = timezone(timedelta(hours=8))


def age(value):
    """采价到今天过了几天，按北京时间算。没有日期、日期读不懂或在以后，返回 None。"""
    text = re.sub(r'(\.\d+)?(Z)?$', lambda found: '+00:00' if found.group(2) else '', str(value or '').strip())
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        found = re.match(r'\d{4}-\d\d-\d\d', text)
        try:
            when = datetime.fromisoformat(found.group()) if found else None
        except ValueError:
            when = None
    if when is None:
        return None
    days = (datetime.now(BEIJING).date() - (when.astimezone(BEIJING) if when.tzinfo else when).date()).days
    return days if days >= 0 else None


def old(sample):
    """新旧只看采价日期：超过 90 天，或者没有日期，只能当历史参考。后台另设的有效期不看。日期只用来判断，不显示。"""
    days = age(sample.get('compared_at'))
    return days is None or days > 90


def offers(samples, limit=4):
    """别处卖多少。同规格才写省多少；规格不同只写折算后的单价，不写省。旧价写“历史参考”，也不写省。"""
    rows = []
    for sample in samples[:limit]:
        same = sample.get('same_spec', True)
        checked = sample.get('spec_checked', True)
        what = ('同款同规格' if checked else '') if same else ' ' + (sample.get('ext_spec_text') or '其他规格')
        text = '%s%s ¥%s' % (esc(sample['platform_name']), esc(what), esc(sample['comparison_price']))
        if sample.get('source_url'):
            text = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (esc(sample['source_url']), text)
        if not checked:
            text += '（未核对是否同规格）'
        elif old(sample):
            text += ' ' + esc(sample['unit_price']) if not same and sample.get('unit_price') else ''
        elif same and sample.get('saving_amount'):
            text += '，筛电<b>省 ¥%s</b>' % esc(sample['saving_amount'])
        elif same and sample.get('saving_rate'):
            text += '，筛电<b>省 %s%%</b>' % esc(str(sample['saving_rate']).rstrip('%'))
        elif not same and sample.get('unit_price'):
            text += '，%s' % esc(sample['unit_price'])
        if not same:
            text += '（规格不同，仅供参考）'
        rows.append('<div>%s%s</div>' % (text, '，历史参考' if old(sample) else ''))
    return '<div class="offers fcard-cmp-box">%s</div>' % ''.join(rows) if rows else ''


_SCRIPTS_DIR = Path(__file__).resolve().parent
_FORBIDDEN_STATE_KEYS = frozenset({
    'access_token', 'refresh_token', 'device_code', 'delegation_id',
    'guest_token', 'authorization', 'authorization_binding', 'cookie',
    'secret', 'client_secret', 'password', 'bearer', 'token',
})


def sanitize_state_value(value):
    """Recursively strip any secret/token keys before serializing state to HTML/JSON."""
    if isinstance(value, dict):
        return {
            str(k): sanitize_state_value(v)
            for k, v in value.items()
            if str(k).lower() not in _FORBIDDEN_STATE_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_state_value(item) for item in value]
    return value


def safe_json_for_script(value):
    """Serialize JSON safely for inline <script type="application/json"> (prevents </script> breakout)."""
    raw = json.dumps(sanitize_state_value(value), ensure_ascii=False, separators=(',', ':'))
    return (
        raw.replace('&', '\\u0026')
        .replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('\u2028', '\\u2028')
        .replace('\u2029', '\\u2029')
    )


def build_single_card_state(
    view,
    payload,
    *,
    rev=1,
    turn_id='',
    live_base='',
    environment='prod',
    mcp_signed=False,
    a2a_signed=False,
    a2a_auth_url='',
    chat_summary='',
    history_title='',
    member_tail='',
    card_mode='multi',
):
    """Build canonical sanitized state envelope consumed by scripts/card_app.txt."""
    return sanitize_state_value({
        'rev': int(rev or 1),
        'turn_id': str(turn_id or ''),
        'view': str(view or 'welcome'),
        'payload': payload if isinstance(payload, dict) else {},
        'liveBase': str(live_base or ''),
        'environment': str(environment or 'prod'),
        'mcpSigned': bool(mcp_signed),
        'a2aSigned': bool(a2a_signed),
        'a2aAuthUrl': str(a2a_auth_url or ''),
        'chatSummary': str(chat_summary or ''),
        'historyTitle': str(history_title or ''),
        'memberTail': str(member_tail or ''),
        'cardMode': str(card_mode or 'multi'),
    })


def standalone_commerce_state(kind, title='', summary='', items=(), url='', raw_data=None):
    """Structured state payload for standalone commerce snapshots (view='standalone_commerce')."""
    out = {
        'kind': str(kind or 'commerce'),
        'title': str(title or '购物服务'),
        'summary': str(summary or ''),
        'items': list(items or ()),
        'url': str(url or ''),
    }
    if isinstance(raw_data, dict) and raw_data:
        out['raw_data'] = sanitize_state_value(raw_data)
    return out


def build_single_card_shell(initial_state, title='筛电购物'):
    """Build self-contained WorkBuddy SPA HTML loading card_style.txt + card_app.txt."""
    style_text = (_SCRIPTS_DIR / 'card_style.txt').read_text(encoding='utf-8')
    app_text = (_SCRIPTS_DIR / 'card_app.txt').read_text(encoding='utf-8')
    state_obj = initial_state if isinstance(initial_state, dict) else {}
    state_json = safe_json_for_script(state_obj)
    mode_cls = 'sd-multi-card' if state_obj.get('cardMode') == 'multi' else 'sd-single-card'
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>%s</title><style>%s</style></head>'
        '<body><div id="sd-root" class="sd %s"></div>'
        '<script id="sd-initial-state" type="application/json">%s</script>'
        '<script>%s</script></body></html>'
    ) % (esc(title or '筛电购物'), style_text, mode_cls, state_json, app_text)
