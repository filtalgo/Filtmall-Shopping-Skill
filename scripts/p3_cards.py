"""筛电通用 Skill 3.0 卡片渲染注册表与 P3.0 专属展示卡（A0 欢迎卡 + 统一调度）。

所有新老展示卡统一遵守：
    renderer(model, fmt, host_profile=None, budget=None) -> tuple[str, int, str, str]
    返回 (status, count, markdown_text, html_text)
"""
import html
import cards
import commerce_ui

DEFAULT_CATEGORIES = (
    ('休闲肉食与每日零食', '内蒙古原切风干牛肉干、川派冷吃牛肉、原味坚果、高蛋白肉脯'),
    ('功效护肤与日常个护', '药监局备案舒缓修护面膜、含氟/不含氟牙膏、洗发护发'),
    ('通勤电脑包与差旅箱包', '12 / 14 / 16 英寸防泼水通勤斜挎包与大容量双肩包'),
    ('时令年礼与养生茶饮', '草原奶茶牛肉礼盒、药企背景草本茶礼'),
)

DEFAULT_TEMPLATES = (
    '推荐100元以内的补水面膜，只查询',
    '我想买配料干净的原切牛肉干',
    '预算250元买能装14寸电脑且低于800g的通勤包',
    '帮我查一下某款热门护肤品的成分与口碑靠不靠谱',
)


def build_welcome_model():
    """返回标准 A0 欢迎卡数据模型。"""
    return {
        'title': '筛电通用 Skill · 买前核验与源头好价直购',
        'subtitle': '把预算和硬条件告诉 AI：同规格货比三家、查备案成分与售后保障、源头好价直购',
        'capabilities': (
            ('买前省时核验', '多平台同货源同规格比价、查药监备案/品牌资质/售后保障、拆解夸大宣传与口碑总结（未上架商品也能查）'),
            ('源头好价直购', '无竞价广告抽成，按需求客观匹配排序，支持对话内加购与下单'),
        ),
        'categories': list(DEFAULT_CATEGORIES),
        'templates': list(DEFAULT_TEMPLATES),
    }


def render_welcome_markdown(model=None):
    """渲染单列标准 Markdown 欢迎底座。"""
    data = model or build_welcome_model()
    lines = ['**筛电可以帮你做两件事：**']
    for idx, (name, desc) in enumerate(data.get('capabilities') or (), 1):
        lines.append('%d. **%s**：%s' % (idx, name, desc))
    lines.append('')
    lines.append('**当前在售核心品类目录：**')
    for name, desc in data.get('categories') or ():
        lines.append('- **%s**：%s' % (name, desc))
    lines.append('')
    lines.append('**直接复制或发送以下任意一句开始体验（带“只查询”也会正常展示商品卡片）：**')
    for tpl in data.get('templates') or ():
        lines.append('- `%s`' % tpl)
    return '\n'.join(lines) + '\n'


