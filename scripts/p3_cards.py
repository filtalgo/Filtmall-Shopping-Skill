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
import base64
import html
import re
import time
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
    '.fcard-root{--fcard-fg:#111111;--fcard-fg-2:#3a3a35;--fcard-muted:#6b6b66;--fcard-line:rgba(0,0,0,.14);--fcard-line-soft:rgba(0,0,0,.09);'
    '--fcard-surface:#ffffff;--fcard-surface2:#f6f6f3;--fcard-sec-bg:#fafaf8;--fcard-inner-bg:#ffffff;'
    '--fcard-price:#A32D2D;--fcard-price-bg:#FCEBEB;--fcard-btn-bg:#A32D2D;--fcard-btn-fg:#ffffff;'
    '--fcard-ok:#1d6b43;--fcard-ok-bg:#eaf5ee;--fcard-ok-sec:#f6faf7;--fcard-ok-line:rgba(29,107,67,.28);'
    '--fcard-blue:#1f5599;--fcard-blue-bg:#edf4ff;--fcard-blue-sec:#f5f8fd;--fcard-blue-line:#d5e2f5;'
    '--fcard-amber:#7a4b0b;--fcard-amber-bg:#fffaf0;--fcard-amber-sec:#fffdf8;--fcard-amber-line:#ead9b4;--fcard-amber-accent:#c77d12;'
    '--fcard-tag-bg:#efefea;--fcard-tag-fg:#5b5a52;--commerce-card-radius:12px;'
    'font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;'
    'color:var(--fcard-fg);display:flex;flex-direction:column;gap:11px;max-width:100%;box-sizing:border-box}'
    '.fcard-root *{box-sizing:border-box}'
    '.fcard-root a{text-decoration:none;color:inherit}'
    '.fcard-top-row{display:flex;align-items:center;gap:5px;margin-bottom:5px;flex-wrap:wrap}'
    '.fcard-rank{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-price-bg);color:var(--fcard-price);font-weight:600}'
    '.fcard-match{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-blue-bg);color:var(--fcard-blue);font-weight:600}'
    '.fcard-hit{font-size:11px;line-height:1;padding:3.5px 6px;border-radius:4px;background:var(--fcard-ok-bg);color:var(--fcard-ok);font-weight:600}'
    '.fcard-chip{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-surface2);color:var(--fcard-muted)}'
    '.fcard-t{font-size:14px;line-height:1.42;font-weight:650;margin:0;word-break:break-word;color:var(--fcard-fg)}'
    '.fcard-price-row{display:flex;align-items:baseline;gap:6px;margin-top:5px;flex-wrap:wrap}'
    '.fcard-price{font-size:18px;font-weight:700;color:var(--fcard-price);font-variant-numeric:tabular-nums}'
    '.fcard-origin{font-size:12px;color:var(--fcard-muted);text-decoration:line-through}'
    '.fcard-unit{font-size:11.5px;color:var(--fcard-muted)}'
    '.fcard-reason-box{margin-top:2px;padding:7px 9px;border-radius:6px;background:var(--fcard-surface2)}'
    '.fcard-reason-label{font-size:11px;color:var(--fcard-price);margin-right:6px;white-space:nowrap;font-weight:600}'
    '.fcard-r{font-size:12px;line-height:1.55;color:var(--fcard-fg)}'
    '.fcard-save{font-size:11px;line-height:1;padding:3px 5.5px;border-radius:4px;background:var(--fcard-price-bg);color:var(--fcard-price);font-weight:650}'
    '.fcard-unit-cmp-tag{font-size:11px;line-height:1;padding:3px 5.5px;border-radius:4px;background:var(--fcard-tag-bg);color:var(--fcard-tag-fg);font-weight:600}'
    '.fcard-cmp-txt{font-size:11.5px;color:var(--fcard-muted)}'
    '.fcard-src-link{font-size:11.8px;color:var(--fcard-price);text-decoration:none;font-weight:500;white-space:nowrap}'
    '.fcard-src-link:hover{text-decoration:underline}'
    '.fcard-go{display:inline-flex;align-items:center;padding:4.5px 10px;border-radius:6px;background:var(--fcard-btn-bg);color:var(--fcard-btn-fg) !important;font-size:12px;font-weight:600;white-space:nowrap}'
    '.fcard-footer-note{font-size:11.5px;color:var(--fcard-muted);padding:0 2px}'
    '.fcard-welcome{background:var(--fcard-surface);border:.5px solid var(--fcard-line);border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:10px}'
    '.fcard-cat-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'
    '.fcard-cat-box{background:var(--fcard-sec-bg);border:.5px solid var(--fcard-line-soft);border-radius:8px;padding:8px 10px;display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--fcard-fg)}'
    '.fcard-compare-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(195px,1fr));gap:9px}'
    '.fcard-cmp-col{background:var(--fcard-surface);border:.5px solid var(--fcard-line);border-radius:11px;padding:11px;display:flex;flex-direction:column;gap:7px}'
    '.fcard-cmp-col.is-primary-static{border:1.2px solid rgba(163,45,45,.55)}'
    '.fcard-cmp-col-img{width:100%;height:104px;border-radius:8px;background:var(--fcard-surface2);display:flex;align-items:center;justify-content:center;padding:6px;overflow:hidden}'
    '.fcard-cmp-col-img img{max-width:88px;max-height:88px;width:auto;height:auto;object-fit:contain;display:block}'
    '.fcard-thumb-na{font-size:11px;line-height:1.3;color:var(--fcard-muted);text-align:center}'
    '.fcard-cmp-kv{font-size:11.5px;line-height:1.45;padding-top:5px;border-top:1px dashed var(--fcard-line-soft);color:var(--fcard-fg)}'
    '.fcard-cmp-kv b{color:var(--fcard-muted);display:block;font-size:11px}'
    '.fcard-detail-card{display:flex;flex-direction:column;gap:11px;padding:14px;border-radius:var(--commerce-card-radius);border:.5px solid var(--fcard-line);background:var(--fcard-surface)}'
    '.fcard-detail-hero{width:100%;height:204px;border-radius:10px;background:var(--fcard-surface2);border:.5px solid var(--fcard-line-soft);display:flex;align-items:center;justify-content:center;padding:12px;overflow:hidden}'
    '.fcard-detail-hero img{max-width:176px;max-height:176px;width:auto;height:auto;object-fit:contain;display:block}'
    '.fcard-detail-head-row{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap}'
    '.fcard-detail-title{margin:0;font-size:15.5px;line-height:1.4;font-weight:700;color:var(--fcard-fg)}'
    '.fcard-detail-cta{display:inline-flex;align-items:center;padding:6.5px 13px;border-radius:7px;background:var(--fcard-btn-bg);color:var(--fcard-btn-fg) !important;font-size:12px;font-weight:600;white-space:nowrap}'
    '.fcard-sku-static-list{display:flex;flex-wrap:wrap;gap:6px}'
    '.fcard-sku-pill{font-size:11.5px;padding:4px 8px;border-radius:6px;border:.5px solid var(--fcard-line);background:var(--fcard-inner-bg);color:var(--fcard-fg-2)}'
    '.fcard-sku-pill.is-cur{border-color:var(--fcard-price);background:var(--fcard-price-bg);color:var(--fcard-price);font-weight:600}'
    '.fcard-sku-pill.is-out{opacity:.5;text-decoration:line-through}'
    '.fcard-depuff-mini{margin-top:2px;padding:6px 9px;border-radius:6px;background:var(--fcard-amber-bg);border:.5px solid var(--fcard-amber-line);font-size:11.8px;line-height:1.5;color:var(--fcard-fg-2)}'
    '.fcard-param-grp{background:var(--fcard-inner-bg);border:.5px solid var(--fcard-line-soft);border-radius:7px;padding:7px 9px}'
    '.fcard-param-grp-t{font-size:11.5px;font-weight:700;color:var(--fcard-muted);margin-bottom:5px;padding-bottom:3px;border-bottom:1px dashed var(--fcard-line-soft)}'
    '.fcard-cite-sup{display:inline-block;font-size:10px;line-height:1;padding:1px 4px;margin-left:2px;border-radius:3px;background:var(--fcard-blue-bg);color:var(--fcard-blue);font-weight:700;vertical-align:super}'
    '.fcard-ana-head{display:flex;gap:12px;align-items:center}'
    '.fcard-ana-thumb{width:84px;height:84px;flex:0 0 84px;border-radius:9px;background:var(--fcard-surface2);border:.5px solid var(--fcard-line-soft);padding:6px;display:flex;align-items:center;justify-content:center;overflow:hidden}'
    '.fcard-ana-thumb img{max-width:100%;max-height:100%;object-fit:contain;display:block}'
    '.fcard-ver-pill{display:inline-block;font-size:11px;font-weight:600;padding:2px 7px;border-radius:4px;background:var(--fcard-tag-bg);color:var(--fcard-tag-fg);margin-top:4px}'
    '.fcard-depuff-item{background:var(--fcard-inner-bg);border:.5px solid var(--fcard-amber-line);border-left:3px solid var(--fcard-amber-accent);border-radius:6px;padding:7px 9px;font-size:12px;line-height:1.52;display:flex;flex-direction:column;gap:3px;color:var(--fcard-fg-2)}'
    '.fcard-depuff-claim{font-weight:700;color:var(--fcard-amber);font-size:11.8px}'
    '.fcard-sec{border:.5px solid var(--fcard-line);border-radius:9px;padding:10px 11px;background:var(--fcard-sec-bg);display:flex;flex-direction:column;gap:7px;color:var(--fcard-fg)}'
    '.fcard-sec.is-trust-sec{background:var(--fcard-ok-sec);border-color:var(--fcard-ok-line)}'
    '.fcard-sec.is-cite-sec{background:var(--fcard-blue-sec);border-color:var(--fcard-blue-line)}'
    '.fcard-sec.is-depuff-sec{background:var(--fcard-amber-sec);border-color:var(--fcard-amber-line)}'
    '.fcard-sec-hd{display:flex;align-items:baseline;justify-content:space-between;gap:6px;flex-wrap:wrap}'
    '.fcard-sec-hd h4{margin:0;font-size:12.5px;font-weight:700;color:var(--fcard-fg)}'
    '.fcard-sec-hd span{font-size:11.5px;color:var(--fcard-muted)}'
    '.fcard-cmp-row{background:var(--fcard-inner-bg);border:.5px solid var(--fcard-line-soft);border-radius:7px;padding:7px 9px;display:flex;align-items:center;justify-content:space-between;gap:6px 8px;flex-wrap:wrap;font-size:12px;color:var(--fcard-fg)}'
    '.fcard-brand-tags{display:flex;flex-wrap:wrap;gap:5px}'
    '.fcard-brand-tag{font-size:11px;padding:2px 7px;border-radius:4px;background:var(--fcard-inner-bg);border:.5px solid var(--fcard-blue-line);color:var(--fcard-blue)}'
    '.fcard-trust-tag{font-size:11px;padding:2.5px 7px;border-radius:4px;background:var(--fcard-inner-bg);border:.5px solid var(--fcard-ok-line);color:var(--fcard-ok);font-weight:600}'
    '.fcard-param-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 10px;font-size:11.8px;color:var(--fcard-fg)}'
    '.fcard-param-grid span{color:var(--fcard-muted)}'
    '.fcard-analysis-card{display:flex;flex-direction:column;gap:10px;padding:14px;border-radius:var(--commerce-card-radius);border:.5px solid var(--fcard-line);background:var(--fcard-surface)}'
    '.fcard-bridge-banner{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 10px;border-radius:8px;font-size:12px;line-height:1.45}'
    '.fcard-bridge-banner.is-instock{background:var(--fcard-ok-bg);border:1px solid var(--fcard-ok-line);color:var(--fcard-ok)}'
    '.fcard-bridge-banner.is-offsite{background:var(--fcard-blue-bg);border:1px solid var(--fcard-blue-line);color:var(--fcard-blue)}'
    '.fcard-pros-cons{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'
    '.fcard-pc-box{background:var(--fcard-inner-bg);border:.5px solid var(--fcard-line-soft);border-radius:7px;padding:7px 9px;font-size:12px;line-height:1.5;color:var(--fcard-fg-2)}'
    '.fcard-pc-box.pro{border-top:2.5px solid var(--fcard-ok)}'
    '.fcard-pc-box.con{border-top:2.5px solid var(--fcard-amber-accent)}'
    '.fcard-ref-list{margin:0;padding-left:17px;display:flex;flex-direction:column;gap:5px;font-size:11.5px;line-height:1.5;color:var(--fcard-fg-2)}'
    '.fcard-rev-summary{background:var(--fcard-amber-bg);border:.5px solid var(--fcard-amber-line);border-radius:7px;padding:8px 10px;font-size:12px;line-height:1.55;color:var(--fcard-fg-2)}'
    '.fcard-rev-item{background:var(--fcard-inner-bg);border:.5px solid var(--fcard-line-soft);border-radius:7px;padding:8px 10px;display:flex;flex-direction:column;gap:4px}'
    '.fcard-rev-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--fcard-fg)}'
    '.fcard-rev-meta{font-size:11.5px;color:var(--fcard-muted)}'
    '.fcard-rev-body{font-size:12px;line-height:1.55;color:var(--fcard-fg-2);word-break:break-word}'
    '.fcard-rev-disc{font-size:11px;color:var(--fcard-muted)}'
    '.fcard-rev-badge{font-size:10.5px;font-weight:600;padding:1.5px 6px;border-radius:4px;background:var(--fcard-blue-bg);color:var(--fcard-blue);border:.5px solid var(--fcard-blue-line)}'
    '.fcard-rev-badge.is-buyer{background:var(--fcard-ok-bg);color:var(--fcard-ok);border-color:var(--fcard-ok-line)}'
    'details{font-size:12px;line-height:1.55;color:var(--fcard-fg)}'
    'details summary{cursor:pointer;font-weight:600;color:var(--fcard-fg)}'
    '@media(max-width:560px){.fcard-cat-grid,.fcard-compare-grid,.fcard-param-grid,.fcard-pros-cons{grid-template-columns:1fr}}'
    '@media(prefers-color-scheme:dark){.fcard-root{'
    '--fcard-fg:#ECEBE6;--fcard-fg-2:#D3D0C8;--fcard-muted:#A9A79F;'
    '--fcard-line:rgba(255,255,255,.16);--fcard-line-soft:rgba(255,255,255,.11);'
    '--fcard-surface:#1E1E1C;--fcard-surface2:#2A2A27;--fcard-sec-bg:#252522;--fcard-inner-bg:#1A1A18;'
    '--fcard-price:#F09595;--fcard-price-bg:#4A1A1A;--fcard-btn-bg:#C94A4A;--fcard-btn-fg:#ffffff;'
    '--fcard-ok:#6EE7A8;--fcard-ok-bg:#162B20;--fcard-ok-sec:#18241E;--fcard-ok-line:rgba(110,231,168,.28);'
    '--fcard-blue:#8BB8FF;--fcard-blue-bg:#17263B;--fcard-blue-sec:#18212E;--fcard-blue-line:rgba(139,184,255,.28);'
    '--fcard-amber:#F3C677;--fcard-amber-bg:#2B2316;--fcard-amber-sec:#252017;--fcard-amber-line:rgba(243,198,119,.30);--fcard-amber-accent:#D99B38;'
    '--fcard-tag-bg:#2E2E2A;--fcard-tag-fg:#D5D3CA}}'
    '</style>'
)


