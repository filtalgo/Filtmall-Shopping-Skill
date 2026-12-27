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
import time
import cards
import card_alerts
import card_kit
import card_facts
import card_study
import card_views
import chat_brief
import citations
import commerce_ui
import outside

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

# 欢迎卡上的例子：一句可以直接发的话，和它能帮到什么
WELCOME_TRIES = (
    ('推荐 100 元以内的补水面膜', '说清预算和用途，挑得更准'),
    ('我想买配料干净的原切牛肉干', '配料、营养和产地都会核对'),
    ('250 元以内，能装 14 寸电脑、轻于 800 克的通勤包', '尺寸、重量这些硬条件逐项对'),
    ('这款护肤品的成分和口碑靠不靠谱', '筛电没有卖的也能查'),
)


def _safe_https(url):
    return cards.comparison_source(url or '')


OWN_IMAGES = ('.aliyuncs.com', 'filtalgo.com')


def _inline_img_src(url, budget=None, size='large'):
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
            got = cards.thumbnail_data(clean_url, min(2.5, rem), size)
            if got:
                data, mime = got
                return 'data:%s;base64,%s' % (mime, base64.b64encode(data).decode('ascii'))
        except Exception:
            pass
    # 别的网站的图常常不让外面引用，打开是个破图标；没取到就不放图
    return clean_url if (cards.urllib.parse.urlsplit(clean_url).hostname or '').endswith(OWN_IMAGES) else ''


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

def render_citations_md(rows):
    normalized = cards._normalize_citations(rows)
    if not normalized:
        return ''
    normalized.sort(key=lambda c: c['index'])
    lines = ['---', '**出处：**']
    for item in normalized:
        label = CITE_KIND_LABELS.get(item['kind'], '公开资料')
        note = ('（%s）' % item['note']) if item.get('note') else ''
        url = _safe_https(item.get('url'))
        link = (' · [看原文](%s)' % url.replace('(', '%28').replace(')', '%29')) if url else ''
        lines.append('%d. **【%s】**%s%s%s' % (item['index'], label, item['title'], note, link))
    return '\n'.join(lines) + '\n'


def _safe_citations(rows):
    return [{**item, 'url': _safe_https(item.get('url'))} for item in rows]


# ==================== A0 开箱欢迎卡 ====================

def build_welcome_model():
    return {
        'headline': '想买什么，直接说。',
        'intro': '能挑东西、比价、查成分，也能下单，先看看不用登录。',
        'tries': list(WELCOME_TRIES),
    }


def render_welcome_markdown(model=None):
    data = model or build_welcome_model()
    lines = [chat_brief.ABLE + chat_brief.KINDS, '', '可以这样问：', '', *('- %s' % say for say, _ in data['tries'])]
    return '\n'.join(lines) + '\n'


