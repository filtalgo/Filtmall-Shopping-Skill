"""筛电通用 Skill 3.0 卡片渲染注册表与 P3.0 专属展示卡。

收口承载：
- 统一卡片注册表与异常隔离调度（CARD_RENDERERS / render_card）
- A0 开箱欢迎卡（welcome）
- A2 并排对比卡（compare -> products-compare.html）
- A3 五分区单品详情卡（detail -> product-detail.html）
- A4/A5 在售与站外去水分分析 / 口碑调研卡（analysis -> product-analysis.html）
- [1][2] 引用资料与核验出处盒（render_citations_md / render_citations_html）

所有展示卡统一遵守：
    renderer(model, fmt, host_profile=None, budget=None) -> tuple[str, int, str, str]
    返回 (status, count, markdown_text, html_text)
零外部依赖、零业务 JS、零 -webkit-line-clamp、375px 单列无横滚。
"""
import html
import cards
import commerce_ui

CITE_KIND_LABELS = {
    'REGULATORY': '监管公示',
    'PLATFORM_INTERNAL': '平台核验',
    'PUBLIC_WEB': '公开资料',
    'PUBLIC_REVIEW': '公开口碑',
}

DETAIL_SCHEMAS = ('filtmall.product-detail/v1',)
COMPARE_SCHEMAS = ('filtmall.product-compare/v1',)
ANALYSIS_SCHEMAS = ('filtmall.product-analysis/v1',)
RESEARCH_SCHEMAS = ('filtmall.product-research/v1',)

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


def _safe_https(url):
    return cards.comparison_source(url or '')


def _base_css(root_cls):
    return (
        '<style>'
        + commerce_ui.theme_css('.' + root_cls, 'fm')
        + '.%s{max-width:720px;margin:0 auto;box-sizing:border-box}' % root_cls
        + '.%s *{box-sizing:border-box}' % root_cls
        + commerce_ui.card_rule('.%s .fm-card' % root_cls, 'fm')
        + '.%s .fm-h2{margin:0 0 6px;font-size:16px;font-weight:600;line-height:1.4;word-break:break-word}' % root_cls
        + '.%s .fm-sub{margin:0 0 10px;font-size:13px;color:var(--fm-muted);line-height:1.5}' % root_cls
        + '.%s .fm-sec{margin:12px 0 6px;font-size:13px;font-weight:600}' % root_cls
        + '.%s .fm-list{margin:0;padding-left:18px;font-size:13px;line-height:1.6}' % root_cls
        + '.%s .fm-box{margin-top:8px;padding:8px 10px;border-radius:8px;background:var(--fm-surface2);font-size:12px;line-height:1.55}' % root_cls
        + '.%s .fm-badge{display:inline-block;font-size:11px;padding:2px 7px;border-radius:4px;background:var(--fm-surface2);color:var(--fm-muted);margin-right:6px}' % root_cls
        + '.%s .fm-warn{display:inline-block;font-size:11px;padding:2px 7px;border-radius:4px;background:var(--fm-accent-bg);color:var(--fm-accent);font-weight:600}' % root_cls
        + '.%s .fm-chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}' % root_cls
        + '.%s .fm-chip{padding:6px 10px;border-radius:8px;font-size:12px;background:var(--fm-surface2);border:.5px solid var(--fm-line)}' % root_cls
        + '.%s details{margin-top:8px;font-size:12px;line-height:1.55}' % root_cls
        + '.%s details summary{cursor:pointer;font-weight:600;color:var(--fm-fg)}' % root_cls
        + '.%s .fm-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}' % root_cls
        + '.%s a{color:var(--fm-accent);text-decoration:none}' % root_cls
        + '@media(max-width:400px){.%s .fm-grid{grid-template-columns:1fr}}' % root_cls
        + '</style>'
    )


# ==================== 引用资料与核验出处盒 ====================

def render_citations_md(citations):
    """渲染 [1][2] 引用资料与核验出处 Markdown 块。"""
    normalized = cards._normalize_citations(citations)
    if not normalized:
        return ''
    normalized.sort(key=lambda c: c['index'])
    lines = ['---', '**引用资料与核验出处（按 [n] 编号核对）：**']
    for item in normalized:
        label = CITE_KIND_LABELS.get(item['kind'], '公开资料')
        note = ('（%s）' % item['note']) if item.get('note') else ''
        url = _safe_https(item.get('url'))
        link = (' · [查看公开原文](%s)' % url.replace('(', '%28').replace(')', '%29')) if url else ''
        lines.append('%d. **【%s】**%s%s%s' % (item['index'], label, item['title'], note, link))
    return '\n'.join(lines) + '\n'