def _safe_https(url):
    return cards.comparison_source(url or '')


def _inline_img_src(url, budget=None):
    """优先将 OSS 商品图压缩内联为 data URI（对齐 page.html/cart.html），失败时回退原 HTTPS URL。"""
    clean_url = _safe_https(url)
    if not clean_url:
        return ''
    if clean_url.startswith('data:'):
        return clean_url
    deadline = budget.start() if budget is not None else None
    rem = max(0.0, deadline - time.monotonic()) if deadline is not None else 3.0
    if rem > 0.2:
        try:
            got = cards.thumbnail_data(clean_url, min(2.5, rem))
            if got:
                data, mime = got
                return 'data:%s;base64,%s' % (mime, base64.b64encode(data).decode('ascii'))
        except Exception:
            pass
    return clean_url


def _escape_with_cite_html(text):
    escaped = html.escape(str(text or ''))
    return re.sub(r'\[(\d{1,2})\]', r'<sup class="fcard-cite-sup">[\1]</sup>', escaped)


def _product_h5_url(item):
    direct = _safe_https(item.get('url'))
    if direct:
        return direct
    gid = cards.clean(item.get('goods_id') or item.get('goodsId'))
    sku = cards.clean(item.get('sku_id') or item.get('skuId'))
    if not gid:
        return ''
    q = 'goodsId=' + cards.urllib.parse.quote(gid, safe='')
    if sku:
        q += '&skuId=' + cards.urllib.parse.quote(sku, safe='')
    return cards.DEFAULT_URL_BASE + '?' + q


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
        note = ('<br><span style="color:var(--fcard-muted)">%s</span>' % html.escape(item['note'])) if item.get('note') else ''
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