def render_welcome_html(model=None, fmt='html'):
    data = model or build_welcome_model()
    fragment = card_views.welcome(data['headline'], data['intro'], data['tries'])
    return commerce_ui.html_page(fragment, '筛电') if fmt == 'html' else fragment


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
    model, cited = citations.align(model, cards._normalize_citations)
    title = cards.clean(model.get('title'))
    trust = cards._normalize_trust(model.get('trust')) or {}
    sg = trust.get('service_guarantees') or {}
    alerts = card_alerts.of(model)
    samples = cards._normalize_price_samples(model.get('price_samples'), cards.money(model.get('price') or model.get('price_amount')))
    brand = cards._normalize_brand_profile(model.get('brand'))
    evidences = cards._normalize_regulatory_evidence(model.get('regulatory_evidence'))
    reviews = _normalize_detail_reviews(model.get('reviews'))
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
    if alerts:
        md_lines += ['- **先看清**：%s' % '；'.join(alerts), '']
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
    cite_md = render_citations_md(cited)
    if cite_md:
        md_lines.append(cite_md.strip())
    md_out = '\n'.join(md_lines).rstrip() + '\n'

    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', 1, md_out, ''

    # 静态 HTML：这里只整理数据，样子在 card_views.detail
    images_allowed = (host_profile or {}).get('images') != 'none'
    price_val = cards.money(model.get('price') or model.get('price_amount'))
    spec_val = cards.clean(model.get('spec') or model.get('spec_summary'))
    match_pct = model.get('match_percent')
    thumb = _safe_https(model.get('thumbnail'))
    skus = []
    for s in (model.get('skus') if isinstance(model.get('skus'), list) else [])[:10]:
        s_spec = cards.clean(s.get('spec') or s.get('spec_summary')) if isinstance(s, dict) else ''
        if s_spec:
            s_price = cards.money(s.get('price') or s.get('price_amount'))
            is_out = s.get('availability') == 'out_of_stock' or bool(s.get('disabled'))
            skus.append({'text': '%s%s%s' % (s_spec, ('  ¥' + s_price) if s_price else '', '  缺货' if is_out else ''),
                         'now': bool(s.get('current') or s.get('is_current')) and not is_out, 'out': is_out})
    groups = []
    for g in (model.get('param_groups') if isinstance(model.get('param_groups'), list) else [])[:8]:
        if not isinstance(g, dict):
            continue
        g_items = [(cards.clean(p.get('label')), cards.clean(p.get('value'))) for p in (g.get('items') or []) if isinstance(p, dict)]
        g_items = [(k, v) for k, v in g_items if k and v]
        if g_items:
            groups.append((cards.clean(g.get('group') or g.get('title')) or '参数', g_items))
    store_rows = [('店铺', store_name)]
    if lic_text:
        store_rows.append(('执照', lic_text))
    if auths:
        store_rows.append(('品牌授权', '、'.join(auths[:6]) + ('' if any(name.split('（')[0] in title for name in auths) else '（与商品品牌不一致）')))
    store_rows += [('退货', ret_text), ('发货', ship_text)]
    if freight_text:
        store_rows.append(('退货运费', freight_text))
    # 参数里若已有一组讲售后，就并到“谁在卖，怎么退”，不讲两遍
    service_rows = [row for name, rows in groups if '售后' in name or '保障' in name for row in rows]
    if service_rows:
        groups = [(name, rows) for name, rows in groups if '售后' not in name and '保障' not in name]
        store_rows = store_rows[:2 if lic_text else 1] + [row for row in service_rows if '营业执照' not in row[0]]
    raw_trust = model.get('trust') if isinstance(model.get('trust'), dict) else {}
    fragment = card_views.detail({
        'title': (title + ' ' + spec_val) if (spec_val and spec_val != '默认' and spec_val not in title) else title,
        'url': _product_h5_url(model),
        'image': _inline_img_src(thumb, budget) if images_allowed and thumb else '',
        'price': price_val,
        'origin_price': cards.money(model.get('origin_price') or model.get('original_price_amount')),
        'unit_price': cards.clean(model.get('unit_price')) or cards._infer_unit_price(price_val, spec_val),
        'match': max(0, min(100, int(round(match_pct)))) if isinstance(match_pct, (int, float)) and not isinstance(match_pct, bool) else None,
        'good': [cards.clean(t) for t in (model.get('hit_tags') or []) if cards.clean(t)][:6],
        'stock': cards.AVAILABILITY.get(cards.clean(model.get('availability'))) or '',
        'reason': cards.clean(model.get('reason') or model.get('recommendation_reason')),
        'caveat': cards.clean(model.get('caveat')),
        'alerts': alerts,
        'depuff': cards.clean(model.get('depuff_line') or model.get('depuff_summary')),
        'samples': samples,
        # 只有一个规格就不用再列一遍
        'skus': skus if len(skus) > 1 else [],
        'now': skus[0]['text'].split('  ¥')[0] if len(skus) == 1 and skus[0]['text'].split('  ¥')[0] not in (title, '默认') and skus[0]['text'].split('  ¥')[0] not in title else '',
        'params': groups or ([('', full_params)] if full_params else []),
        'reviews': reviews,
        'store': store_rows,
        'service_url': _safe_https(model.get('customer_service_url') or model.get('im_url')
                                   or raw_trust.get('customer_service_url') or raw_trust.get('im_url')),
        'brand': brand,
        'evidence': [{'publisher': ev['publisher'], 'summary': ev['summary'], 'url': _safe_https(ev.get('public_url'))} for ev in evidences],
        'citations': _safe_citations(cited),
    })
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
    views = []
    for idx, it in enumerate(valid, 1):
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
        samples = cards._normalize_price_samples(it.get('price_samples'), price)
        same_cmps = [s for s in samples if s.get('same_spec') and not card_kit.old(s)]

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

        # 大价格已经写了价钱，参数里就不再留“价格”这一行
        facts = [(k, v) for k, v in dims if k and k != '价格']
        if not facts:
            facts = [tuple(x.split('：', 1)) for x in key3_list if '：' in x]
        views.append({
            'title': title, 'price': price, 'unit_price': unit_price, 'url': url,
            'image': _inline_img_src(thumb, budget) if images_allowed and thumb and fmt != 'md' else '',
            'match': max(0, min(100, int(round(match_pct)))) if isinstance(match_pct, (int, float)) and not isinstance(match_pct, bool) else None,
            'good': hit_tags or [v for k, v in dims if not k] or [x for x in key3_list if '：' not in x],
            'facts': facts, 'samples': samples, 'reason': reason, 'caveat': caveat,
        })
    md_out = '\n'.join(md_lines).rstrip() + '\n'
    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', len(valid), md_out, ''
    fragment = card_views.compare(views)
    html_out = commerce_ui.html_page(fragment, '商品对比') if fmt == 'html' else fragment
    return 'completed', len(valid), md_out, html_out