def render_citations_html(citations):
    """渲染零 JS 静态 HTML 出处核验盒。"""
    normalized = cards._normalize_citations(citations)
    if not normalized:
        return ''
    normalized.sort(key=lambda c: c['index'])
    rows = []
    for item in normalized:
        label = CITE_KIND_LABELS.get(item['kind'], '公开资料')
        note = ('（%s）' % html.escape(item['note'])) if item.get('note') else ''
        url = _safe_https(item.get('url'))
        link = (
            ' · <a href="%s" target="_blank" rel="noopener noreferrer">查看公开原文</a>'
            % html.escape(url, quote=True)
        ) if url else ''
        rows.append(
            '<li value="%d"><strong>【%s】</strong>%s%s%s</li>'
            % (item['index'], html.escape(label), html.escape(item['title']), note, link)
        )
    return (
        '<div class="fm-box"><div class="fm-sec" style="margin-top:0">引用资料与核验出处</div>'
        '<ol class="fm-list">%s</ol></div>' % ''.join(rows)
    )


# ==================== A0 开箱欢迎卡 ====================

def build_welcome_model():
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
    data = model or build_welcome_model()
    caps = ''.join('<li><strong>%s</strong>：%s</li>' % (html.escape(n), html.escape(d)) for n, d in (data.get('capabilities') or ()))
    cats = ''.join('<li><strong>%s</strong>：%s</li>' % (html.escape(n), html.escape(d)) for n, d in (data.get('categories') or ()))
    chips = ''.join('<span class="fm-chip">%s</span>' % html.escape(t) for t in (data.get('templates') or ()))
    fragment = (
        '<section class="fm-welcome">'
        + _base_css('fm-welcome')
        + '<div class="fm-card">'
        + '<h2 class="fm-h2">%s</h2>' % html.escape(data.get('title') or '筛电上手指南')
        + '<p class="fm-sub">%s</p>' % html.escape(data.get('subtitle') or '')
        + '<div class="fm-sec">核心能力</div><ol class="fm-list">%s</ol>' % caps
        + '<div class="fm-sec">在售核心品类</div><ul class="fm-list">%s</ul>' % cats
        + '<div class="fm-sec">试试这样问我</div><div class="fm-chips">%s</div>' % chips
        + '</div></section>'
    )
    return commerce_ui.html_page(fragment, '筛电通用 Skill · 上手指南') if fmt == 'html' else fragment


def render_welcome(model=None, fmt='md', host_profile=None, budget=None):
    data = model or build_welcome_model()
    md = render_welcome_markdown(data)
    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', 1, md, ''
    return 'completed', 1, md, render_welcome_html(data, fmt)


# ==================== A3 五分区单品详情卡 ====================

def _return_status_text(status):
    if status == 'NOT_APPLICABLE':
        return '不支持七天无理由退货'
    if status == 'SUPPORTED':
        return '支持七天无理由退货'
    return '退换规则暂未公示'


