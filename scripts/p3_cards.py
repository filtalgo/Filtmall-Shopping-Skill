"""筛电通用 Skill 3.0 卡片渲染注册表与 P3.0 专属展示卡（像素级对齐 P3.0 原型）。

收口承载：
- 统一卡片注册表与异常隔离调度（CARD_RENDERERS / render_card）
- A0 开箱欢迎卡（welcome -> welcome.html）
- A2 并排对比卡（compare -> products-compare.html）
- A3 五分区单品详情卡（detail -> product-detail.html）
- A4/A5 在售与站外去水分分析 / 口碑调研卡（analysis -> product-analysis.html）
- [1][2] 引用资料与核验出处盒（render_citations_md / render_citations_html）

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
    ('1. 休闲肉食与每日零食', '内蒙古原切风干牛肉干、川味冷吃、无添加坚果（¥19.9–¥79）'),
    ('2. 功效护肤与个护日耗', '备案舒缓修护面膜、含氟/不含氟牙膏、控油洗护（¥18.6–¥69）'),
    ('3. 通勤电脑包与差旅收纳', '12/14/16 英寸防泼水斜挎包与轻量双肩包（¥118–¥368）'),
    ('4. 站外全网口碑调研与分析', '筛电未上架商品也可查成分真伪、拆解营销词与全网优缺点'),
)

DEFAULT_TEMPLATES = (
    '推荐100元以内的补水面膜，只查询',
    '我想买配料干净的原切牛肉干',
    '预算250元买能装14寸电脑且低于800g的通勤包',
    '帮我查一下某款热门护肤品的成分与口碑靠不靠谱',
)

FCARD_P3_CSS = (
    '<style>'
    '.fcard-root{--fcard-fg:#111111;--fcard-muted:#6b6b66;--fcard-line:rgba(0,0,0,.14);'
    '--fcard-surface:#ffffff;--fcard-surface2:#f6f6f3;--fcard-price:#A32D2D;--fcard-price-bg:#FCEBEB;'
    '--fcard-ok:#1d6b43;--fcard-ok-bg:#eaf5ee;--commerce-card-radius:12px;'
    'font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;'
    'color:var(--fcard-fg);display:flex;flex-direction:column;gap:11px;max-width:100%;box-sizing:border-box}'
    '.fcard-root *{box-sizing:border-box}'
    '.fcard-root a{text-decoration:none;color:inherit}'
    '.fcard-top-row{display:flex;align-items:center;gap:5px;margin-bottom:5px;flex-wrap:wrap}'
    '.fcard-rank{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-price-bg);color:var(--fcard-price);font-weight:600}'
    '.fcard-match{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:#edf4ff;color:#1f5599;font-weight:600}'
    '.fcard-hit{font-size:11px;line-height:1;padding:3.5px 6px;border-radius:4px;background:var(--fcard-ok-bg);color:var(--fcard-ok);font-weight:600}'
    '.fcard-chip{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-surface2);color:var(--fcard-muted)}'
    '.fcard-t{font-size:14px;line-height:1.42;font-weight:650;margin:0;word-break:break-word}'
    '.fcard-price-row{display:flex;align-items:baseline;gap:6px;margin-top:5px;flex-wrap:wrap}'
    '.fcard-price{font-size:18px;font-weight:700;color:var(--fcard-price);font-variant-numeric:tabular-nums}'
    '.fcard-origin{font-size:12px;color:var(--fcard-muted);text-decoration:line-through}'
    '.fcard-unit{font-size:11.5px;color:var(--fcard-muted)}'
    '.fcard-reason-box{margin-top:2px;padding:7px 9px;border-radius:6px;background:var(--fcard-surface2)}'
    '.fcard-reason-label{font-size:11px;color:var(--fcard-price);margin-right:6px;white-space:nowrap;font-weight:600}'
    '.fcard-r{font-size:12px;line-height:1.55;color:var(--fcard-fg)}'
    '.fcard-save{font-size:11px;line-height:1;padding:3px 5.5px;border-radius:4px;background:var(--fcard-price-bg);color:var(--fcard-price);font-weight:650}'
    '.fcard-unit-cmp-tag{font-size:11px;line-height:1;padding:3px 5.5px;border-radius:4px;background:#efefea;color:#5b5a52;font-weight:600}'
    '.fcard-cmp-txt{font-size:11.5px;color:var(--fcard-muted)}'
    '.fcard-src-link{font-size:11.8px;color:var(--fcard-price);text-decoration:none;font-weight:500;white-space:nowrap}'
    '.fcard-src-link:hover{text-decoration:underline}'
    '.fcard-go{display:inline-flex;align-items:center;padding:4.5px 10px;border-radius:6px;background:var(--fcard-price);color:#ffffff !important;font-size:12px;font-weight:600;white-space:nowrap}'
    '.fcard-footer-note{font-size:11.5px;color:var(--fcard-muted);padding:0 2px}'
    '.fcard-welcome{background:var(--fcard-surface);border:.5px solid var(--fcard-line);border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:10px}'
    '.fcard-cat-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'
    '.fcard-cat-box{background:#f8f7f3;border:.5px solid rgba(0,0,0,.09);border-radius:8px;padding:8px 10px;display:flex;flex-direction:column;gap:3px;font-size:12px}'
    '.fcard-compare-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(195px,1fr));gap:9px}'
    '.fcard-cmp-col{background:var(--fcard-surface);border:.5px solid var(--fcard-line);border-radius:11px;padding:11px;display:flex;flex-direction:column;gap:7px}'
    '.fcard-cmp-col.is-primary-static{border:1.2px solid rgba(163,45,45,.55)}'
    '.fcard-cmp-kv{font-size:11.5px;line-height:1.45;padding-top:5px;border-top:1px dashed rgba(0,0,0,.08)}'
    '.fcard-cmp-kv b{color:#55544e;display:block;font-size:11px}'
    '.fcard-detail-card{display:flex;flex-direction:column;gap:11px;padding:14px;border-radius:var(--commerce-card-radius);border:.5px solid var(--fcard-line);background:var(--fcard-surface)}'
    '.fcard-detail-head-row{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap}'
    '.fcard-detail-title{margin:0;font-size:15.5px;line-height:1.4;font-weight:700;color:var(--fcard-fg)}'
    '.fcard-detail-cta{display:inline-flex;align-items:center;padding:6.5px 13px;border-radius:7px;background:var(--fcard-price);color:#ffffff !important;font-size:12px;font-weight:600;white-space:nowrap}'
    '.fcard-sec{border:.5px solid var(--fcard-line);border-radius:9px;padding:10px 11px;background:#fafaf8;display:flex;flex-direction:column;gap:7px}'
    '.fcard-sec.is-trust-sec{background:#f6faf7;border-color:rgba(29,107,67,.28)}'
    '.fcard-sec.is-cite-sec{background:#f5f8fd;border-color:#d5e2f5}'
    '.fcard-sec.is-depuff-sec{background:#fffdf8;border-color:#ead9b4}'
    '.fcard-sec-hd{display:flex;align-items:baseline;justify-content:space-between;gap:6px;flex-wrap:wrap}'
    '.fcard-sec-hd h4{margin:0;font-size:12.5px;font-weight:700;color:#1b1b18}'
    '.fcard-sec-hd span{font-size:11.5px;color:var(--fcard-muted)}'
    '.fcard-cmp-row{background:#ffffff;border:.5px solid rgba(0,0,0,.1);border-radius:7px;padding:7px 9px;display:flex;align-items:center;justify-content:space-between;gap:6px 8px;flex-wrap:wrap;font-size:12px}'
    '.fcard-brand-tags{display:flex;flex-wrap:wrap;gap:5px}'
    '.fcard-brand-tag{font-size:11px;padding:2px 7px;border-radius:4px;background:#ffffff;border:.5px solid rgba(31,85,153,.28);color:#1f5599}'
    '.fcard-trust-tag{font-size:11px;padding:2.5px 7px;border-radius:4px;background:#ffffff;border:.5px solid rgba(29,107,67,.32);color:#1d6b43;font-weight:600}'
    '.fcard-param-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 10px;font-size:11.8px}'
    '.fcard-param-grid span{color:var(--fcard-muted)}'
    '.fcard-analysis-card{display:flex;flex-direction:column;gap:10px;padding:14px;border-radius:var(--commerce-card-radius);border:.5px solid var(--fcard-line);background:var(--fcard-surface)}'
    '.fcard-bridge-banner{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 10px;border-radius:8px;font-size:12px;line-height:1.45}'
    '.fcard-bridge-banner.is-instock{background:#eef7f1;border:1px solid #bfe0cb;color:#195837}'
    '.fcard-bridge-banner.is-offsite{background:#eef4ff;border:1px solid #c6dafc;color:#1d4987}'
    '.fcard-pros-cons{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'
    '.fcard-pc-box{background:#ffffff;border:.5px solid rgba(0,0,0,.09);border-radius:7px;padding:7px 9px;font-size:12px;line-height:1.5}'
    '.fcard-pc-box.pro{border-top:2.5px solid #1d6b43}'
    '.fcard-pc-box.con{border-top:2.5px solid #b45309}'
    '.fcard-ref-list{margin:0;padding-left:17px;display:flex;flex-direction:column;gap:5px;font-size:11.5px;line-height:1.5;color:#3a3a35}'
    'details{font-size:12px;line-height:1.55}'
    'details summary{cursor:pointer;font-weight:600;color:var(--fcard-fg)}'
    '@media(max-width:560px){.fcard-cat-grid,.fcard-compare-grid,.fcard-param-grid,.fcard-pros-cons{grid-template-columns:1fr}}'
    '@media(prefers-color-scheme:dark){.fcard-root{--fcard-fg:#ECEBE6;--fcard-muted:#A9A79F;--fcard-line:rgba(255,255,255,.16);--fcard-surface:#1E1E1C;--fcard-surface2:#2A2A27;--fcard-price:#F09595;--fcard-price-bg:#501313}}'
    '</style>'
)


def _safe_https(url):
    return cards.comparison_source(url or '')


# ==================== 引用资料与核验出处盒 ====================

def render_citations_md(citations):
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
    normalized = cards._normalize_citations(citations)
    if not normalized:
        return ''
    normalized.sort(key=lambda c: c['index'])
    rows = []
    for item in normalized:
        label = CITE_KIND_LABELS.get(item['kind'], '公开资料')
        note = ('<br><span style="color:#66655e">%s</span>' % html.escape(item['note'])) if item.get('note') else ''
        url = _safe_https(item.get('url'))
        link = (
            ' · <a class="fcard-src-link" href="%s" target="_blank" rel="noopener noreferrer">查看公开原文 ↗</a>'
            % html.escape(url, quote=True)
        ) if url else ''
        rows.append(
            '<li value="%d"><strong>【%s】%s</strong>%s%s</li>'
            % (item['index'], html.escape(label), html.escape(item['title']), note, link)
        )
    return (
        '<section class="fcard-sec is-cite-sec">'
        '<div class="fcard-sec-hd"><h4>引用资料与核验出处清单</h4><span>按编号核查事实来源</span></div>'
        '<ol class="fcard-ref-list">%s</ol></section>' % ''.join(rows)
    )


# ==================== A0 开箱欢迎卡 ====================

def build_welcome_model():
    return {
        'title': '把预算和硬条件告诉 AI：同规格货比三家、查成分口碑、直买好价现货',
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
    cat_boxes = ''.join(
        '<div class="fcard-cat-box"><strong>%s</strong><span class="fcard-cmp-txt">%s</span></div>'
        % (html.escape(n), html.escape(d))
        for n, d in (data.get('categories') or ())
    )
    fragment = (
        FCARD_P3_CSS
        + '<div class="fcard-root"><article class="fcard-welcome">'
        + '<div class="fcard-top-row"><span class="fcard-rank">筛电开箱指南</span>'
        + '<span class="fcard-match">无竞价广告 · 源头比价筛选</span></div>'
        + '<h3 class="fcard-t" style="font-size:15px">%s</h3>' % html.escape(data.get('title') or '')
        + '<div class="fcard-cat-grid">%s</div>' % cat_boxes
        + '<div class="fcard-footer-note">提示：直接发送任意场景示例（即便带“只查询”也会正常输出商品卡片）。</div>'
        + '</article></div>'
    )
    return commerce_ui.html_page(fragment, '筛电开箱指南') if fmt == 'html' else fragment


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

    store_name = trust.get('store_name') or '暂未公示'
    lic_text = (
        '营业执照已核验（%s）' % trust['license_number_masked']
        if trust.get('license_verified') and trust.get('license_number_masked')
        else ('营业执照已核验' if trust.get('license_verified') else '营业执照暂未公示')
    )
    ret_text = _return_status_text(sg.get('return_status'))
    ship_text = sg.get('shipping_promise') or '暂未公示'
    auths = [a['brand_name'] for a in (trust.get('brand_authorizations') or []) if a.get('status') == 'APPROVED']

    md_lines = ['### 单品详情 · %s' % title, '']
    md_lines.append('**一、店铺资质与服务保障**')
    md_lines.append('- 店铺：%s ｜ %s' % (store_name, lic_text))
    if auths:
        md_lines.append('- 店铺生效品牌授权：%s' % '、'.join(auths[:6]))
    md_lines.append('- 售后退换：**%s** ｜ 发货承诺：%s' % (ret_text, ship_text))
    if sg.get('freight_responsibility'):
        md_lines.append('- 运费规则：%s' % sg['freight_responsibility'])
    md_lines.append('')
    if samples:
        md_lines.append('**二、多平台比价参考**')
        for s in samples:
            md_lines.append('- ' + cards._format_price_sample_p3(s))
        md_lines.append('')
    if full_params:
        md_lines.append('**三、完整商品参数**')
        for label, value in full_params[:20]:
            md_lines.append('- %s：%s' % (label, value))
        md_lines.append('')
    if brand:
        md_lines.append('**四、品牌背景与资质（%s）**' % (brand.get('brand_name') or '品牌'))
        if brand.get('summary'):
            md_lines.append(brand['summary'])
        for q in brand.get('qualifications') or []:
            md_lines.append('- %s' % q)
        md_lines.append('')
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

    # 静态 HTML：对齐 P3.0 .fcard-detail-card
    trust_tags = []
    if trust.get('license_verified'):
        trust_tags.append('<span class="fcard-trust-tag">✓ %s</span>' % html.escape(lic_text))
    else:
        trust_tags.append('<span class="fcard-chip">%s</span>' % html.escape(lic_text))
    if sg.get('return_status') == 'NOT_APPLICABLE':
        trust_tags.append('<span class="fcard-save">%s</span>' % html.escape(ret_text))
    else:
        trust_tags.append('<span class="fcard-trust-tag">✓ %s</span>' % html.escape(ret_text))
    if auths:
        trust_tags.append('<span class="fcard-trust-tag">✓ 品牌授权：%s</span>' % html.escape('、'.join(auths[:3])))

    sg_cells = [
        '<div><span>售后退换：</span><strong>%s</strong></div>' % html.escape(ret_text),
        '<div><span>发货承诺：</span>%s</div>' % html.escape(ship_text),
    ]
    if sg.get('freight_responsibility'):
        sg_cells.append('<div><span>运费规则：</span>%s</div>' % html.escape(sg['freight_responsibility']))
    trust_sec = (
        '<section class="fcard-sec is-trust-sec">'
        '<div class="fcard-sec-hd"><h4>店铺资质与服务保障 · %s</h4><span>前置透明核验</span></div>'
        '<div class="fcard-brand-tags">%s</div>'
        '<div class="fcard-param-grid">%s</div></section>'
        % (html.escape(store_name), ''.join(trust_tags), ''.join(sg_cells))
    )

    cmp_sec = ''
    if samples:
        rows = []
        for s in samples:
            src = _safe_https(s.get('source_url'))
            src_a = ('<a class="fcard-src-link" href="%s" target="_blank" rel="noopener noreferrer">查看比价来源 ↗</a>' % html.escape(src, quote=True)) if src else ''
            if s.get('same_spec'):
                save = (' · <span class="fcard-save">立省 ¥%s</span>' % html.escape(s['saving_amount'])) if s.get('saving_amount') else ''
                rows.append('<div class="fcard-cmp-row"><div><strong>%s</strong> · 同规格 ¥%s%s</div>%s</div>' % (html.escape(s['platform_name']), html.escape(s['comparison_price']), save, src_a))
            else:
                ext = html.escape(s.get('ext_spec_text') or '异规格')
                rows.append('<div class="fcard-cmp-row"><div><strong>%s</strong> · %s ¥%s · <span class="fcard-unit-cmp-tag">规格不同不标立省</span></div>%s</div>' % (html.escape(s['platform_name']), ext, html.escape(s['comparison_price']), src_a))
        cmp_sec = '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>多平台同规格比价清单</h4><span>仅同规格标立省</span></div>%s</section>' % ''.join(rows)

    brand_sec = ''
    if brand:
        btags = ''.join('<span class="fcard-brand-tag">✓ %s</span>' % html.escape(q) for q in (brand.get('qualifications') or []))
        brand_sec = (
            '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>品牌背景与资质 · %s</h4><span>已核实品牌资料</span></div>'
            '%s%s<div class="fcard-footer-note">说明：品牌资质仅代表品牌实力，不等同于单款商品功效。</div></section>'
            % (
                html.escape(brand.get('brand_name') or '品牌'),
                ('<div style="font-size:12px">%s</div>' % html.escape(brand['summary'])) if brand.get('summary') else '',
                ('<div class="fcard-brand-tags">%s</div>' % btags) if btags else '',
            )
        )

    param_sec = ''
    if full_params:
        p_cells = ''.join('<div><span>%s：</span>%s</div>' % (html.escape(k), html.escape(v)) for k, v in full_params)
        param_sec = (
            '<section class="fcard-sec"><details open>'
            '<summary>完整商品参数（共 %d 项）</summary>'
            '<div class="fcard-param-grid" style="margin-top:6px">%s</div></details></section>'
            % (len(full_params), p_cells)
        )

    ev_sec = ''
    if evidences:
        e_rows = []
        for ev in evidences:
            url = _safe_https(ev.get('public_url'))
            link = (' · <a class="fcard-src-link" href="%s" target="_blank" rel="noopener noreferrer">公开原文 ↗</a>' % html.escape(url, quote=True)) if url else ''
            e_rows.append('<li><strong>%s</strong>：%s%s</li>' % (html.escape(ev['publisher']), html.escape(ev['summary']), link))
        ev_sec = '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>监管与官方证据</h4><span>官方备案核验</span></div><ol class="fcard-ref-list">%s</ol></section>' % ''.join(e_rows)

    fragment = (
        FCARD_P3_CSS
        + '<div class="fcard-root"><article class="fcard-detail-card">'
        + '<div class="fcard-top-row"><span class="fcard-rank">单品详情（静态 HTML）</span></div>'
        + '<div class="fcard-detail-head-row"><h3 class="fcard-detail-title">%s</h3></div>' % html.escape(title)
        + trust_sec + cmp_sec + brand_sec + param_sec + ev_sec + render_citations_html(citations)
        + '</article></div>'
    )
    html_out = commerce_ui.html_page(fragment, '单品详情 · ' + title) if fmt == 'html' else fragment
    return 'completed', 1, md_out, html_out


# ==================== A2 并排对比卡 ====================

def render_compare(model, fmt='md', host_profile=None, budget=None):
    items = (model.get('items') if isinstance(model, dict) else model) or []
    valid = [it for it in items if isinstance(it, dict) and cards.clean(it.get('title'))][:3]
    if len(valid) < 2:
        return 'completed', 0, '', ''

    md_lines = ['### 候选商品并排对比（共 %d 款）' % len(valid), '']
    cols_html = []
    for idx, it in enumerate(valid, 1):
        is_primary = (idx == 1)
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
        kv_html = ''.join('<div class="fcard-cmp-kv"><b>%s</b>%s</div>' % (html.escape(k), html.escape(v)) for k, v in dims)
        col_cls = 'fcard-cmp-col is-primary-static' if is_primary else 'fcard-cmp-col'
        rank_txt = '#%d 首选' % idx if is_primary else '#%d 备选' % idx
        cols_html.append(
            '<article class="%s">'
            '<div class="fcard-top-row"><span class="fcard-rank">%s</span></div>'
            '<p class="fcard-t" style="font-size:13px">%s</p>'
            '<div class="fcard-price-row"><span class="fcard-price">%s</span></div>'
            '%s</article>'
            % (col_cls, html.escape(rank_txt), html.escape(title), html.escape(price_str), kv_html)
        )
    md_out = '\n'.join(md_lines).rstrip() + '\n'
    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', len(valid), md_out, ''
    fragment = (
        FCARD_P3_CSS
        + ('<div class="fcard-root"><div class="fcard-compare-grid">%s</div>' % ''.join(cols_html))
        + '<div class="fcard-footer-note">分载体横向对比：宽屏静态 HTML 并排对照，手机窄屏自动折为单列纵向。</div></div>'
    )
    html_out = commerce_ui.html_page(fragment, '候选商品并排对比') if fmt == 'html' else fragment
    return 'completed', len(valid), md_out, html_out


# ==================== A4/A5 在售与站外去水分分析 / 口碑调研卡 ====================

def render_analysis(model, fmt='md', host_profile=None, budget=None):
    if not isinstance(model, dict):
        return 'completed', 0, '', ''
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
    in_stock = model.get('mode') == 'in_stock'
    mode = '在售商品深度分析' if in_stock else '站外未上架口碑调研'
    pros = [cards.clean(x) for x in (model.get('pros') or []) if cards.clean(x)][:10]
    cons = [cards.clean(x) for x in (model.get('cons') or []) if cards.clean(x)][:10]
    caveat = cards.clean(model.get('caveat'))
    citations = cards._normalize_citations(model.get('citations'))

    md_lines = ['### %s · %s' % (mode, title), '', summary, '']
    if pros:
        md_lines.append('**高频正向核实：**')
        for p in pros:
            md_lines.append('- %s' % p)
        md_lines.append('')
    if cons:
        md_lines.append('**局限与槽点提醒：**')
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

    banner = (
        '<div class="fcard-bridge-banner is-instock"><div><strong>✓ 筛电在售现货 · 已双向衔接比价与直购</strong></div></div>'
        if in_stock else
        '<div class="fcard-bridge-banner is-offsite"><div><strong>站外/未上架商品 · 已启用「商品分析 + 全网口碑调研」</strong></div></div>'
    )
    pc_html = ''
    if pros or cons:
        pro_lis = '<br>'.join('• ' + html.escape(p) for p in pros) if pros else '暂无'
        con_lis = '<br>'.join('• ' + html.escape(c) for c in cons) if cons else '暂无'
        pc_html = (
            '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>核心优点与局限对照</h4><span>正负向集中点兼顾</span></div>'
            '<div class="fcard-pros-cons">'
            '<div class="fcard-pc-box pro"><strong style="color:#1d6b43">✓ 核实优势：</strong><br>%s</div>'
            '<div class="fcard-pc-box con"><strong style="color:#8a5610">! 局限与慎用：</strong><br>%s</div>'
            '</div></section>' % (pro_lis, con_lis)
        )
    caveat_html = (
        '<section class="fcard-sec is-depuff-sec"><div class="fcard-sec-hd"><h4>重要提醒与边界</h4></div>'
        '<div style="font-size:12px;line-height:1.55">%s</div></section>' % html.escape(caveat)
    ) if caveat else ''
    fragment = (
        FCARD_P3_CSS
        + '<div class="fcard-root"><article class="fcard-analysis-card">'
        + banner
        + '<div class="fcard-top-row"><span class="fcard-rank">%s</span><span class="fcard-match">事实 · 口碑 · 去水分三分离</span></div>' % html.escape(mode)
        + '<h3 class="fcard-detail-title">%s</h3>' % html.escape(title)
        + '<div class="fcard-reason-box"><span class="fcard-reason-label">核验结论</span><span class="fcard-r">%s</span></div>' % html.escape(summary)
        + pc_html + caveat_html + render_citations_html(citations)
        + '<div class="fcard-footer-note">纯静态 HTML 分析卡：换版本重算、继续追问或切回在售比价请在对话输入指令。</div>'
        + '</article></div>'
    )
    html_out = commerce_ui.html_page(fragment, '%s · %s' % (mode, title)) if fmt == 'html' else fragment
    return 'completed', 1, md_out, html_out


# ==================== 块采集与统一注册表 ====================

def collect_p3_blocks(result):
    blocks = {'detail': [], 'compare': [], 'analysis': []}
    for doc in (result.get('context_documents') or []):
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