# ==================== A4/A5 在售与站外去水分分析 / 口碑调研卡 ====================

def render_analysis(model, fmt='md', host_profile=None, budget=None):
    if not isinstance(model, dict):
        return 'completed', 0, '', ''
    if 'summary' not in model and any(k in model for k in ('product', 'feedback', 'knowledge')):
        prod = model.get('product') if isinstance(model.get('product'), dict) else {}
        title = cards.clean(prod.get('title') or prod.get('goodsName')) or '商品深度调研'
        degraded = bool(model.get('partialDegraded'))
        summary = '已完成商品公开信息与口碑调研整理。' + ('（部分来源本次未查到，结论仅依据已核实的资料）' if degraded else '')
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
    if not title or not cards.clean(model.get('summary')):
        return 'completed', 0, '', ''
    model, cited = citations.align(model, cards._normalize_citations)
    summary = cards.clean(model.get('summary'))
    in_stock = model.get('mode') == 'in_stock'
    mode = '商品分析'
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
    offer = model.get('_offer') if isinstance(model.get('_offer'), dict) else {}  # 用户从站外候选里认准的那一个
    basis = ' '.join([price_summary, *facts]) if in_stock else ''  # 站外的价格各家不同，没有可比的
    if not card_facts.COMPARED.search(basis):  # 没有同规格的价格可比，就不评价贵还是便宜
        pros, cons = ([text for text in (card_facts.unpriced(one) for one in rows) if text] for rows in (pros, cons))
        depuffs = [(claim, card_facts.unpriced(real)) for claim, real in depuffs if card_facts.unpriced(real)]
        summary, caveat = card_facts.unpriced(summary) or summary, card_facts.unpriced(caveat)

    md_lines = ['### %s · %s' % (mode, title), '']
    if confirmed_ver:
        md_lines.append('**查的是哪一款**：%s' % confirmed_ver)
        md_lines.append('')
    md_lines.extend([summary, ''])
    if facts:
        md_lines.append('**查到的事实：**')
        for f in facts:
            md_lines.append('- %s' % f)
        md_lines.append('')
    if depuffs:
        md_lines.append('**宣传说法有没有依据：**')
        for cl, rl in depuffs:
            md_lines.append('- 宣传说「%s」，查到的是：%s' % (cl, rl))
        md_lines.append('')
    if pros:
        md_lines.append('**好处：**')
        for p in pros:
            md_lines.append('- %s' % p)
        md_lines.append('')
    if cons:
        md_lines.append('**不足：**')
        for c in cons:
            md_lines.append('- %s' % c)
        md_lines.append('')
    if caveat:
        md_lines.append('> **注意**：%s' % caveat)
        md_lines.append('')
    cite_md = render_citations_md(cited)
    if cite_md:
        md_lines.append(cite_md.strip())
    md_out = '\n'.join(md_lines).rstrip() + '\n'

    if (host_profile or {}).get('cards') == 'none' or fmt == 'md':
        return 'completed', 1, md_out, ''

    images_allowed = (host_profile or {}).get('images') != 'none'
    fragment = card_views.analysis({
        'title': title, 'in_stock': in_stock, 'url': ana_url, 'answer': model.get('_answer') or '',
        'image': (_inline_img_src(thumb, budget) if thumb else '') or (outside.with_pictures([offer])[0]['image'] if offer.get('image') else '') if images_allowed else '',
        'offer': offer,
        'price': cards.money(model.get('price') or model.get('price_amount')), 'version': confirmed_ver, 'price_summary': price_summary, 'summary': summary,
        'facts': facts, 'depuffs': depuffs, 'pros': pros, 'cons': cons, 'caveat': caveat,
        'has_reviews': bool(model.get('has_reviews')), 'citations': _safe_citations(cited),
    })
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