def render_detail(model, fmt='md', host_profile=None, budget=None):
    """A3 五分区单品详情卡（前置店铺资质与服务保障，零 JS，诚实缺省收敛）。"""
    if not isinstance(model, dict) or not cards.clean(model.get('title')):
        return 'completed', 0, '', ''
    title = cards.clean(model.get('title'))
    trust = cards._normalize_trust(model.get('trust')) or {}
    sg = trust.get('service_guarantees') or {}
    samples = cards._normalize_price_samples(model.get('price_samples'))
    brand = cards._normalize_brand_profile(model.get('brand'))
    evidences = cards._normalize_regulatory_evidence(model.get('regulatory_evidence'))
    citations = cards._normalize_citations(model.get('citations'))
    full_params = [
        (cards.clean(p.get('label')), cards.clean(p.get('value')))
        for p in (model.get('full_params') or [])
        if isinstance(p, dict) and cards.clean(p.get('label')) and cards.clean(p.get('value'))
    ][:100]

    # Markdown 单列底座
    md_lines = ['### 单品详情 · %s' % title, '']
    # 1. 前置店铺资质与服务保障
    md_lines.append('**一、店铺资质与服务保障**')
    store_name = trust.get('store_name') or '暂未公示'
    lic_text = (
        '已核验（%s）' % trust['license_number_masked']
        if trust.get('license_verified') and trust.get('license_number_masked')
        else ('已核验' if trust.get('license_verified') else '暂未公示')
    )
    ret_text = _return_status_text(sg.get('return_status'))
    ship_text = sg.get('shipping_promise') or '暂未公示'
    md_lines.append('- 店铺：%s ｜ 营业执照：%s' % (store_name, lic_text))
    auths = [a['brand_name'] for a in (trust.get('brand_authorizations') or []) if a.get('status') == 'APPROVED']
    if auths:
        md_lines.append('- 店铺生效品牌授权：%s' % '、'.join(auths[:6]))
    md_lines.append('- 售后退换：**%s** ｜ 发货承诺：%s' % (ret_text, ship_text))
    if sg.get('freight_responsibility'):
        md_lines.append('- 运费规则：%s' % sg['freight_responsibility'])
    md_lines.append('')

    # 2. 多平台比价
    if samples:
        md_lines.append('**二、多平台比价参考**')
        for s in samples:
            md_lines.append('- ' + cards._format_price_sample_p3(s))
        md_lines.append('')

    # 3. 完整参数
    if full_params:
        md_lines.append('**三、商品参数**')
        for label, value in full_params[:20]:
            md_lines.append('- %s：%s' % (label, value))
        md_lines.append('')

    # 4. 品牌背书
    if brand:
        md_lines.append('**四、品牌背景与资质（%s）**' % (brand.get('brand_name') or '品牌'))
        if brand.get('summary'):
            md_lines.append(brand['summary'])
        for q in brand.get('qualifications') or []:
            md_lines.append('- %s' % q)
        md_lines.append('')

    # 5. 监管证据
    if evidences:
        md_lines.append('**五、监管与官方证据**')
        for ev in evidences:
            rec = ('（编号：%s）' % ev['record_id']) if ev.get('record_id') else ''
            url = _safe_https(ev.get('public_url'))
            link = (' · [公开查询](%s)' % url.replace('(', '%28').replace(')', '%29')) if url else ''
            md_lines.append('- %s：%s%s%s' % (ev['publisher'], ev['summary'], rec, link))
        md_lines.append('')

    cite_md = render_citations_md(citations)
    if cite_md:
        md_lines.append(cite_md.strip())
    md_out = '\n'.join(md_lines).rstrip() + '\n'

    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', 1, md_out, ''

    # 静态 HTML 五分区卡片
    ret_badge_cls = 'fm-warn' if sg.get('return_status') == 'NOT_APPLICABLE' else 'fm-badge'
    trust_html = (
        '<div class="fm-box">'
        '<div class="fm-sec" style="margin-top:0">一、店铺资质与服务保障</div>'
        '<div>店铺：<strong>%s</strong> ｜ 营业执照：%s</div>'
        '<div style="margin-top:4px"><span class="%s">%s</span><span class="fm-badge">发货：%s</span></div>'
        '%s%s</div>'
        % (
            html.escape(store_name),
            html.escape(lic_text),
            ret_badge_cls,
            html.escape(ret_text),
            html.escape(ship_text),
            ('<div style="margin-top:4px">生效品牌授权：%s</div>' % html.escape('、'.join(auths[:6]))) if auths else '',
            ('<div style="margin-top:4px">运费说明：%s</div>' % html.escape(sg['freight_responsibility'])) if sg.get('freight_responsibility') else '',
        )
    )
    cmp_html = ''
    if samples:
        rows = []
        for s in samples:
            src = _safe_https(s.get('source_url'))
            src_a = (' <a href="%s" target="_blank" rel="noopener noreferrer">来源</a>' % html.escape(src, quote=True)) if src else ''
            if s.get('same_spec'):
                save = ('<strong>省 ¥%s</strong>' % html.escape(s['saving_amount'])) if s.get('saving_amount') else ''
                rows.append('<li>%s ¥%s %s%s</li>' % (html.escape(s['platform_name']), html.escape(s['comparison_price']), save, src_a))
            else:
                ext = html.escape(s.get('ext_spec_text') or '异规格')
                rows.append('<li>%s %s（¥%s）%s</li>' % (html.escape(s['platform_name']), ext, html.escape(s['comparison_price']), src_a))
        cmp_html = '<div class="fm-sec">二、多平台比价</div><ul class="fm-list">%s</ul>' % ''.join(rows)

    params_html = ''
    if full_params:
        p_rows = ''.join('<li><strong>%s</strong>：%s</li>' % (html.escape(k), html.escape(v)) for k, v in full_params)
        params_html = '<details open><summary>三、完整商品参数（共 %d 项）</summary><ul class="fm-list">%s</ul></details>' % (len(full_params), p_rows)

    brand_html = ''
    if brand:
        q_rows = ''.join('<li>%s</li>' % html.escape(q) for q in (brand.get('qualifications') or []))
        brand_html = (
            '<div class="fm-sec">四、品牌背书 · %s</div>'
            '%s%s'
            % (
                html.escape(brand.get('brand_name') or '品牌'),
                ('<p class="fm-sub">%s</p>' % html.escape(brand['summary'])) if brand.get('summary') else '',
                ('<ul class="fm-list">%s</ul>' % q_rows) if q_rows else '',
            )
        )

    ev_html = ''
    if evidences:
        e_rows = []
        for ev in evidences:
            url = _safe_https(ev.get('public_url'))
            link = (' · <a href="%s" target="_blank" rel="noopener noreferrer">官方查询</a>' % html.escape(url, quote=True)) if url else ''
            e_rows.append('<li><strong>%s</strong>：%s%s</li>' % (html.escape(ev['publisher']), html.escape(ev['summary']), link))
        ev_html = '<div class="fm-sec">五、监管与官方证据</div><ul class="fm-list">%s</ul>' % ''.join(e_rows)

    fragment = (
        '<section class="fm-detail">'
        + _base_css('fm-detail')
        + '<div class="fm-card">'
        + '<h2 class="fm-h2">%s</h2>' % html.escape(title)
        + trust_html + cmp_html + params_html + brand_html + ev_html + render_citations_html(citations)
        + '</div></section>'
    )
    html_out = commerce_ui.html_page(fragment, '单品详情 · ' + title) if fmt == 'html' else fragment
    return 'completed', 1, md_out, html_out