_RATING_LABELS = {
    'GOOD': '好评',
    'MODERATE': '中评',
    'WORSE': '差评',
    '好评': '好评',
    '中评': '中评',
    '差评': '差评',
}


def _normalize_detail_reviews(raw):
    if not isinstance(raw, dict):
        return None
    summary = cards.clean(raw.get('summary'))
    queried_at = cards.clean(raw.get('queried_at'))
    raw_buyer_count = raw.get('buyer_count')
    items = []
    buyer_seen = 0
    for it in (raw.get('items') or [])[:5]:
        if not isinstance(it, dict):
            continue
        st = cards.clean(it.get('source_type')).upper()
        if st not in ('BUYER_REVIEW', 'TESTER_FEEDBACK'):
            continue
        content = cards.clean(it.get('content'))
        if not content:
            continue
        if st == 'BUYER_REVIEW':
            buyer_seen += 1
        r_raw = cards.clean(it.get('rating')).upper()
        items.append({
            'source_type': st,
            'author_masked': cards.clean(it.get('author_masked') or it.get('author')),
            'rating': _RATING_LABELS.get(r_raw) or _RATING_LABELS.get(cards.clean(it.get('rating'))) or '',
            'sku_spec': cards.clean(it.get('sku_spec')),
            'published_at': cards.clean(it.get('published_at'))[:10],
            'content': content,
            'organizer': cards.clean(it.get('organizer')),
            'benefit_disclosure': cards.clean(it.get('benefit_disclosure')),
        })
    buyer_count = raw_buyer_count if isinstance(raw_buyer_count, int) and not isinstance(raw_buyer_count, bool) and raw_buyer_count > 0 else buyer_seen
    if not summary and not items:
        return None
    return {
        'summary': summary,
        'queried_at': queried_at,
        'buyer_count': buyer_count,
        'items': items,
    }