def brief_items(kind, model):
    """聊天短正文里要列的商品：对比列全部，详情列这一款，分析只在有卖时列。"""
    rows = (model.get('items') or [])[:3] if kind == 'compare' else [model] if kind == 'detail' or model.get('mode') == 'in_stock' else []
    def one(row):
        returns = _return_status_text(((row.get('trust') or {}).get('service_guarantees') or {}).get('return_status'))
        no_return = returns.startswith('不支持')
        return {'title': cards.clean(row.get('title')), 'reason': cards.clean(row.get('reason') or row.get('recommendation_reason')),
                'must': ([returns] if no_return else []) + card_alerts.of(row),
                'caveat': card_alerts.left(cards.clean(row.get('caveat')), no_return),
                'hit_tags': [cards.clean(tag) for tag in row.get('hit_tags') or [] if cards.clean(tag)]}
    return [one(row) for row in rows if isinstance(row, dict) and cards.clean(row.get('title'))]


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
        cards.inline_images(items, 5, budget, large=True)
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


def build_card_state(kind, model, host_profile=None, budget=None):
    """Build structured single-card SPA state payload for welcome/detail/compare/analysis."""
    images_allowed = (host_profile or {}).get('images') != 'none'
    if kind == 'welcome':
        data = model or build_welcome_model()
        return card_views.welcome_state(data.get('headline'), data.get('intro'), data.get('tries'))
    if kind == 'detail':
        if not isinstance(model, dict) or not cards.clean(model.get('title')):
            return None
        model, cited = citations.align(model, cards._normalize_citations)
        title = cards.clean(model.get('title'))
        price_val = cards.money(model.get('price') or model.get('price_amount'))
        spec_val = cards.clean(model.get('spec') or model.get('spec_summary'))
        thumb = _safe_https(model.get('thumbnail'))
        full_params = [
            (cards.clean(p.get('label')), cards.clean(p.get('value')))
            for p in (model.get('full_params') or [])
            if isinstance(p, dict) and cards.clean(p.get('label')) and cards.clean(p.get('value'))
        ][:100]
        groups = []
        for g in (model.get('param_groups') if isinstance(model.get('param_groups'), list) else [])[:8]:
            if not isinstance(g, dict):
                continue
            g_items = [(cards.clean(p.get('label')), cards.clean(p.get('value'))) for p in (g.get('items') or []) if isinstance(p, dict)]
            g_items = [(k, v) for k, v in g_items if k and v]
            if g_items:
                groups.append((cards.clean(g.get('group') or g.get('title')) or '参数', g_items))
        skus = []
        for s in (model.get('skus') if isinstance(model.get('skus'), list) else [])[:10]:
            s_spec = cards.clean(s.get('spec') or s.get('spec_summary')) if isinstance(s, dict) else ''
            if s_spec:
                s_price = cards.money(s.get('price') or s.get('price_amount'))
                is_out = s.get('availability') == 'out_of_stock' or bool(s.get('disabled'))
                skus.append({
                    'sku_id': cards.clean(s.get('sku_id') or s.get('skuId')),
                    'spec': s_spec,
                    'price': s_price or '',
                    'quantity': 0 if is_out else s.get('quantity'),
                    'text': '%s%s%s' % (s_spec, ('  ¥' + s_price) if s_price else '', '  缺货' if is_out else ''),
                    'now': bool(s.get('current') or s.get('is_current')) and not is_out,
                    'out': is_out,
                })
        raw_trust = model.get('trust') if isinstance(model.get('trust'), dict) else {}
        view = {
            'goods_id': cards.clean(model.get('goods_id') or model.get('goodsId')),
            'sku_id': cards.clean(model.get('sku_id') or model.get('skuId')),
            'title': (title + ' ' + spec_val) if (spec_val and spec_val != '默认' and spec_val not in title) else title,
            'url': _product_h5_url(model),
            'image': _inline_img_src(thumb, budget) if images_allowed and thumb else '',
            'price': price_val,
            'origin_price': cards.money(model.get('origin_price') or model.get('original_price_amount')),
            'unit_price': cards.clean(model.get('unit_price')) or cards._infer_unit_price(price_val, spec_val),
            'good': [cards.clean(t) for t in (model.get('hit_tags') or []) if cards.clean(t)][:6],
            'stock': cards.AVAILABILITY.get(cards.clean(model.get('availability'))) or '',
            'caveat': cards.clean(model.get('caveat')),
            'alerts': card_alerts.of(model),
            'samples': cards._normalize_price_samples(model.get('price_samples'), price_val),
            'skus': skus if len(skus) > 1 else [],
            'now': spec_val if spec_val and spec_val != '默认' else '',
            'params': groups or ([('', full_params)] if full_params else []),
            'service_url': _safe_https(model.get('customer_service_url') or model.get('im_url')
                                       or raw_trust.get('customer_service_url') or raw_trust.get('im_url')),
            'brand': cards._normalize_brand_profile(model.get('brand')) or {},
            'citations': _safe_citations(cited),
        }
        return card_study.detail_state(view)
    if kind == 'compare':
        items = (model.get('items') if isinstance(model, dict) else model) or []
        valid = [it for it in items if isinstance(it, dict) and cards.clean(it.get('title'))][:3]
        if len(valid) < 2:
            return None
        views = []
        for it in valid:
            title = cards.clean(it.get('title'))
            price = cards.money(it.get('price') or it.get('price_amount'))
            spec = cards.clean(it.get('spec') or it.get('spec_summary'))
            thumb = _safe_https(it.get('thumbnail'))
            dims = []
            for d in (it.get('dimensions') or [])[:12]:
                if isinstance(d, dict):
                    k, v = cards.clean(d.get('label') or d.get('name')), cards.clean(d.get('value') or d.get('text'))
                    if k and v:
                        dims.append((k, v))
                elif isinstance(d, str) and cards.clean(d):
                    dims.append(('', cards.clean(d)))
            key3_list = [cards.clean(x) for x in (it.get('key_params_3') or []) if cards.clean(x)][:3]
            facts = [(k, v) for k, v in dims if k and k != '价格'] or [tuple(x.split('：', 1)) for x in key3_list if '：' in x]
            views.append({
                'goods_id': cards.clean(it.get('goods_id') or it.get('goodsId')),
                'sku_id': cards.clean(it.get('sku_id') or it.get('skuId')),
                'title': title,
                'price': price,
                'unit_price': cards.clean(it.get('unit_price')) or cards._infer_unit_price(price, spec),
                'url': _product_h5_url(it),
                'image': _inline_img_src(thumb, budget) if images_allowed and thumb else '',
                'good': [cards.clean(t) for t in (it.get('hit_tags') or []) if cards.clean(t)][:6],
                'facts': facts,
                'samples': cards._normalize_price_samples(it.get('price_samples'), price),
                'reason': cards.clean(it.get('reason') or it.get('recommendation_reason')),
                'caveat': cards.clean(it.get('caveat')),
            })
        return card_views.compare_state(views)
    if kind == 'analysis':
        if not isinstance(model, dict):
            return None
        if 'summary' not in model and any(k in model for k in ('product', 'feedback', 'knowledge')):
            prod = model.get('product') if isinstance(model.get('product'), dict) else {}
            title = cards.clean(prod.get('title') or prod.get('goodsName')) or '商品深度调研'
            degraded = bool(model.get('partialDegraded'))
            summary = '已完成商品公开信息与口碑调研整理。' + ('（部分来源本次未查到，结论仅依据已核实的资料）' if degraded else '')
            model = {
                'mode': 'in_stock' if prod.get('goodsId') or prod.get('goods_id') else 'external',
                'title': title, 'summary': summary, 'pros': [], 'cons': [],
                'caveat': '外部评价仅提炼共性观点与适用建议，具体以实物包装为准。', 'citations': [],
            }
        title = cards.clean(model.get('title'))
        if not title or not cards.clean(model.get('summary')):
            return None
        model, cited = citations.align(model, cards._normalize_citations)
        summary = cards.clean(model.get('summary'))
        in_stock = model.get('mode') == 'in_stock'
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
        offer = model.get('_offer') if isinstance(model.get('_offer'), dict) else {}
        basis = ' '.join([price_summary, *facts]) if in_stock else ''
        if not card_facts.COMPARED.search(basis):
            pros, cons = ([text for text in (card_facts.unpriced(one) for one in rows) if text] for rows in (pros, cons))
            depuffs = [(claim, card_facts.unpriced(real)) for claim, real in depuffs if card_facts.unpriced(real)]
            summary, caveat = card_facts.unpriced(summary) or summary, card_facts.unpriced(caveat)
        view = {
            'goods_id': cards.clean(model.get('goods_id') or model.get('goodsId')),
            'sku_id': cards.clean(model.get('sku_id') or model.get('skuId')),
            'title': title, 'in_stock': in_stock, 'url': ana_url, 'answer': model.get('_answer') or '',
            'image': (_inline_img_src(thumb, budget) if thumb else '') or (outside.with_pictures([offer])[0]['image'] if offer.get('image') else '') if images_allowed else '',
            'offer': offer,
            'price': cards.money(model.get('price') or model.get('price_amount')),
            'version': confirmed_ver, 'price_summary': price_summary, 'summary': summary,
            'facts': facts, 'depuffs': depuffs, 'pros': pros, 'cons': cons, 'caveat': caveat,
            'citations': _safe_citations(cited),
        }
        return card_study.analysis_state(view)
    return None