# ==================== A2 并排对比卡 ====================

def render_compare(model, fmt='md', host_profile=None, budget=None):
    """A2 并排对比卡（Markdown 单列对比，HTML 2-3 列自适应并排网格）。"""
    items = (model.get('items') if isinstance(model, dict) else model) or []
    valid = [it for it in items if isinstance(it, dict) and cards.clean(it.get('title'))][:3]
    if len(valid) < 2:
        return 'completed', 0, '', ''

    md_lines = ['### 候选商品并排对比（共 %d 款）' % len(valid), '']
    cols_html = []
    for idx, it in enumerate(valid, 1):
        title = cards.clean(it.get('title'))
        price = cards.money(it.get('price_amount'))
        price_str = ('¥' + price) if price else '价格未提供'
        dims = []
        for d in (it.get('dimensions') or [])[:12]:
            if isinstance(d, dict):
                k = cards.clean(d.get('label') or d.get('name'))
                v = cards.clean(d.get('value') or d.get('text'))
                if k and v:
                    dims.append((k, v))
        md_lines.append('#### %d. %s · **%s**' % (idx, title, price_str))
        for k, v in dims:
            md_lines.append('- %s：%s' % (k, v))
        md_lines.append('')
        dim_lis = ''.join('<li><strong>%s</strong>：%s</li>' % (html.escape(k), html.escape(v)) for k, v in dims)
        cols_html.append(
            '<div class="fm-card">'
            '<div class="fm-badge">候选 %d</div>'
            '<h3 class="fm-h2" style="font-size:14px;margin-top:4px">%s</h3>'
            '<div style="font-size:15px;font-weight:600;color:var(--fm-accent);margin-bottom:6px">%s</div>'
            '<ul class="fm-list">%s</ul></div>'
            % (idx, html.escape(title), html.escape(price_str), dim_lis)
        )
    md_out = '\n'.join(md_lines).rstrip() + '\n'
    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', len(valid), md_out, ''
    fragment = (
        '<section class="fm-compare">'
        + _base_css('fm-compare')
        + '<div class="fm-grid">%s</div></section>' % ''.join(cols_html)
    )
    html_out = commerce_ui.html_page(fragment, '商品并排对比') if fmt == 'html' else fragment
    return 'completed', len(valid), md_out, html_out


# ==================== A4/A5 在售与站外去水分分析 / 口碑调研卡 ====================