def render_welcome_html(model=None, fmt='html'):
    """渲染零业务 JS 的静态欢迎卡（widget 返回片段，html 返回完整独立页）。"""
    data = model or build_welcome_model()
    css = (
        '<style>'
        + commerce_ui.theme_css('.fm-welcome', 'fm')
        + '.fm-welcome{max-width:680px;margin:0 auto}'
        + commerce_ui.card_rule('.fm-w-card', 'fm')
        + '.fm-w-title{margin:0 0 6px;font-size:16px;font-weight:600;line-height:1.4}'
        + '.fm-w-sub{margin:0 0 12px;font-size:13px;color:var(--fm-muted);line-height:1.5}'
        + '.fm-w-sec{margin:12px 0 6px;font-size:13px;font-weight:600}'
        + '.fm-w-list{margin:0;padding-left:18px;font-size:13px;line-height:1.6}'
        + '.fm-w-chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}'
        + '.fm-w-chip{padding:6px 10px;border-radius:8px;font-size:12px;'
        + 'background:var(--fm-surface2);border:.5px solid var(--fm-line)}'
        + '</style>'
    )
    caps = ''.join(
        '<li><strong>%s</strong>：%s</li>' % (html.escape(n), html.escape(d))
        for n, d in (data.get('capabilities') or ())
    )
    cats = ''.join(
        '<li><strong>%s</strong>：%s</li>' % (html.escape(n), html.escape(d))
        for n, d in (data.get('categories') or ())
    )
    chips = ''.join(
        '<span class="fm-w-chip">%s</span>' % html.escape(t)
        for t in (data.get('templates') or ())
    )
    fragment = (
        '<section class="fm-welcome">'
        + css
        + '<div class="fm-w-card">'
        + '<h2 class="fm-w-title">%s</h2>' % html.escape(data.get('title') or '筛电上手指南')
        + '<p class="fm-w-sub">%s</p>' % html.escape(data.get('subtitle') or '')
        + '<div class="fm-w-sec">核心能力</div><ol class="fm-w-list">%s</ol>' % caps
        + '<div class="fm-w-sec">在售核心品类</div><ul class="fm-w-list">%s</ul>' % cats
        + '<div class="fm-w-sec">试试这样问我</div><div class="fm-w-chips">%s</div>' % chips
        + '</div></section>'
    )
    if fmt == 'html':
        return commerce_ui.html_page(fragment, '筛电通用 Skill · 上手指南')
    return fragment


def render_welcome(model=None, fmt='md', host_profile=None, budget=None):
    data = model or build_welcome_model()
    md = render_welcome_markdown(data)
    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', 1, md, ''
    return 'completed', 1, md, render_welcome_html(data, fmt)


def _render_product(model, fmt='md', host_profile=None, budget=None):
    items = model if isinstance(model, list) else (model.get('items') if isinstance(model, dict) else [])
    meta = (model.get('meta') if isinstance(model, dict) else None) or {'title': '', 'footer': ''}
    omit = bool(model.get('omit_answer_extracts')) if isinstance(model, dict) else False
    if not items:
        return 'completed', 0, '', ''
    use_p3 = any(cards.has_p3_fields(item) for item in items) or (host_profile or {}).get('images') == 'none'
    if use_p3:
        md = cards.render_markdown_p3(items, meta, host_profile=host_profile)
    else:
        md = cards.render_markdown(items, meta, omit_answer_extracts=omit)
    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', len(items), md, ''
    if fmt == 'widget':
        cards.inline_images(items, 5, budget)
    html_out = cards.render_widget(items, {'title': '', 'footer': ''}, 'auto',
                                   images=(host_profile or {}).get('images') != 'none')
    return 'completed', len(items), md, html_out


CARD_RENDERERS = {
    'product': _render_product,
    'welcome': render_welcome,
}


def register(kind, renderer):
    """注册或覆盖一种卡片渲染器。"""
    if not isinstance(kind, str) or not kind.strip():
        raise ValueError('kind must be a non-empty string')
    CARD_RENDERERS[kind] = renderer


def get(kind):
    return CARD_RENDERERS.get(kind)


def render_card(kind, model, fmt='md', host_profile=None, budget=None):
    """按注册表渲染单类卡片，内置异常隔离与 lingguang(cards=none) 禁出 HTML 守卫。

    返回 (status, count, markdown_text, html_text, error_code_or_None)。
    """
    renderer = CARD_RENDERERS.get(kind)
    if renderer is None:
        return 'failed', 0, '', '', 'unknown_card_kind:' + str(kind)
    try:
        status, count, md, html_out = renderer(model, fmt, host_profile=host_profile, budget=budget)
    except Exception:
        return 'failed', 0, '', '', '%s_render_failed' % kind
    if (host_profile or {}).get('cards') == 'none':
        html_out = ''
    return status, count, md or '', html_out or '', None