def render_detail(model, fmt='md', host_profile=None, budget=None):
    if not isinstance(model, dict) or not cards.clean(model.get('title')):
        return 'completed', 0, '', ''
    title = cards.clean(model.get('title'))
    trust = cards._normalize_trust(model.get('trust')) or {}
    sg = trust.get('service_guarantees') or {}
    samples = cards._normalize_price_samples(model.get('price_samples'))
    brand = cards._normalize_brand_profile(model.get('brand'))
    evidences = cards._normalize_regulatory_evidence(model.get('regulatory_evidence'))
    reviews = _normalize_detail_reviews(model.get('reviews'))
    citations = cards._normalize_citations(model.get('citations'))
    full_params = [
        (cards.clean(p.get('label')), cards.clean(p.get('value')))
        for p in (model.get('full_params') or [])
        if isinstance(p, dict) and cards.clean(p.get('label')) and cards.clean(p.get('value'))
    ][:100]

    store_name = trust.get('store_name') or '暂未公示'
    if trust.get('license_verified'):
        lic_text = (
            '营业执照已核验（%s）' % trust['license_number_masked']
            if trust.get('license_number_masked') else '营业执照已核验'
        )
    else:
        lic_text = ''  # 未核验到执照：按 TDD 2.2 静默隐藏，不输出“暂未公示”
    ret_text = _return_status_text(sg.get('return_status'))
    ship_text = sg.get('shipping_promise') or '暂未公示'
    auths = [a['brand_name'] for a in (trust.get('brand_authorizations') or []) if a.get('status') == 'APPROVED']

    _CN_NUMS = ('一', '二', '三', '四', '五', '六')
    sec_idx = 0

    def _next_sec_heading(heading_text):
        nonlocal sec_idx
        num = _CN_NUMS[sec_idx] if sec_idx < len(_CN_NUMS) else str(sec_idx + 1)
        sec_idx += 1
        return '#### %s、%s' % (num, heading_text)

    md_lines = ['### 单品详情 · %s' % title, '']
    freight_rule = sg.get('freight_responsibility') or ''
    freight_ins = sg.get('freight_insurance')
    if freight_ins == 'NONE' and '运费险' not in freight_rule:
        freight_text = '无运费险（非质量问题退货运费自理）' + (('；' + freight_rule) if freight_rule else '')
    elif freight_ins == 'INCLUDED' and '运费险' not in freight_rule:
        freight_text = '赠送运费险' + (('；' + freight_rule) if freight_rule else '')
    else:
        freight_text = freight_rule
    md_lines.append(_next_sec_heading('店铺资质与服务保障'))
    md_lines.append('')
    md_lines.append('- 店铺：%s ｜ %s' % (store_name, lic_text) if lic_text else '- 店铺：%s' % store_name)
    if auths:
        md_lines.append('- 店铺生效品牌授权：%s' % '、'.join(auths[:6]))
    md_lines.append('- 售后退换：**%s** ｜ 发货承诺：%s' % (ret_text, ship_text))
    if freight_text:
        md_lines.append('- 运费规则：%s' % freight_text)
    md_lines.append('')
    if samples:
        md_lines.append(_next_sec_heading('多平台比价参考'))
        md_lines.append('')
        for s in samples:
            md_lines.append('- ' + cards._format_price_sample_p3(s))
        md_lines.append('')
    if brand:
        md_lines.append(_next_sec_heading('品牌背景与资质（%s）' % (brand.get('brand_name') or '品牌')))
        md_lines.append('')
        if brand.get('summary'):
            md_lines.append(brand['summary'])
        for q in brand.get('qualifications') or []:
            md_lines.append('- %s' % q)
        md_lines.append('')
    if full_params:
        md_lines.append(_next_sec_heading('完整商品参数'))
        md_lines.append('')
        for label, value in full_params[:20]:
            md_lines.append('- %s：%s' % (label, value))
        md_lines.append('')
    if reviews:
        hdr_cnt = ('（站内已购评价 %d 条）' % reviews['buyer_count']) if reviews.get('buyer_count') else ''
        md_lines.append(_next_sec_heading('全网口碑调研与精选真实评价%s' % hdr_cnt))
        md_lines.append('')
        if reviews.get('summary'):
            q_dt = (
                '（%s 查询）' % reviews['queried_at']
                if reviews.get('queried_at') and reviews['queried_at'] not in reviews['summary']
                else ''
            )
            md_lines.append('> **口碑调研总结**：%s%s' % (reviews['summary'], q_dt))
            md_lines.append('')
        for rv in reviews.get('items') or []:
            is_tester = (rv['source_type'] == 'TESTER_FEEDBACK')
            role = rv.get('author_masked') or ('受邀体验反馈' if is_tester else '已购用户')
            spec_str = (
                ('规格：' if is_tester else '已购：') + rv['sku_spec']
                if rv.get('sku_spec') else ''
            )
            meta_parts = [p for p in (rv.get('rating'), spec_str, rv.get('published_at')) if p]
            meta_str = ('（%s）' % ' · '.join(meta_parts)) if meta_parts else ''
            disc = ''
            if is_tester:
                d_parts = [p for p in (('组织方：' + rv['organizer']) if rv.get('organizer') else '', rv.get('benefit_disclosure')) if p]
                if d_parts:
                    disc = ' *[%s]*' % '，'.join(d_parts)
            md_lines.append('- **%s**%s：%s%s' % (role, meta_str, rv['content'], disc))
        md_lines.append('')
    if evidences:
        md_lines.append(_next_sec_heading('监管与官方证据'))
        md_lines.append('')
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

    # 静态 HTML：对齐 P3.0 .fcard-detail-card（含 Hero 大图 / SKU pills / 参数分组 / 顶部 CTA / 联系客服 / [n] 角标）
    images_allowed = (host_profile or {}).get('images') != 'none'
    goods_id = cards.clean(model.get('goods_id') or model.get('goodsId'))
    detail_url = _product_h5_url(model)
    price_val = cards.money(model.get('price') or model.get('price_amount'))
    origin_val = cards.money(model.get('origin_price') or model.get('original_price_amount'))
    spec_val = cards.clean(model.get('spec') or model.get('spec_summary'))
    unit_val = cards.clean(model.get('unit_price')) or cards._infer_unit_price(price_val, spec_val)
    match_pct = model.get('match_percent')
    hit_tags = [cards.clean(t) for t in (model.get('hit_tags') or []) if cards.clean(t)][:6]
    stock_lbl = cards.AVAILABILITY.get(cards.clean(model.get('availability'))) or ''
    thumb = _safe_https(model.get('thumbnail'))
    reason_val = cards.clean(model.get('reason') or model.get('recommendation_reason'))
    caveat_val = cards.clean(model.get('caveat'))
    depuff_mini = cards.clean(model.get('depuff_line') or model.get('depuff_summary'))

    top_badges = ['<span class="fcard-rank">单品详情（静态 HTML）</span>']
    if isinstance(match_pct, (int, float)) and not isinstance(match_pct, bool):
        top_badges.append('<span class="fcard-match">匹配 %d%%</span>' % max(0, min(100, int(round(match_pct)))))
    for tag in hit_tags:
        t_txt = tag if tag.startswith('✓') else ('✓ ' + tag)
        top_badges.append('<span class="fcard-hit">%s</span>' % html.escape(t_txt))
    if stock_lbl:
        top_badges.append('<span class="fcard-chip">%s</span>' % html.escape(stock_lbl))

    hero_html = ''
    if images_allowed and thumb:
        hero_src = _inline_img_src(thumb, budget)
        if hero_src:
            hero_html = '<div class="fcard-detail-hero"><img src="%s" alt="%s"></div>' % (
                html.escape(hero_src, quote=True), html.escape(title, quote=True)
            )

    title_full = (title + ' · ' + spec_val) if (spec_val and spec_val != '默认') else title
    price_row_html = ''
    if price_val:
        origin_s = ('<span class="fcard-origin">¥%s</span>' % html.escape(origin_val)) if origin_val else ''
        unit_s = ('<span class="fcard-unit">%s · 无竞价排序</span>' % html.escape(unit_val)) if unit_val else '<span class="fcard-unit">无竞价排序</span>'
        price_row_html = '<div class="fcard-price-row"><span class="fcard-price" style="font-size:21px">¥%s</span>%s%s</div>' % (
            html.escape(price_val), origin_s, unit_s
        )
    cta_html = (
        '<a class="fcard-detail-cta" href="%s" target="_blank" rel="noopener noreferrer">查看商品 ›</a>'
        % html.escape(detail_url, quote=True)
    ) if detail_url else ''
    head_row_html = (
        '<div class="fcard-detail-head-row">'
        '<div style="min-width:0;flex:1"><h3 class="fcard-detail-title">%s</h3>%s</div>%s</div>'
        % (html.escape(title_full), price_row_html, cta_html)
    )

    reason_box_html = ''
    if reason_val or caveat_val:
        combined = reason_val + ((' 注意：' + caveat_val) if caveat_val else '')
        reason_box_html = '<div class="fcard-reason-box"><span class="fcard-reason-label">推荐依据</span><span class="fcard-r">%s</span></div>' % _escape_with_cite_html(combined.strip())
    depuff_html = (
        '<div class="fcard-depuff-mini"><strong>宣传去水分核对：</strong>%s</div>' % _escape_with_cite_html(depuff_mini)
    ) if depuff_mini else ''

    sku_html = ''
    raw_skus = model.get('skus') or []
    if isinstance(raw_skus, list) and raw_skus:
        pills = []
        for s in raw_skus[:10]:
            if not isinstance(s, dict):
                continue
            s_spec = cards.clean(s.get('spec') or s.get('spec_summary'))
            if not s_spec:
                continue
            s_price = cards.money(s.get('price') or s.get('price_amount'))
            is_cur = bool(s.get('current') or s.get('is_current'))
            is_out = (s.get('availability') == 'out_of_stock') or bool(s.get('disabled'))
            cls = 'fcard-sku-pill is-out' if is_out else ('fcard-sku-pill is-cur' if is_cur else 'fcard-sku-pill')
            suffix = '（当前规格）' if is_cur else (' · 缺货' if is_out else ' · 有货')
            label = '%s%s%s' % (s_spec, (' · ¥' + s_price) if s_price else '', suffix)
            pills.append('<span class="%s">%s</span>' % (cls, html.escape(label)))
        if pills:
            sku_html = (
                '<div><div style="font-size:12px;font-weight:600;margin-bottom:5px;color:var(--fcard-fg-2)">'
                '规格状态一览（静态展示，切规格或购买请在对话回复）</div>'
                '<div class="fcard-sku-static-list">%s</div></div>' % ''.join(pills)
            )

    trust_tags = []
    if lic_text:
        trust_tags.append('<span class="fcard-trust-tag">✓ %s</span>' % html.escape(lic_text))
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
    if freight_text:
        sg_cells.append('<div><span>运费规则：</span>%s</div>' % html.escape(freight_text))
    raw_trust = model.get('trust') if isinstance(model.get('trust'), dict) else {}
    cs_url = _safe_https(
        model.get('customer_service_url') or model.get('im_url')
        or raw_trust.get('customer_service_url') or raw_trust.get('im_url')
    )
    cs_link = (
        '<a class="fcard-src-link" href="%s" target="_blank" rel="noopener noreferrer">联系客服 ↗</a>'
        % html.escape(cs_url, quote=True)
    ) if cs_url else '<span>前置透明核验</span>'
    trust_sec = (
        '<section class="fcard-sec is-trust-sec">'
        '<div class="fcard-sec-hd"><h4>店铺资质与服务保障 · %s</h4>%s</div>'
        '<div class="fcard-brand-tags">%s</div>'
        '<div class="fcard-param-grid">%s</div></section>'
        % (html.escape(store_name), cs_link, ''.join(trust_tags), ''.join(sg_cells))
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
                unit_part = (' · <span class="fcard-unit">%s</span>' % html.escape(s['unit_price'])) if s.get('unit_price') else ''
                rows.append('<div class="fcard-cmp-row"><div><strong>%s</strong> · %s ¥%s%s · <span class="fcard-unit-cmp-tag">规格不同按单位价对比</span></div>%s</div>' % (html.escape(s['platform_name']), ext, html.escape(s['comparison_price']), unit_part, src_a))
        cmp_sec = '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>多平台同规格比价清单</h4><span>规格不同按单位价对比</span></div>%s</section>' % ''.join(rows)

    brand_sec = ''
    if brand:
        btags = ''.join('<span class="fcard-brand-tag">✓ %s</span>' % _escape_with_cite_html(q) for q in (brand.get('qualifications') or []))
        brand_sec = (
            '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>品牌背景与资质 · %s</h4><span>已核实品牌资料</span></div>'
            '%s%s<div class="fcard-footer-note">说明：品牌资质仅代表品牌实力，不等同于单款商品功效。</div></section>'
            % (
                html.escape(brand.get('brand_name') or '品牌'),
                ('<div style="font-size:12px">%s</div>' % _escape_with_cite_html(brand['summary'])) if brand.get('summary') else '',
                ('<div class="fcard-brand-tags">%s</div>' % btags) if btags else '',
            )
        )

    param_sec = ''
    param_groups = model.get('param_groups') or []
    if isinstance(param_groups, list) and param_groups:
        grp_blocks = []
        for g in param_groups[:8]:
            if not isinstance(g, dict):
                continue
            g_name = cards.clean(g.get('group') or g.get('title')) or '参数'
            g_items = [
                (cards.clean(p.get('label')), cards.clean(p.get('value')))
                for p in (g.get('items') or [])
                if isinstance(p, dict) and cards.clean(p.get('label')) and cards.clean(p.get('value'))
            ]
            if not g_items:
                continue
            cells = ''.join('<div><span>%s：</span>%s</div>' % (html.escape(k), html.escape(v)) for k, v in g_items)
            grp_blocks.append('<div class="fcard-param-grp"><div class="fcard-param-grp-t">%s</div><div class="fcard-param-grid">%s</div></div>' % (html.escape(g_name), cells))
        if grp_blocks:
            param_sec = '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>完整商品参数</h4><span>客观备案与标签核验</span></div>%s</section>' % ''.join(grp_blocks)
    elif full_params:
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
            e_rows.append('<li><strong>%s</strong>：%s%s</li>' % (html.escape(ev['publisher']), _escape_with_cite_html(ev['summary']), link))
        ev_sec = '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>监管与官方证据</h4><span>官方备案核验</span></div><ol class="fcard-ref-list">%s</ol></section>' % ''.join(e_rows)

    rev_sec = ''
    if reviews:
        rev_blocks = []
        if reviews.get('summary'):
            q_note = ('（%s 查询）' % html.escape(reviews['queried_at'])) if reviews.get('queried_at') else ''
            rev_blocks.append(
                '<div class="fcard-rev-summary"><strong>全网口碑调研总结%s：</strong>%s</div>'
                % (q_note, _escape_with_cite_html(reviews['summary']))
            )
        for rv in reviews.get('items') or []:
            is_tester = (rv['source_type'] == 'TESTER_FEEDBACK')
            badge_cls = 'fcard-rev-badge' if is_tester else 'fcard-rev-badge is-buyer'
            role_txt = '受邀体验反馈' if is_tester else '已购用户'
            left_parts = ['<span class="%s">%s</span>' % (badge_cls, role_txt)]
            if rv.get('rating'):
                left_parts.append('<strong>%s</strong>' % html.escape(rv['rating']))
            right_parts = []
            if rv.get('sku_spec'):
                right_parts.append('%s：%s' % ('规格' if is_tester else '已购', html.escape(rv['sku_spec'])))
            if rv.get('published_at'):
                right_parts.append(html.escape(rv['published_at']))
            disc_html = ''
            if is_tester:
                d_parts = []
                if rv.get('organizer'):
                    d_parts.append('组织方：' + html.escape(rv['organizer']))
                if rv.get('benefit_disclosure'):
                    d_parts.append('披露：' + html.escape(rv['benefit_disclosure']))
                if d_parts:
                    disc_html = '<div class="fcard-rev-disc">%s</div>' % ' · '.join(d_parts)
            rev_blocks.append(
                '<div class="fcard-rev-item">'
                '<div class="fcard-rev-head">'
                '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">%s</div>'
                '<span class="fcard-rev-meta">%s</span>'
                '</div>'
                '<div class="fcard-rev-body">%s</div>%s</div>'
                % (''.join(left_parts), ' · '.join(right_parts), _escape_with_cite_html(rv['content']), disc_html)
            )
        hd_right = ('站内已购评价 %d 条' % reviews['buyer_count']) if reviews.get('buyer_count') else '真实核验与综合总结'
        rev_sec = (
            '<section class="fcard-sec">'
            '<div class="fcard-sec-hd"><h4>全网口碑调研与精选真实评价</h4><span>%s</span></div>'
            '%s</section>' % (hd_right, ''.join(rev_blocks))
        )

    fragment = (
        FCARD_P3_CSS
        + '<div class="fcard-root"><article class="fcard-detail-card">'
        + ('<div class="fcard-top-row">%s</div>' % ''.join(top_badges))
        + hero_html + head_row_html + reason_box_html + depuff_html + sku_html
        + trust_sec + cmp_sec + brand_sec + param_sec + rev_sec + ev_sec + render_citations_html(citations)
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

    images_allowed = (host_profile or {}).get('images') != 'none'
    md_lines = ['### 候选商品并排对比（共 %d 款）' % len(valid), '']
    cols_html = []
    for idx, it in enumerate(valid, 1):
        is_primary = (idx == 1)
        title = cards.clean(it.get('title'))
        price = cards.money(it.get('price') or it.get('price_amount'))
        price_str = ('¥' + price) if price else '价格未提供'
        spec = cards.clean(it.get('spec') or it.get('spec_summary'))
        unit_price = cards.clean(it.get('unit_price')) or cards._infer_unit_price(price, spec)
        match_pct = it.get('match_percent')
        hit_tags = [cards.clean(t) for t in (it.get('hit_tags') or []) if cards.clean(t)][:6]
        thumb = _safe_https(it.get('thumbnail'))
        url = _product_h5_url(it)
        reason = cards.clean(it.get('reason') or it.get('recommendation_reason'))
        caveat = cards.clean(it.get('caveat'))
        samples = cards._normalize_price_samples(it.get('price_samples'))
        same_cmps = [s for s in samples if s.get('same_spec')]

        dims = []
        raw_dims = it.get('dimensions') or []
        for d in raw_dims[:12]:
            if isinstance(d, dict):
                k = cards.clean(d.get('label') or d.get('name'))
                v = cards.clean(d.get('value') or d.get('text'))
                if k and v:
                    dims.append((k, v))
            elif isinstance(d, str) and cards.clean(d):
                dims.append(('', cards.clean(d)))
        key3_list = [cards.clean(x) for x in (it.get('key_params_3') or []) if cards.clean(x)][:3]
        if not key3_list and dims:
            key3_list = [(('%s：%s' % (k, v)) if k and k != '核心参数' else v) for k, v in dims[:3]]

        md_lines.append('#### %d. %s · **%s**' % (idx, title, price_str))
        if hit_tags:
            md_lines.append('- 命中条件：%s' % ' · '.join((t if t.startswith('✓') else ('✓ ' + t)) for t in hit_tags))
        for k, v in dims:
            md_lines.append(('- %s：%s' % (k, v)) if k else ('- %s' % v))
        if same_cmps:
            md_lines.append('- 同规格比价：%s' % ' ｜ '.join(cards._format_price_sample_p3(s) for s in same_cmps[:3]))
        if reason or caveat:
            md_lines.append('- 综合推荐：%s%s' % (reason, ('；注意：' + caveat) if caveat else ''))
        md_lines.append('')

        col_cls = 'fcard-cmp-col is-primary-static' if is_primary else 'fcard-cmp-col'
        rank_txt = '#%d 首选' % idx if is_primary else '#%d 备选' % idx
        match_badge = (
            '<span class="fcard-match">匹配 %d%%</span>' % max(0, min(100, int(round(match_pct))))
        ) if isinstance(match_pct, (int, float)) and not isinstance(match_pct, bool) else ''
        img_box = ''
        if images_allowed and thumb:
            img_src = _inline_img_src(thumb, budget)
            if img_src:
                img_box = '<div class="fcard-cmp-col-img"><img src="%s" alt="%s"></div>' % (
                    html.escape(img_src, quote=True), html.escape(title, quote=True)
                )

        unit_span = ('<span class="fcard-unit">%s</span>' % html.escape(unit_price)) if unit_price else ''
        kv_blocks = []
        has_rich = bool(hit_tags or same_cmps or reason or caveat)
        if hit_tags:
            tags_str = ' · '.join((t if t.startswith('✓') else ('✓ ' + t)) for t in hit_tags)
            kv_blocks.append('<div class="fcard-cmp-kv"><b>命中条件打勾</b>%s</div>' % html.escape(tags_str))
        if has_rich and key3_list:
            kv_blocks.append('<div class="fcard-cmp-kv"><b>3 条核心参数</b>%s</div>' % html.escape(' / '.join(key3_list[:3])))
        elif not has_rich:
            for k, v in dims:
                kv_blocks.append('<div class="fcard-cmp-kv"><b>%s</b>%s</div>' % (html.escape(k or '参数'), html.escape(v)))
        if same_cmps:
            cmp_lines_h = '<br>'.join(
                '%s ¥%s%s' % (
                    html.escape(s['platform_name']),
                    html.escape(s['comparison_price']),
                    ('（省%s%%）' % html.escape(str(s['saving_rate']).rstrip('%'))) if s.get('saving_rate') else (
                        ('（省¥%s）' % html.escape(s['saving_amount'])) if s.get('saving_amount') else ''
                    ),
                )
                for s in same_cmps[:3]
            )
            kv_blocks.append('<div class="fcard-cmp-kv"><b>多平台同规格比价</b>%s</div>' % cmp_lines_h)
        if reason or caveat:
            rc = (reason.rstrip('。；;') + '；注意：' + caveat) if (reason and caveat) else (reason or ('注意：' + caveat))
            kv_blocks.append('<div class="fcard-cmp-kv"><b>综合推荐与注意</b>%s</div>' % html.escape(rc))

        cta_div = (
            '<div style="margin-top:auto;padding-top:6px"><a class="fcard-go" style="width:100%%;justify-content:center" href="%s" target="_blank" rel="noopener noreferrer">查看商品 ›</a></div>'
            % html.escape(url, quote=True)
        ) if url else ''
        cols_html.append(
            '<article class="%s">'
            '<div class="fcard-top-row"><span class="fcard-rank">%s</span>%s</div>'
            '%s'
            '<p class="fcard-t" style="font-size:13px">%s</p>'
            '<div class="fcard-price-row"><span class="fcard-price">%s</span>%s</div>'
            '%s%s</article>'
            % (col_cls, html.escape(rank_txt), match_badge, img_box, html.escape(title), html.escape(price_str), unit_span, ''.join(kv_blocks), cta_div)
        )
    md_out = '\n'.join(md_lines).rstrip() + '\n'
    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', len(valid), md_out, ''
    fragment = (
        FCARD_P3_CSS
        + ('<div class="fcard-root"><div class="fcard-compare-grid">%s</div>' % ''.join(cols_html))
        + '<div class="fcard-footer-note">分载体横向对比：宽屏静态 HTML 并排对照，手机窄屏自动折为单列纵向；左侧聊天 Markdown 始终保持极简 3 行单列分段。</div></div>'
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
    facts = [cards.clean(x) for x in (model.get('facts') or []) if cards.clean(x)][:12]
    depuffs = [
        (cards.clean(d.get('claim')), cards.clean(d.get('reality')))
        for d in (model.get('depuffs') or [])
        if isinstance(d, dict) and cards.clean(d.get('claim')) and cards.clean(d.get('reality'))
    ][:8]
    confirmed_ver = cards.clean(model.get('confirmed_version'))
    price_summary = cards.clean(model.get('price_summary'))
    thumb = _safe_https(model.get('thumbnail'))
    ana_url = _product_h5_url(model) if in_stock else ''
    caveat = cards.clean(model.get('caveat'))
    citations = cards._normalize_citations(model.get('citations'))

    md_lines = ['### %s · %s' % (mode, title), '']
    if confirmed_ver:
        md_lines.append('**核验版本**：%s' % confirmed_ver)
        md_lines.append('')
    md_lines.extend([summary, ''])
    if facts:
        md_lines.append('**一、客观事实核验：**')
        for f in facts:
            md_lines.append('- %s' % f)
        md_lines.append('')
    if depuffs:
        md_lines.append('**二、宣传话术去水分对照：**')
        for cl, rl in depuffs:
            md_lines.append('- 宣称「%s」→ 实据：%s' % (cl, rl))
        md_lines.append('')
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

    images_allowed = (host_profile or {}).get('images') != 'none'
    ps_span = ('<br><span>%s</span>' % html.escape(price_summary)) if price_summary else ''
    go_btn = (
        '<a class="fcard-go" href="%s" target="_blank" rel="noopener noreferrer">查看商品 ›</a>'
        % html.escape(ana_url, quote=True)
    ) if ana_url else ''
    banner = (
        '<div class="fcard-bridge-banner is-instock"><div><strong>✓ 筛电在售现货 · 已双向衔接比价与直购</strong>%s</div>%s</div>' % (ps_span, go_btn)
        if in_stock else
        '<div class="fcard-bridge-banner is-offsite"><div><strong>站外/未上架商品 · 已启用「商品分析 + 全网口碑调研」</strong>%s</div></div>' % ps_span
    )
    ver_pill = ('<span class="fcard-ver-pill">%s</span>' % html.escape(confirmed_ver)) if confirmed_ver else ''
    ana_img_src = _inline_img_src(thumb, budget) if (images_allowed and thumb) else ''
    if ana_img_src:
        head_html = (
            '<div class="fcard-ana-head">'
            '<div class="fcard-ana-thumb"><img src="%s" alt="%s"></div>'
            '<div style="min-width:0;flex:1">'
            '<div class="fcard-top-row"><span class="fcard-rank">%s</span><span class="fcard-match">事实 · 口碑 · 去水分三分离</span></div>'
            '<h3 class="fcard-detail-title">%s</h3>%s</div></div>'
            % (html.escape(ana_img_src, quote=True), html.escape(title, quote=True), html.escape(mode), html.escape(title), ver_pill)
        )
    else:
        head_html = (
            '<div class="fcard-top-row"><span class="fcard-rank">%s</span><span class="fcard-match">事实 · 口碑 · 去水分三分离</span></div>'
            '<h3 class="fcard-detail-title">%s</h3>%s' % (html.escape(mode), html.escape(title), ver_pill)
        )
    facts_html = ''
    if facts:
        f_lis = ''.join('<li>%s</li>' % _escape_with_cite_html(f) for f in facts)
        facts_html = (
            '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>一、客观事实核验（成分/营养与适用标准）</h4><span>同款同版本资料</span></div>'
            '<ul class="fcard-ref-list" style="list-style:disc">%s</ul></section>' % f_lis
        )
    depuff_sec = ''
    if depuffs:
        d_items = ''.join(
            '<div class="fcard-depuff-item"><span class="fcard-depuff-claim">%s</span>'
            '<div><strong>去水分实据：</strong>%s</div></div>'
            % (html.escape(cl), _escape_with_cite_html(rl))
            for cl, rl in depuffs
        )
        depuff_sec = (
            '<section class="fcard-sec is-depuff-sec"><div class="fcard-sec-hd"><h4>二、宣传话术去水分对照（宣称 vs 实据边界）</h4><span>拆解夸大营销词</span></div>'
            '%s</section>' % d_items
        )
    pc_html = ''
    if pros or cons:
        boxes = []
        if pros:
            pro_lis = '<br>'.join('• ' + _escape_with_cite_html(p) for p in pros)
            boxes.append('<div class="fcard-pc-box pro"><strong style="color:var(--fcard-ok)">✓ 高频正向核实：</strong><br>%s</div>' % pro_lis)
        if cons:
            con_lis = '<br>'.join('• ' + _escape_with_cite_html(c) for c in cons)
            boxes.append('<div class="fcard-pc-box con"><strong style="color:var(--fcard-amber)">! 局限与慎用：</strong><br>%s</div>' % con_lis)
        sec_title = '全网口碑调研汇总' if model.get('has_reviews') else '核心优势与局限对照'
        grid_style = ' style="grid-template-columns:1fr"' if len(boxes) == 1 else ''
        pc_html = (
            '<section class="fcard-sec"><div class="fcard-sec-hd"><h4>%s</h4><span>正负向集中点兼顾</span></div>'
            '<div class="fcard-pros-cons"%s>%s</div></section>' % (sec_title, grid_style, ''.join(boxes))
        )
    caveat_html = (
        '<section class="fcard-sec is-depuff-sec"><div class="fcard-sec-hd"><h4>重要提醒与边界</h4></div>'
        '<div style="font-size:12px;line-height:1.55">%s</div></section>' % _escape_with_cite_html(caveat)
    ) if caveat else ''
    fragment = (
        FCARD_P3_CSS
        + '<div class="fcard-root"><article class="fcard-analysis-card">'
        + banner + head_html
        + '<div class="fcard-reason-box"><span class="fcard-reason-label">核验结论</span><span class="fcard-r">%s</span></div>' % _escape_with_cite_html(summary)
        + facts_html + depuff_sec + pc_html + caveat_html + render_citations_html(citations)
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