def render_analysis(model, fmt='md', host_profile=None, budget=None):
    """A4/A5 在售/站外商品分析与口碑调研卡（含 [1][2] 出处盒，不外显外部评论条数或原话）。"""
    if not isinstance(model, dict):
        return 'completed', 0, '', ''
    # 兼容 filtmall.product-research/v1（CollectResponseVO 透传）
    if 'summary' not in model and any(k in model for k in ('product', 'feedback', 'knowledge')):
        prod = model.get('product') if isinstance(model.get('product'), dict) else {}
        title = cards.clean(prod.get('title') or prod.get('goodsName')) or '商品深度调研'
        degraded = bool(model.get('partialDegraded'))
        summary = '已完成商品公开信息与口碑调研整理。' + ('（部分来源本次降级，已基于已核实资料收敛结论）' if degraded else '')
        model = {
            'mode': 'in_stock' if prod.get('goodsId') or prod.get('goods_id') else 'external',
            'title': title,
            'summary': summary,
            'pros': [],
            'cons': [],
            'caveat': '外部评价仅提炼共性观点与适用建议，具体以实物包装为准。',
            'citations': [],
        }

    title = cards.clean(model.get('title'))
    summary = cards.clean(model.get('summary'))
    if not title or not summary:
        return 'completed', 0, '', ''
    mode = '在售商品分析' if model.get('mode') == 'in_stock' else '站外商品调研'
    pros = [cards.clean(x) for x in (model.get('pros') or []) if cards.clean(x)][:10]
    cons = [cards.clean(x) for x in (model.get('cons') or []) if cards.clean(x)][:10]
    caveat = cards.clean(model.get('caveat'))
    citations = cards._normalize_citations(model.get('citations'))

    md_lines = ['### %s · %s' % (mode, title), '', summary, '']
    if pros:
        md_lines.append('**核实优势：**')
        for p in pros:
            md_lines.append('- %s' % p)
        md_lines.append('')
    if cons:
        md_lines.append('**局限与避坑：**')
        for c in cons:
            md_lines.append('- %s' % c)
        md_lines.append('')
    if caveat:
        md_lines.append('> **注意**：%s' % caveat)
        md_lines.append('')
    cite_md = render_citations_md(citations)
    if cite_md:
        md_lines.append(cite_md.strip())
    md_out = '\n'.join(md_lines).rstrip() + '\n'

    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', 1, md_out, ''

    pros_html = ('<div class="fm-sec">核实优势</div><ul class="fm-list">%s</ul>' % ''.join('<li>%s</li>' % html.escape(p) for p in pros)) if pros else ''
    cons_html = ('<div class="fm-sec">局限与避坑</div><ul class="fm-list">%s</ul>' % ''.join('<li>%s</li>' % html.escape(c) for c in cons)) if cons else ''
    caveat_html = ('<div class="fm-box"><strong>注意：</strong>%s</div>' % html.escape(caveat)) if caveat else ''
    fragment = (
        '<section class="fm-analysis">'
        + _base_css('fm-analysis')
        + '<div class="fm-card">'
        + '<span class="fm-badge">%s</span>' % html.escape(mode)
        + '<h2 class="fm-h2" style="margin-top:6px">%s</h2>' % html.escape(title)
        + '<p class="fm-sub" style="color:var(--fm-fg)">%s</p>' % html.escape(summary)
        + pros_html + cons_html + caveat_html + render_citations_html(citations)
        + '</div></section>'
    )
    html_out = commerce_ui.html_page(fragment, '%s · %s' % (mode, title)) if fmt == 'html' else fragment
    return 'completed', 1, md_out, html_out


# ==================== 块采集与统一注册表 ====================

def collect_p3_blocks(result):
    """从 context_documents 采集已固化的三期展示块（detail / compare / analysis）。"""
    blocks = {'detail': [], 'compare': [], 'analysis': []}
    docs = result.get('context_documents') or []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        val = doc.get('value') if isinstance(doc.get('value'), dict) else {}
        block = val.get('block') if isinstance(val.get('block'), dict) else None
        if not block:
            continue
        schema = block.get('schema')
        payload = block.get('payload')
        if not isinstance(payload, dict):
            continue
        if schema in DETAIL_SCHEMAS:
            blocks['detail'].append(payload)
        elif schema in COMPARE_SCHEMAS:
            blocks['compare'].append(payload)
        elif schema in ANALYSIS_SCHEMAS or schema in RESEARCH_SCHEMAS:
            blocks['analysis'].append(payload)
    return blocks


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
    'detail': render_detail,
    'compare': render_compare,
    'analysis': render_analysis,
}


def register(kind, renderer):
    if not isinstance(kind, str) or not kind.strip():
        raise ValueError('kind must be a non-empty string')
    CARD_RENDERERS[kind] = renderer


def get(kind):
    return CARD_RENDERERS.get(kind)


def render_card(kind, model, fmt='md', host_profile=None, budget=None):
    """按注册表渲染单类卡片，内置异常隔离与 lingguang(cards=none) 禁出 HTML 守卫。"""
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
