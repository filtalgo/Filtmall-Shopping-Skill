#!/usr/bin/env python3
"""把 filtalgo 的 product-card 资料块渲染成宿主界面友好的输出。

只读请求结算结果（result JSON），不修改会话状态。
默认只渲染当前答复确实引用的商品，避免把上轮卡片当成本轮推荐。
widget 模式将缩略图压缩后以内联 data URI 写入 HTML。
"""
import base64
import datetime
import html
import re
import time
import threading
import unicodedata
import urllib.request
import urllib.parse
import commerce_ui
import runtime_env


CARD_KIND_PREFIX = 'filtalgo.shopping.block:'
CARD_SCHEMAS = ('filtmall.product-card/v1', 'filtmall.product-card/v2')
LIST_SCHEMAS = ('filtmall.products/v1', 'filtmall.products/v2')
BUYER_MOBILE_ORIGIN = runtime_env.buyer_mobile_origin()
DEFAULT_URL_BASE = BUYER_MOBILE_ORIGIN + '/pages/goods/product/detail'
IMAGE_MAX_BYTES = 12 * 1024
IMAGE_MAX_SIDE = 160

AVAILABILITY = {
    'in_stock': '有货',
    'low_stock': '库存紧张',
    'out_of_stock': '缺货',
    'preorder': '预售',
    'unavailable': '不可售',
}


def unescape_markdown(text):
    """还原 Markdown 的标点转义，保留双反斜杠及非标点转义。"""
    return re.sub(r'\\\\|\\([!"#$%&\'()*+,\-./:;<=>?@\[\]^_`{|}~])',
                  lambda match: match.group(1) if match.group(1) else match.group(0), text)


def money(value):
    """18.8 -> 18.8 / 49 -> 49 / 49.00 -> 49"""
    if value is None or value == '':
        return None
    text = unescape_markdown(str(value)).strip()
    try:
        number = float(text)
    except ValueError:
        return text
    return str(int(number)) if number == int(number) else ('%.2f' % number).rstrip('0')


def clean(text):
    return re.sub(r'\s+', ' ', unescape_markdown(str(text or ''))).strip()


def strip_space(text):
    return re.sub(r'\s+', '', str(text or ''))


def normalize_dimensions(raw):
    out = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                name = clean(item.get('name') or item.get('label') or item.get('key'))
                value = clean(item.get('value') or item.get('text'))
                merged = value if (name == '核心参数' and value) else (name + ' ' + value).strip()
                if merged:
                    out.append(merged)
            elif isinstance(item, str) and item.strip():
                out.append(clean(item))
    return out[:6]


def _https_url(value):
    text = clean(value)
    return text if text.startswith('https://') and not any(ch.isspace() for ch in text) else None


def _normalize_match_percent(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return num if 0 <= num <= 100 else None


def _normalize_hit_tags(raw):
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        text = clean(item)
        if text and text not in out:
            out.append(text)
        if len(out) >= 6:
            break
    return out


def _parse_date_utc(value):
    text = clean(value)
    if not text:
        return None
    m_full = re.fullmatch(r'(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d{1,6})?(Z|[+-]\d{2}:\d{2})', text)
    if m_full:
        try:
            dt = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
            return dt.astimezone(datetime.timezone.utc)
        except ValueError:
            return None
    m_day = re.match(r'^(\d{4}-\d{2}-\d{2})(?:\s+(\d{2}:\d{2}(?::\d{2})?))?$', text)
    if m_day:
        try:
            dt = datetime.datetime.fromisoformat(m_day.group(0))
            return dt.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8))).astimezone(datetime.timezone.utc)
        except ValueError:
            return None
    return None


def _is_expired_price_sample(item):
    if not isinstance(item, dict):
        return True
    if item.get('expired') is True or item.get('is_expired') is True:
        return True
    status = clean(item.get('status') or item.get('source_status')).lower()
    if status in ('expired', 'invalid', 'disabled', 'stale', 'inactive'):
        return True
    now = datetime.datetime.now(datetime.timezone.utc)
    for key in ('valid_until', 'expires_at', 'expire_at'):
        dt = _parse_date_utc(item.get(key))
        if dt is not None:
            # 日期字符串（YYYY-MM-DD）按当天 23:59:59 结束判断，避免当天误伤。
            raw_val = clean(item.get(key))
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw_val):
                dt = dt + datetime.timedelta(hours=23, minutes=59, seconds=59)
            if dt < now:
                return True
    compared_dt = _parse_date_utc(item.get('compared_at') or item.get('collected_at'))
    if compared_dt is not None and (now - compared_dt).days > 90:
        return True
    return False


def _format_unit_price_compact(unit_price):
    text = clean(unit_price)
    if not text:
        return ''
    return re.sub(r'\s*/\s*', '/', text)


def _normalize_price_samples(raw):
    """白名单归一多平台比价样本；过滤过期样本；same_spec=false 强制置空 saving_amount/saving_rate 并补单位价。"""
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict) or _is_expired_price_sample(item):
            continue
        platform = clean(item.get('platform_name') or item.get('platform'))
        comp_price = money(item.get('comparison_price') if item.get('comparison_price') is not None else item.get('price'))
        if not platform or not comp_price:
            continue
        same_spec = item.get('same_spec') is not False
        ext_spec_text = clean(item.get('ext_spec_text')) or None
        unit_price = None
        if not same_spec:
            raw_unit = clean(item.get('unit_price')) or _infer_unit_price(comp_price, ext_spec_text)
            unit_price = _format_unit_price_compact(raw_unit) or None
        out.append({
            'platform_name': platform,
            'shop_name': clean(item.get('shop_name')) or None,
            'comparison_price': comp_price,
            'same_spec': same_spec,
            'ext_spec_text': ext_spec_text,
            'unit_price': unit_price,
            'saving_amount': money(item.get('saving_amount')) if same_spec else None,
            'saving_rate': money(item.get('saving_rate')) if same_spec else None,
            'compared_at': clean(item.get('compared_at') or item.get('collected_at')) or None,
            'source_url': _https_url(item.get('source_url')),
        })
        if len(out) >= 8:
            break
    return out


def _normalize_trust(raw):
    """严格白名单提取店铺信任与售后保障，物理剔除证件原号/银行账户/材料 URL 等敏感字段。"""
    if not isinstance(raw, dict):
        return None
    auths = []
    for entry in (raw.get('brand_auths') or raw.get('brand_authorizations') or []):
        if not isinstance(entry, dict):
            continue
        bname = clean(entry.get('brand_name'))
        status = clean(entry.get('status'))
        if bname and status in ('APPROVED', 'PENDING', 'REJECTED'):
            auths.append({'brand_name': bname, 'status': status})
    sg_raw = raw.get('service_guarantees') if isinstance(raw.get('service_guarantees'), dict) else None
    sg = None
    if sg_raw is not None:
        rstat = clean(sg_raw.get('return_status'))
        fins = clean(sg_raw.get('freight_insurance'))
        sg = {
            'return_status': rstat if rstat in ('SUPPORTED', 'NOT_APPLICABLE', 'UNKNOWN') else 'UNKNOWN',
            'return_policy': clean(sg_raw.get('return_policy')) or None,
            'freight_responsibility': clean(sg_raw.get('freight_responsibility')) or None,
            'freight_insurance': fins if fins in ('INCLUDED', 'NONE', 'UNKNOWN') else 'UNKNOWN',
            'shipping_promise': clean(sg_raw.get('shipping_promise')) or None,
        }
    return {
        'store_name': clean(raw.get('store_name')) or None,
        'merchant_name': clean(raw.get('merchant_name')) or None,
        'license_verified': bool(raw.get('license_verified')),
        'license_number_masked': clean(raw.get('license_number_masked')) or None,
        'brand_authorizations': auths,
        'service_guarantees': sg,
    }


def _normalize_certificate(raw):
    if not isinstance(raw, dict):
        return None
    ctype = clean(raw.get('type'))
    origin = clean(raw.get('origin'))
    return {
        'type': ctype if ctype in ('REGISTRATION', 'PRODUCTION_LICENSE', 'NONE') else 'NONE',
        'number': clean(raw.get('number')) or None,
        'origin': origin if origin in ('EVIDENCE', 'MERCHANT', 'UNKNOWN') else 'UNKNOWN',
    }


def _normalize_brand_profile(raw):
    if not isinstance(raw, dict):
        return None
    name = clean(raw.get('brand_name'))
    summary = clean(raw.get('summary')) or None
    quals = [clean(q) for q in (raw.get('qualifications') or []) if clean(q)][:10]
    try:
        cites = max(0, int(raw.get('citation_count') or 0))
    except (TypeError, ValueError):
        cites = 0
    if not name and not summary and not quals:
        return None
    return {
        'brand_name': name,
        'summary': summary,
        'qualifications': quals,
        'citation_count': cites,
    }


def _normalize_regulatory_evidence(raw):
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        stype = clean(item.get('source_type'))
        pub = clean(item.get('publisher'))
        summary = clean(item.get('summary'))
        if not pub or not summary:
            continue
        out.append({
            'source_type': stype if stype in ('REGULATORY', 'BRAND_OFFICIAL') else 'REGULATORY',
            'publisher': pub,
            'record_id': clean(item.get('record_id')) or None,
            'summary': summary,
            'collected_at': clean(item.get('collected_at')) or '',
            'public_url': _https_url(item.get('public_url')),
        })
        if len(out) >= 10:
            break
    return out


def _strip_ref_tokens(text):
    cleaned = clean(text)
    if not cleaned:
        return ''
    cleaned = re.sub(r'[（(]\s*\{[a-zA-Z]\d{1,3}\}\s*[）)]', '', cleaned)
    cleaned = re.sub(r'\{[a-zA-Z]\d{1,3}\}', '', cleaned)
    return re.sub(r'\s{2,}', ' ', cleaned).strip()


def _normalize_citations(raw):
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = _strip_ref_tokens(item.get('title'))
        if not title:
            continue
        try:
            idx = int(item.get('index') or (len(out) + 1))
        except (TypeError, ValueError):
            idx = len(out) + 1
        kind = clean(item.get('kind'))
        out.append({
            'index': max(1, idx),
            'kind': kind if kind in ('REGULATORY', 'PLATFORM_INTERNAL', 'PUBLIC_WEB', 'PUBLIC_REVIEW') else 'PUBLIC_WEB',
            'title': title,
            'note': _strip_ref_tokens(item.get('note')) or None,
            'url': _https_url(item.get('url')),
        })
        if len(out) >= 20:
            break
    return out


def has_p3_fields(card):
    """判断商品卡是否携带三期新增字段，用于自动切换极简 3 行 Markdown 渲染。"""
    if not isinstance(card, dict):
        return False
    return bool(
        card.get('match_percent') is not None
        or card.get('hit_tags')
        or card.get('caveat')
        or card.get('price_samples')
        or card.get('trust')
        or card.get('certificate')
        or card.get('brand_profile')
        or card.get('regulatory_evidence')
        or card.get('citations')
    )


def _infer_unit_price(price, spec):
    """根据真实价格与规格文本确定性折算单位价（仅在可精确解析 g/ml/片 时返回，禁估算）。"""
    if not price or not spec:
        return ''
    try:
        amount = float(price)
    except (TypeError, ValueError):
        return ''
    if amount <= 0:
        return ''
    m_piece = re.search(r'(\d+(?:\.\d+)?)\s*片', spec)
    if m_piece:
        cnt = float(m_piece.group(1))
        if cnt > 0:
            return '折合 ¥%.2f / 片' % (amount / cnt)
    m_g = re.search(r'(\d+(?:\.\d+)?)\s*(?:g|G|克)(?![a-zA-Z])', spec)
    if m_g:
        grams = float(m_g.group(1))
        if grams > 0:
            return '折合 ¥%.2f / 100g' % (amount * 100.0 / grams)
    m_ml = re.search(r'(\d+(?:\.\d+)?)\s*(?:ml|mL|ML|毫升)', spec)
    if m_ml:
        ml = float(m_ml.group(1))
        if ml > 0:
            return '折合 ¥%.2f / 100ml' % (amount * 100.0 / ml)
    return ''


def pick(doc, payload, product, schema, index):
    """把两种商品 schema 归一到同一结构；缺失字段留 None。"""
    price = product.get('price_amount')
    currency = product.get('currency') or 'CNY'
    advantage = payload.get('price_advantage') or {}
    brand = payload.get('brand_knowledge') or {}
    goods_id = str(product.get('goods_id') or '').strip() or None
    sku_id = str(product.get('sku_id') or '').strip() or None
    rank = product.get('rank') or payload.get('rank') or index
    brand_profile = _normalize_brand_profile(payload.get('brand'))
    spec_text = clean(product.get('spec_summary'))
    price_str = money(price)
    item = {
        'schema': schema,
        'document_id': doc.get('document_id'),
        'request_id': doc.get('request_id'),
        'revision': doc.get('revision'),
        'rank': rank,
        'title': clean(product.get('title')) or clean(payload.get('fallbackText')) or '未命名商品',
        'subtitle': clean(product.get('subtitle')),
        'price': price_str,
        'currency': currency,
        'origin_price': money(product.get('original_price_amount')),
        'spec': spec_text,
        'unit_price': clean(product.get('unit_price')) or _infer_unit_price(price_str, spec_text) or _infer_unit_price(price_str, clean(product.get('title'))),
        'dimensions': normalize_dimensions(payload.get('dimensions')),
        'thumbnail': clean(product.get('thumbnail')),
        'availability': product.get('availability'),
        'goods_id': goods_id,
        'sku_id': sku_id,
        'score': money(payload.get('score')),
        'overview': clean(payload.get('product_overview')),
        'reason': clean(payload.get('recommendation_reason')),
        'reason_source': 'block' if clean(payload.get('recommendation_reason')) else None,
        'brand': clean(brand.get('brand_name')) or (brand_profile['brand_name'] if brand_profile else ''),
        'brand_note': clean(brand.get('overview')) or (brand_profile['summary'] if brand_profile and brand_profile.get('summary') else ''),
        'advantage': {
            'platform': clean(advantage.get('platform_name')),
            'current': money(advantage.get('current_price')),
            'comparison': money(advantage.get('comparison_price')),
            'saving_amount': money(advantage.get('saving_amount')),
            'saving_rate': money(advantage.get('saving_rate')),
            'compared_at': clean(advantage.get('compared_at')),
            'source_url': clean(advantage.get('source_url')),
        } if (advantage and not _is_expired_price_sample(advantage)) else None,
        'verified_at': clean(product.get('verified_at')),
        'url': None,
        'match_percent': _normalize_match_percent(payload.get('match_percent')),
        'hit_tags': _normalize_hit_tags(payload.get('hit_tags')),
        'caveat': clean(payload.get('caveat')),
        'price_samples': _normalize_price_samples(payload.get('price_samples')),
        'trust': _normalize_trust(payload.get('trust')),
        'certificate': _normalize_certificate(payload.get('certificate')),
        'brand_profile': brand_profile,
        'regulatory_evidence': _normalize_regulatory_evidence(payload.get('regulatory_evidence')),
        'citations': _normalize_citations(payload.get('citations')),
    }
    return item


def collect(result, url_base):
    cards = []
    baseline = result.get('start_revision')
    has_baseline = type(baseline) is int and baseline >= 0
    request_id = result.get('request_id')
    has_request_id = isinstance(request_id, str) and bool(request_id)
    for doc in result.get('context_documents') or []:
        kind = str(doc.get('kind') or '')
        if not kind.startswith(CARD_KIND_PREFIX) or doc.get('deleted'):
            continue
        if has_baseline and (type(doc.get('revision')) is not int or doc['revision'] <= baseline):
            continue
        if has_request_id and doc.get('request_id') not in (None, request_id):
            continue
        block = (doc.get('value') or {}).get('block') or {}
        schema = clean(block.get('schema')) or kind[len(CARD_KIND_PREFIX):]
        payload = block.get('payload') or {}
        fallback_text = clean(block.get('fallbackText'))
        if schema in CARD_SCHEMAS:
            product = payload.get('product') or {}
            if product:
                cards.append(pick(doc, payload, product, schema, len(cards) + 1))
            elif fallback_text:
                cards.append({'schema': schema, 'rank': len(cards) + 1, 'title': fallback_text,
                              'price': None, 'currency': 'CNY', 'spec': '', 'thumbnail': '',
                              'overview': '', 'advantage': None, 'goods_id': None, 'sku_id': None,
                              'document_id': doc.get('document_id'), 'revision': doc.get('revision')})
        elif schema in LIST_SCHEMAS:
            for product in payload.get('products') or []:
                cards.append(pick(doc, payload, product, schema, len(cards) + 1))
    for card in cards:
        if card.get('goods_id'):
            params = {'goodsId': card['goods_id']}
            if card.get('sku_id'):
                params['skuId'] = card['sku_id']
            card['url'] = url_base + '?' + urllib.parse.urlencode(params)
    return cards


SECTION_START = re.compile(r'^\s*(?:#{1,6}\s+|\*\*\s*\d+\s*[.、)）]|[0-9]+[.、)）]\s*\S)')
REASON_MARK = re.compile(r'推荐理由[\s*:：]*(.*)')
ANALYSIS_MARK = re.compile(r'商品分析[\s*:：]*(.*)')
ITEM_NO = re.compile(r'^\s*(?:#{1,6}\s+)?(?:\*\*)?[0-9]+[.、)）]\s*')


def answer_sections(text):
    """按标题或编号切分答复正文，便于把每段文字归到对应商品。"""
    sections, current = [], []
    for line in text.splitlines():
        if SECTION_START.match(line) and current:
            sections.append('\n'.join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        sections.append('\n'.join(current))
    return sections


def match_section(section, card):
    if card.get('goods_id') and card['goods_id'] in section:
        return True
    if card.get('sku_id') and card['sku_id'] in section:
        return True
    title = strip_space(card.get('title'))
    return bool(title) and len(title) >= 4 and title in strip_space(section)


def section_number(section):
    first = section.splitlines()[0] if section else ''
    matched = ITEM_NO.match(first)
    return int(re.search(r'[0-9]+', matched.group(0)).group(0)) if matched else None


def match_rank(section, card):
    """新版正文以“1. 商品名”分段，序号与卡片 rank 对应。"""
    number = section_number(section)
    rank = card.get('rank')
    return isinstance(number, int) and isinstance(rank, int) and number == rank


def card_sections(sections, card):
    """优先按序号归属；正文没有序号时退回首行标题匹配，避免同一段落到多张卡。"""
    if any(section_number(section) is not None for section in sections):
        if card.get('rank') is not None:
            return [s for s in sections if match_rank(s, card)]
    return [s for s in sections if match_section(s.splitlines()[0] if s else '', card)]


def extract_marked(mark, section):
    matched = mark.search(section)
    if not matched:
        return ''
    kept = []
    for line in matched.group(1).splitlines():
        stripped = line.strip()
        if not stripped:
            if kept:
                break
            continue
        if stripped.startswith(('**', '[', '#', '!')) or REASON_MARK.match(stripped) or ANALYSIS_MARK.match(stripped):
            break
        kept.append(stripped)
    return clean(' '.join(kept))


def extract_reason(section):
    return extract_marked(REASON_MARK, section)


def extract_analysis(section):
    return extract_marked(ANALYSIS_MARK, section)


def attach_answer_reasons(cards, answer):
    """块内 recommendation_reason 为空时，从当前答复正文里按商品分段提取推荐理由。

    只搬用服务端本轮已经写出的文字，不生成、不外推；取不到就保持为空。
    """
    if not answer:
        return 0
    sections = answer_sections(answer)
    filled = 0
    for card in cards:
        if card.get('reason'):
            continue
        for section in card_sections(sections, card):
            reason = extract_reason(section)
            if reason:
                card['reason'] = reason
                card['reason_source'] = 'answer'
                filled += 1
                break
    return filled


def attach_answer_analysis(cards, answer):
    """正文“商品分析”段落同样只取自本轮答复，用于卡片里替代空的商品概述。"""
    if not answer:
        return 0
    sections = answer_sections(answer)
    filled = 0
    for card in cards:
        for section in card_sections(sections, card):
            analysis = extract_analysis(section)
            if analysis:
                card['analysis'] = analysis
                card['analysis_source'] = 'answer'
                filled += 1
                break
    return filled


EMPTY_RESULT_RE = re.compile(
    r'(?:未|没有|没)找到.*(?:商品|候选|匹配)|暂无.*(?:符合|可售|匹配).*(?:商品|候选)|(?<!\d)0\s*(?:款|件|个)(?:商品|候选)'
)


def referenced(card, text):
    """答复里是否明确引用该商品：商品 ID、SKU、标题或详情链接任一命中。"""
    if not text:
        return False
    flat = strip_space(text)
    if card.get('goods_id') and card['goods_id'] in text:
        return True
    if card.get('sku_id') and card['sku_id'] in text:
        return True
    if card.get('url') and card['url'] in text:
        return True
    title = strip_space(card.get('title'))
    if title and len(title) >= 4 and title in flat:
        return True
    return False


def select_for_answer(items, answer, all_cards=False):
    """按本轮答复筛选商品：有明确引用时仅保留被点名项；简短导语未逐一点名且非空结果回复时保留本轮推荐卡，不外泄未选候选列表。"""
    if all_cards or not answer or not answer.strip():
        return list(items)
    kept = [card for card in items if referenced(card, answer)]
    if kept:
        return kept
    if EMPTY_RESULT_RE.search(answer):
        return []
    return [card for card in items if card.get('schema') in CARD_SCHEMAS]


def markdown_image(card):
    """仅嵌入与 HTML 下载相同可信来源的商品图，不为 Markdown 发起下载。"""
    url = card.get('thumbnail') or ''
    try:
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme != 'https'
                or parsed.hostname != 'filtering-tech-product-data.oss-cn-beijing.aliyuncs.com'
                or parsed.username or parsed.password or parsed.port not in (None, 443)
                or any(ch.isspace() or ch in '<>\\' for ch in url)):
            return ''
    except ValueError:
        return ''
    alt = re.sub(r'([\\\[\]])', r'\\\1', card.get('title') or '商品图片')
    # 使用最简单的行内图片语法，避免部分宿主将尖括号目标识别为文件资源。
    # 括号百分号编码保持图片地址语义，防止提前闭合 Markdown 目标。
    image_url = url.replace('(', '%28').replace(')', '%29')
    return '![%s](%s)' % (alt, image_url)


def comparison_source(url):
    """比价来源只接受 https 外部链接，其余一律忽略；不做下载或改写。"""
    value = url.strip() if isinstance(url, str) else ''
    if not value or len(value) > 2048 or any(ch.isspace() or ch in '<>\\"' for ch in value):
        return ''
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return ''
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        return ''
    return value



def answer_covers_card(card, answer):
    """确定性检查名称、价格、规格、图片及文字链接，防止去重删掉必需展示项。"""
    if not answer or not card.get('url'):
        return False
    flat = strip_space(answer)
    title = strip_space(card.get('title'))
    if not title or title not in flat:
        return False
    if card['url'] not in answer:
        return False
    if card.get('price') and card['price'] not in answer:
        return False
    if card.get('spec') and card['spec'] != '默认' and strip_space(card['spec']) not in flat:
        return False
    image = markdown_image(card)
    image_urls = {card.get('thumbnail') or '', (card.get('thumbnail') or '').replace('(', '%28').replace(')', '%29')}
    if image and not re.search(r'!\[[^\n]*\]\(<?(?:' + '|'.join(re.escape(url) for url in image_urls) + r')>?\)', answer):
        return False
    if not image and '商品图片暂不可用' not in answer:
        return False
    if not re.search(r'(?<!!)\[[^\]\n]+\]\(<?' + re.escape(card['url']) + r'>?\)', answer):
        return False
    return True


def theme_vars(theme):
    return commerce_ui.theme_vars(theme, 'fcard', 'price')


def image_type(data, fallback):
    if data[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    return fallback


def image_dimensions(data):
    if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) >= 24 and data[12:16] == b'IHDR':
        return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    if data[:6] in (b'GIF87a', b'GIF89a') and len(data) >= 10:
        return int.from_bytes(data[6:8], 'little'), int.from_bytes(data[8:10], 'little')
    if data[:4] == b'RIFF' and data[8:16] == b'WEBPVP8X' and len(data) >= 30:
        return 1 + int.from_bytes(data[24:27], 'little'), 1 + int.from_bytes(data[27:30], 'little')
    if data[:2] == b'\xff\xd8':
        pos = 2
        while pos + 4 <= len(data):
            if data[pos] != 0xff: return None
            while pos < len(data) and data[pos] == 0xff: pos += 1
            if pos >= len(data): return None
            marker = data[pos]; pos += 1
            if marker in (0xd8, 0xd9, 0x01) or 0xd0 <= marker <= 0xd7: continue
            if pos + 2 > len(data): return None
            length = int.from_bytes(data[pos:pos+2], 'big')
            if length < 2 or pos + length > len(data): return None
            if marker in (0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf) and length >= 7:
                return int.from_bytes(data[pos+5:pos+7], 'big'), int.from_bytes(data[pos+3:pos+5], 'big')
            pos += length
    return None


def thumbnail_data(url, timeout):
    """通过商品图片源生成缩略图，并校验尺寸和大小。"""
    deadline = time.monotonic() + max(0, timeout)
    def valid(data, expected=None):
        kind = image_type(data, None)
        dimensions = image_dimensions(data)
        if not kind or (expected and kind != expected) or len(data) > IMAGE_MAX_BYTES or not dimensions or not all(0 < x <= IMAGE_MAX_SIDE for x in dimensions):
            return None
        return data, kind
    if url.startswith('data:'):
        try:
            prefix, encoded = url.split(',', 1)
            if prefix not in ('data:image/png;base64', 'data:image/jpeg;base64', 'data:image/gif;base64', 'data:image/webp;base64') or len(encoded) > ((IMAGE_MAX_BYTES + 2) // 3) * 4:
                return None
            data = base64.b64decode(encoded, validate=True)
            return valid(data, prefix[5:-7])
        except (ValueError, TypeError):
            return None
    try:
        parsed = urllib.parse.urlsplit(url)
        allowed = parsed.scheme == 'https' and parsed.hostname == 'filtering-tech-product-data.oss-cn-beijing.aliyuncs.com' and not parsed.username and not parsed.password and parsed.port in (None, 443)
    except ValueError:
        return None
    if not allowed:
        return None
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    if all(key == 'x-oss-process' for key, _ in params):
        urls = [urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path,
                'x-oss-process=image/resize,m_lfit,w_%d,h_%d/quality,q_%d/format,jpg' % (size, size, quality), ''))
                for size, quality in ((160, 65), (120, 50), (80, 35))]
    else:
        urls = [url]  # 保留签名及其他参数，不修改已有语义。
    opener = urllib.request.build_opener(NoRedirect())
    for candidate in urls:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            req = urllib.request.Request(candidate, headers={'User-Agent': 'filtalgo-render-cards/1'})
            with opener.open(req, timeout=remaining) as response:
                data = bytearray()
                while len(data) <= IMAGE_MAX_BYTES and time.monotonic() < deadline:
                    chunk = response.read1(min(4096, IMAGE_MAX_BYTES + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                if time.monotonic() >= deadline:
                    return None
                data = bytes(data)
            image = valid(data)
            if image:
                return image
        except (OSError, ValueError):
            continue
    return None


class ImageBudget:
    """One render turn shares a lazy-started deadline, URL cache and finite embedded byte budget."""
    def __init__(self, seconds=5, max_bytes=512 * 1024):
        self._seconds = seconds
        self.deadline = None
        self.remaining_bytes = max_bytes
        self.cache = {}

    def start(self):
        if self.deadline is None:
            self.deadline = time.monotonic() + self._seconds
        return self.deadline

    def exhausted(self):
        return self._seconds <= 0 or (self.deadline is not None and time.monotonic() >= self.deadline)


def inline_images(cards, timeout, budget=None):
    """将图片压缩并嵌入卡片，不创建图片文件。"""
    budget = budget or ImageBudget(timeout)
    for card in cards:
        thumb = card.get('thumbnail')
        if not thumb:
            continue
        if thumb not in budget.cache:
            deadline = budget.start()
            remaining = min(timeout, deadline - time.monotonic())
            image = None
            if remaining > 0 and budget.remaining_bytes > 0:
                box = {}
                def download(url=thumb, seconds=remaining, output=box):
                    try:
                        output['image'] = thumbnail_data(url, seconds)
                    except Exception:
                        output['image'] = None
                # urllib's socket timeout is per blocking read, not a wall-clock
                # deadline (DNS and slowly arriving bodies can exceed it).
                # Never hold the caller beyond the shared render deadline.
                worker = threading.Thread(target=download, daemon=True)
                worker.start()
                worker.join(max(0, min(remaining, deadline - time.monotonic())))
                if not worker.is_alive():
                    image = box.get('image')
            budget.cache[thumb] = ('data:%s;base64,%s' % (image[1], base64.b64encode(image[0]).decode('ascii'))) if image else ''
        embedded = budget.cache[thumb]
        if len(embedded) > budget.remaining_bytes:
            embedded = ''
        budget.remaining_bytes -= len(embedded)
        card['thumbnail'] = embedded


def render_widget(cards, meta, theme, images=True):
    style_vars = ';'.join('%s:%s' % (k, v) for k, v in theme_vars(theme).items())
    dark_rule = ''
    if theme == 'auto':
        dark_rule = (
            commerce_ui.dark_rule('.fcard-root', 'fcard', 'price')
            + '@media(prefers-color-scheme:dark){.fcard-root{'
            '--fcard-ok:#6EE7A8;--fcard-ok-bg:#162B20;'
            '--fcard-blue:#8BB8FF;--fcard-blue-bg:#17263B;'
            '--fcard-tag-bg:#2E2E2A;--fcard-tag-fg:#D5D3CA;'
            '--fcard-cmp-bg:#271E1E;--fcard-cmp-line:rgba(240,149,149,.26);'
            '--fcard-cmp-fg:#D8D5CD;--fcard-cmp-hd:#ECEBE6;--fcard-line-soft:rgba(255,255,255,.10);'
            '--fcard-btn-bg:#C94A4A;--fcard-btn-fg:#ffffff}}'
        )
    head_style = 'position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap'
    names = '、'.join(c['title'] for c in cards[:3])
    summary = '共 %d 件商品：%s%s' % (len(cards), names, '等' if len(cards) > 3 else '')
    css = (
        '<style>'
        '.fcard-root{%s;--fcard-ok:#1d6b43;--fcard-ok-bg:#eaf5ee;--fcard-blue:#1f5599;--fcard-blue-bg:#edf4ff;'
        '--fcard-tag-bg:#f4f3ee;--fcard-tag-fg:#3d3c37;--fcard-cmp-bg:#fffafa;--fcard-cmp-line:rgba(163,45,45,.22);'
        '--fcard-cmp-fg:#33322e;--fcard-cmp-hd:#494843;--fcard-line-soft:rgba(0,0,0,.07);'
        '--fcard-btn-bg:#A32D2D;--fcard-btn-fg:#ffffff;--commerce-card-radius:var(--border-radius-lg,12px);'
        'font-family:%s;color:var(--fcard-fg);display:flex;flex-direction:column;gap:11px;max-width:100%%;box-sizing:border-box}'
        '.fcard-root *{box-sizing:border-box}'
        '.fcard-root a{text-decoration:none;color:inherit}'
        '.fcard-card{display:flex;flex-direction:column;gap:9px;padding:13px;border-radius:var(--commerce-card-radius);'
        'border:.5px solid var(--fcard-line);background:var(--fcard-surface)}'
        '.fcard-card.is-primary-static{border:1.2px solid rgba(163,45,45,.5)}'
        '.fcard-main-row{display:flex;gap:13px;align-items:flex-start}'
        '.fcard-thumb{width:108px;height:108px;flex:0 0 108px;border-radius:9px;background:var(--fcard-surface2);'
        'border:.5px solid var(--fcard-line-soft);overflow:hidden;display:flex;align-items:center;justify-content:center;padding:4px}'
        '.fcard-thumb-na{font-size:11px;line-height:1.3;color:var(--fcard-muted);text-align:center}'
        '.fcard-body{min-width:0;flex:1 1 auto}'
        '.fcard-top-row{display:flex;align-items:center;gap:5px;margin-bottom:5px;flex-wrap:wrap}'
        '.fcard-rank{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-price-bg);color:var(--fcard-price);font-weight:600}'
        '.fcard-match{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-blue-bg);color:var(--fcard-blue);font-weight:600}'
        '.fcard-hit{font-size:11px;line-height:1;padding:3.5px 6px;border-radius:4px;background:var(--fcard-ok-bg);color:var(--fcard-ok);font-weight:600}'
        '.fcard-chip{font-size:11px;line-height:1;padding:4px 6px;border-radius:4px;background:var(--fcard-surface2);color:var(--fcard-muted)}'
        '.fcard-t{font-size:14px;line-height:1.42;font-weight:650;margin:0;word-break:break-word;overflow-wrap:anywhere}'
        '.fcard-price-row{display:flex;align-items:baseline;gap:6px;margin-top:5px;flex-wrap:wrap}'
        '.fcard-price{font-size:18px;font-weight:700;color:var(--fcard-price);font-variant-numeric:tabular-nums}'
        '.fcard-origin{font-size:12px;color:var(--fcard-muted);text-decoration:line-through}'
        '.fcard-unit{font-size:11.5px;color:var(--fcard-muted)}'
        '.fcard-key3{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px}'
        '.fcard-key3 span{font-size:11.5px;line-height:1.3;padding:3px 7px;border-radius:5px;background:var(--fcard-tag-bg);color:var(--fcard-tag-fg)}'
        '.fcard-reason-box{margin-top:2px;padding:7px 9px;border-radius:6px;background:var(--fcard-surface2)}'
        '.fcard-reason-label{font-size:11px;color:var(--fcard-price);margin-right:6px;white-space:nowrap;font-weight:600}'
        '.fcard-r{font-size:12px;line-height:1.55;color:var(--fcard-fg);word-break:break-word}'
        '.fcard-cmp-box{border:.5px solid var(--fcard-cmp-line);background:var(--fcard-cmp-bg);border-radius:8px;padding:7px 9px;display:flex;flex-direction:column;gap:4.5px}'
        '.fcard-cmp-box-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;font-size:11.5px;font-weight:600;color:var(--fcard-cmp-hd)}'
        '.fcard-cmp-line{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;font-size:11.8px;color:var(--fcard-cmp-fg);padding-top:3px;border-top:1px dashed var(--fcard-line-soft)}'
        '.fcard-cmp-line:first-of-type{border-top:0;padding-top:0}'
        '.fcard-save{font-size:11px;line-height:1;padding:3px 5.5px;border-radius:4px;background:var(--fcard-price-bg);color:var(--fcard-price);font-weight:650}'
        '.fcard-unit-cmp-tag{font-size:11px;line-height:1;padding:3px 5.5px;border-radius:4px;background:var(--fcard-tag-bg);color:var(--fcard-tag-fg);font-weight:600}'
        '.fcard-cmp-txt{font-size:11.5px;color:var(--fcard-muted)}'
        '.fcard-src-link{font-size:11.8px;color:var(--fcard-price);text-decoration:none;font-weight:500;white-space:nowrap}'
        '.fcard-src-link:hover{text-decoration:underline}'
        '.fcard-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;padding-top:2px}'
        '.fcard-noad{font-size:11px;color:var(--fcard-muted)}'
        '.fcard-go{display:inline-flex;align-items:center;padding:4.5px 10px;border-radius:6px;background:var(--fcard-btn-bg);color:var(--fcard-btn-fg) !important;font-size:12px;font-weight:600;white-space:nowrap}'
        '.fcard-footer-note{font-size:11.5px;color:var(--fcard-muted);padding:0 2px}'
        'details.fcard-more{font-size:11.5px;color:var(--fcard-muted)}'
        'details.fcard-more summary{cursor:pointer;color:var(--fcard-fg);font-weight:500}'
        '@media(max-width:400px){.fcard-main-row{gap:10px}.fcard-thumb{width:88px;height:88px;flex:0 0 88px}}'
        '%s</style>' % (style_vars, commerce_ui.FONT, dark_rule)
    )
    out = [css, '<div class="fcard-root">', '<h2 style="%s">%s</h2>' % (head_style, html.escape(summary))]
    articles = []
    for idx, card in enumerate(cards, 1):
        rank_num = card.get('rank') or idx
        is_primary = (idx == 1)
        url = card.get('url') or ''
        price = card.get('price')
        price_html = ('<span class="fcard-price">¥%s</span>' % html.escape(price)) if price else ''
        origin = card.get('origin_price')
        origin_html = ('<span class="fcard-origin">¥%s</span>' % html.escape(origin)) if origin else ''
        unit_html = ('<span class="fcard-unit">%s</span>' % html.escape(card['unit_price'])) if card.get('unit_price') else ''

        rank_label = '%s · 首选' % rank_num if is_primary else '%s · 备选' % rank_num
        rank_badge = '<span class="fcard-rank">%s</span>' % html.escape(rank_label)
        match_badge = ('<span class="fcard-match">匹配 %d%%</span>' % card['match_percent']) if card.get('match_percent') is not None else ''
        hit_badges = ''.join(
            '<span class="fcard-hit">%s</span>' % html.escape(t if t.startswith('✓') else ('✓ ' + t))
            for t in (card.get('hit_tags') or [])
        )
        availability = AVAILABILITY.get(card.get('availability') or '', '')
        avail_badge = ('<span class="fcard-chip">%s</span>' % html.escape(availability)) if availability else ''
        score_badge = ('<span class="fcard-chip">评分 %s</span>' % html.escape(card['score'])) if (card.get('score') and card.get('match_percent') is None) else ''

        title_full = card['title']
        if card.get('spec') and card['spec'] != '默认' and card['spec'] not in title_full:
            title_full = '%s · %s' % (title_full, card['spec'])
        title_p = '<p class="fcard-t">%s</p>' % html.escape(title_full)
        if url:
            title_p = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (html.escape(url, quote=True), title_p)

        key3 = []
        for d in (card.get('dimensions') or [])[:3]:
            key3.append(d)
        cert = card.get('certificate') or {}
        if cert.get('number') and len(key3) < 3:
            key3.append('备案：' + cert['number'])
        if card.get('brand') and len(key3) < 3:
            key3.append('品牌：' + card['brand'])
        key3_html = ('<div class="fcard-key3">%s</div>' % ''.join('<span>%s</span>' % html.escape(k) for k in key3[:3])) if key3 else ''

        thumb = card.get('thumbnail') if images else ''
        thumb_inner = (
            '<img src="%s" alt="" style="width:100%%;height:100%%;object-fit:contain;display:block">'
            % html.escape(thumb, quote=True)
        ) if thumb else '<span class="fcard-thumb-na">商品图片<br>暂不可用</span>'
        if url:
            thumb_html = '<a href="%s" target="_blank" rel="noopener noreferrer" class="fcard-thumb" title="打开原 H5 商品页">%s</a>' % (html.escape(url, quote=True), thumb_inner)
        else:
            thumb_html = '<div class="fcard-thumb">%s</div>' % thumb_inner

        # 宽幅「推荐与注意」区
        reason_text = card.get('reason') or card.get('analysis') or card.get('overview') or ''
        caveat_text = card.get('caveat') or ''
        combined_reason = reason_text
        if caveat_text:
            combined_reason = (combined_reason + ' · 注意：' + caveat_text) if combined_reason else ('注意：' + caveat_text)
        reason_html = (
            '<div class="fcard-reason-box"><span class="fcard-reason-label">推荐与注意</span>'
            '<span class="fcard-r">%s</span></div>' % html.escape(combined_reason)
        ) if combined_reason else ''

        # 独立浅红边框「多平台比价」框
        samples = list(card.get('price_samples') or [])
        if not samples:
            advantage = card.get('advantage') or {}
            if advantage.get('platform') and advantage.get('comparison'):
                samples = [{
                    'platform_name': advantage['platform'],
                    'comparison_price': advantage['comparison'],
                    'same_spec': True,
                    'saving_amount': advantage.get('saving_amount'),
                    'saving_rate': advantage.get('saving_rate'),
                    'compared_at': advantage.get('compared_at'),
                    'source_url': comparison_source(advantage.get('source_url')) or None,
                }]
        if samples:
            cmp_date = _short_date(samples[0].get('compared_at'))
            hd_left = ('多平台比价（%s 采集）' % cmp_date) if cmp_date else '多平台比价'
            cmp_rows = []
            for s in samples[:4]:
                src = comparison_source(s.get('source_url') or '')
                src_a = ('<a class="fcard-src-link" href="%s" target="_blank" rel="noopener noreferrer">来源 ↗</a>' % html.escape(src, quote=True)) if src else ''
                if s.get('same_spec', True):
                    save_txt = ''
                    if s.get('saving_amount') and s.get('saving_rate'):
                        save_txt = ' · <span class="fcard-save">省 ¥%s (%s%%)</span>' % (html.escape(str(s['saving_amount'])), html.escape(str(s['saving_rate'])))
                    elif s.get('saving_amount'):
                        save_txt = ' · <span class="fcard-save">省 ¥%s</span>' % html.escape(str(s['saving_amount']))
                    elif s.get('saving_rate'):
                        save_txt = ' · <span class="fcard-save">省 %s%%</span>' % html.escape(str(s['saving_rate']))
                    cmp_rows.append(
                        '<div class="fcard-cmp-line"><span><strong>%s</strong> ¥%s%s</span>%s</div>'
                        % (html.escape(s['platform_name']), html.escape(str(s['comparison_price'])), save_txt, src_a)
                    )
                else:
                    ext_spec = html.escape(s.get('ext_spec_text') or '异规格')
                    unit_part = (' · <span class="fcard-unit">%s</span>' % html.escape(s['unit_price'])) if s.get('unit_price') else ''
                    cmp_rows.append(
                        '<div class="fcard-cmp-line"><span><strong>%s</strong> %s ¥%s%s · '
                        '<span class="fcard-unit-cmp-tag">规格不同按单位价对比</span></span>%s</div>'
                        % (html.escape(s['platform_name']), ext_spec, html.escape(str(s['comparison_price'])), unit_part, src_a)
                    )
            cmp_html = (
                '<div class="fcard-cmp-box">'
                '<div class="fcard-cmp-box-hd"><span>%s</span><span>规格不同按单位价对比</span></div>'
                '%s</div>' % (html.escape(hd_left), ''.join(cmp_rows))
            )
        else:
            cmp_html = '<div class="fcard-cmp-txt">当前规格暂无已核实的同货源外部比价</div>'

        # PRD 3.3.5：完整品牌长介绍下沉至单品详情卡，首屏推荐卡不再渲染折叠品牌背景块
        details_html = ''

        # 底部信任脚注 + 红色实体「查看商品 ›」按钮
        trust = card.get('trust') or {}
        if trust.get('license_verified') and trust.get('license_number_masked'):
            noad_txt = '客观排序无竞价 · ✓ 营业执照已核验（%s）（详情与出处可对话展开）' % trust['license_number_masked']
        elif trust.get('store_name'):
            noad_txt = '客观排序无竞价 · 店铺：%s（详情与出处可对话展开）' % trust['store_name']
        else:
            noad_txt = '客观排序无竞价（详情与出处可对话展开）'
        go_btn = (
            '<a class="fcard-go" href="%s" target="_blank" rel="noopener noreferrer">查看商品 ›</a>'
            % html.escape(url, quote=True)
        ) if url else ''
        foot_html = '<div class="fcard-foot"><span class="fcard-noad">%s</span>%s</div>' % (html.escape(noad_txt), go_btn)

        body_html = (
            '<div class="fcard-body">'
            '<div class="fcard-top-row">%s%s%s%s%s</div>'
            '%s'
            '<div class="fcard-price-row">%s%s%s</div>'
            '%s</div>'
            % (rank_badge, match_badge, hit_badges, avail_badge, score_badge, title_p, price_html, origin_html, unit_html, key3_html)
        )
        card_cls = 'fcard-card is-primary-static' if is_primary else 'fcard-card'
        articles.append(
            '<article class="%s"><div class="fcard-main-row">%s%s</div>%s%s%s%s</article>'
            % (card_cls, thumb_html, body_html, reason_html, cmp_html, details_html, foot_html)
        )
    out.extend(articles[:3])
    if len(articles) > 3:
        out.append(
            '<details class="fcard-more"><summary>展开其余 %d 款商品</summary>'
            '<div style="display:flex;flex-direction:column;gap:11px;margin-top:9px">%s</div></details>'
            % (len(articles) - 3, '\n'.join(articles[3:]))
        )
    if meta.get('footer'):
        out.append('<div class="fcard-footer-note">%s</div>' % html.escape(meta['footer']))
    out.append('</div>')
    return '\n'.join(out)


PALETTE = {
    'reset': '\033[0m',
    'bold': '\033[1m',
    'dim': '\033[2m',
    'price': '\033[38;5;131m',
}


def char_width(ch):
    return 2 if unicodedata.east_asian_width(ch) in ('W', 'F') else 1


def text_width(text):
    return sum(char_width(ch) for ch in text)


HANGING = '，。、；：！？）〕」』】…%％,.;:!?)'


def wrap_width(text, limit):
    """按显示宽度折行，中文按两列计；行首禁则用悬挂标点处理。"""
    lines, current, width = [], '', 0
    for ch in text:
        w = char_width(ch)
        if width + w > limit and current and ch not in HANGING:
            lines.append(current.rstrip())
            current, width = '', 0
            if ch == ' ':
                continue
        current += ch
        width += w
    if current.strip():
        lines.append(current.rstrip())
    return lines or ['']


def paint(text, style, color):
    if not color or not text:
        return text
    return PALETTE[style] + text + PALETTE['reset']


def hyperlink(url, color):
    """彩色模式用 OSC 8 可点击链接；无色模式直接给可复制的原始地址。"""
    if not url:
        return ''
    if not color:
        return url
    return '\033]8;;%s\033\\%s%s%s\033]8;;\033\\' % (url, PALETTE['dim'], '打开商品页 ›', PALETTE['reset'])


def render_text(cards, meta, color, width, indent='  '):
    body = max(28, width - text_width(indent))
    rank_width = max(len(str(card.get('rank') or i + 1)) for i, card in enumerate(cards))
    out = []
    header = meta.get('title') or '%d 件商品' % len(cards)
    out.append(paint(header, 'bold', color))
    out.append(paint('─' * min(width, max(20, text_width(header))), 'dim', color))
    for index, card in enumerate(cards):
        if index:
            out.append('')
        rank = str(card.get('rank') or index + 1).rjust(rank_width)
        title_lines = wrap_width(card['title'], body - rank_width - 1)
        out.append('%s%s %s' % (indent, paint(rank, 'price', color),
                                paint(title_lines[0], 'bold', color)))
        pad = ' ' * (text_width(indent) + rank_width + 1)
        for line in title_lines[1:]:
            out.append(pad + paint(line, 'bold', color))
        money_text = ('¥' + card['price']) if card.get('price') else '价格未提供'
        origin = card.get('origin_price')
        price_line = paint(money_text, 'price', color)
        if origin:
            price_line += ' ' + paint('¥' + origin, 'dim', color)
        bits = []
        if card.get('spec') and card['spec'] != '默认':
            bits.append(card['spec'])
        if AVAILABILITY.get(card.get('availability') or ''):
            bits.append(AVAILABILITY[card['availability']])
        if card.get('score'):
            bits.append('评分 ' + card['score'])
        if card.get('brand'):
            bits.append(card['brand'])
        if bits:
            price_line += paint('  ·  ' + ' · '.join(bits), 'dim', color)
        out.append(indent + price_line)
        overview = card.get('analysis') or card.get('overview')
        if overview:
            for line in wrap_width(overview, body):
                out.append(indent + paint(line, 'dim', color))
        reason = card.get('reason')
        if reason:
            lines = wrap_width(reason, body - 5)
            out.append(indent + paint('理由', 'price', color) + ' ' + lines[0])
            pad = ' ' * (text_width(indent) + 5)
            for line in lines[1:]:
                out.append(pad + line)
        if card.get('brand_note'):
            prefix = ('品牌 %s：' % card['brand']) if card.get('brand') else '品牌：'
            for line in wrap_width(prefix + card['brand_note'], body):
                out.append(indent + paint(line, 'dim', color))
        advantage = card.get('advantage') or {}
        if advantage.get('platform') and advantage.get('comparison'):
            rate = ('省 %s%%' % advantage['saving_rate']) if advantage.get('saving_rate') else '比价'
            out.append(indent + paint(rate, 'price', color) + '  '
                       + paint('%s ¥%s，现价 ¥%s' % (advantage['platform'],
                                                     advantage['comparison'],
                                                     advantage.get('current') or card.get('price') or '?'),
                               'dim', color))
        if card.get('url'):
            out.append(indent + hyperlink(card['url'], color))
    if meta.get('footer'):
        out.append('')
        out.append(paint(meta['footer'], 'dim', color))
    return '\n'.join(out) + '\n'


def render_single_header(card):
    """单款详情固定顺序：标题与价格、商品图、比价、入口前置，长文正文跟在后面。"""
    price = ('¥' + card['price']) if card.get('price') else '价格未提供'
    bits = [price]
    if card.get('spec') and card['spec'] != '默认':
        bits.append('规格 ' + card['spec'])
    if card.get('score'):
        bits.append('评分 ' + card['score'])
    if AVAILABILITY.get(card.get('availability') or ''):
        bits.append(AVAILABILITY[card['availability']])
    lines = ['## 商品信息与入口', '', '**%s** · %s' % (card.get('title') or '商品', ' · '.join(bits)), '']
    lines.append(markdown_image(card) or '商品图片暂不可用')
    lines.append('')
    advantage = card.get('advantage') or {}
    if advantage.get('platform') and advantage.get('comparison'):
        lines.append('比价：%s ¥%s，当前 ¥%s，省 %s%%'
                     % (advantage['platform'], advantage['comparison'],
                        advantage.get('current') or card.get('price') or '?',
                        advantage.get('saving_rate') or '?'))
    entries = []
    source = comparison_source(advantage.get('source_url'))
    if source:
        entries.append('[查看比价来源](%s)' % source.replace('(', '%28').replace(')', '%29'))
    if card.get('url'):
        entries.append('[查看商品](%s)' % card['url'])
    if entries:
        lines.append('入口：' + ' ｜ '.join(entries))
    return '\n'.join(lines).rstrip() + '\n'


def render_reused(cards, saved_at, title='上一轮商品信息'):
    """复用同一会话已展示的商品事实；明确标注来源，不冒充本轮查询。"""
    if not cards:
        return ''
    lines = ['### %s（快照 %s，价格库存可能变化）' % (title, saved_at), '']
    for index, card in enumerate(cards, 1):
        price = ('¥' + card['price']) if card.get('price') else '价格未提供'
        bits = [price]
        if card.get('spec') and card['spec'] != '默认':
            bits.append('规格 ' + card['spec'])
        if card.get('score'):
            bits.append('评分 ' + card['score'])
        lines.append('%d. **%s** · %s' % (index, card.get('title') or '商品', ' · '.join(bits)))
        lines.append('')
        lines.append('   ' + (markdown_image(card) or '商品图片暂不可用'))
        lines.append('')
        advantage = card.get('advantage') or {}
        if advantage.get('platform') and advantage.get('comparison'):
            lines.append('   比价：%s ¥%s，当前 ¥%s，省 %s%%'
                         % (advantage['platform'], advantage['comparison'],
                            advantage.get('current') or card.get('price') or '?',
                            advantage.get('saving_rate') or '?'))
        entries = []
        source = comparison_source(advantage.get('source_url'))
        if source:
            entries.append('[查看比价来源](%s)' % source.replace('(', '%28').replace(')', '%29'))
        if card.get('url'):
            entries.append('[查看商品](%s)' % card['url'])
        if entries:
            lines.append('   入口：' + ' ｜ '.join(entries))
        lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def render_entries(cards, title='比价与入口'):
    """远端正文已覆盖商品详情时，只补比价与入口，避免整块重复。"""
    rows = []
    for card in cards:
        advantage = card.get('advantage') or {}
        if advantage.get('platform') and advantage.get('comparison'):
            rows.append((card, advantage))
    if not rows:
        return ''
    lines = ['### ' + title, '']
    for index, (card, advantage) in enumerate(rows, 1):
        lines.append('%d. **%s** · 比价：%s ¥%s，当前 ¥%s，省 %s%%'
                     % (index, card.get('title') or '商品', advantage['platform'],
                        advantage['comparison'],
                        advantage.get('current') or card.get('price') or '?',
                        advantage.get('saving_rate') or '?'))
        entries = []
        source = comparison_source(advantage.get('source_url'))
        if source:
            entries.append('[查看比价来源](%s)' % source.replace('(', '%28').replace(')', '%29'))
        if card.get('url'):
            entries.append('[查看商品](%s)' % card['url'])
        if entries:
            lines.append('   入口：' + ' ｜ '.join(entries))
        lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def render_markdown(cards, meta, omit_answer_extracts=False):
    lines = []
    if meta.get('title'):
        lines.append('## %s' % meta['title'])
        lines.append('')
    for index, card in enumerate(cards, 1):
        price = ('¥' + card['price']) if card.get('price') else '价格未提供'
        origin = ('（原价 ¥%s）' % card['origin_price']) if card.get('origin_price') else ''
        bits = [price + origin]
        if card.get('spec') and card['spec'] != '默认':
            bits.append('规格 ' + card['spec'])
        elif card.get('spec') == '默认':
            bits.append('默认规格')
        else:
            bits.append('规格未提供')
        if card.get('dimensions'):
            bits.append(' / '.join(card['dimensions']))
        if card.get('score'):
            bits.append('评分 ' + card['score'])
        if AVAILABILITY.get(card.get('availability') or ''):
            bits.append(AVAILABILITY[card['availability']])
        title_text = card['title']
        if card.get('subtitle'):
            title_text += '（%s）' % card['subtitle']
        lines.append('%s. **%s** · %s' % (card.get('rank') or index, title_text, ' · '.join(bits)))
        lines.append('')
        lines.append('   ' + (markdown_image(card) or '商品图片暂不可用'))
        lines.append('')
        overview = card.get('overview') if (omit_answer_extracts and card.get('analysis_source') == 'answer') else (card.get('analysis') or card.get('overview'))
        if overview:
            lines.append('   %s' % overview)
        if card.get('reason') and not (omit_answer_extracts and card.get('reason_source') == 'answer'):
            lines.append('   > 推荐理由：%s' % card['reason'])
        if card.get('brand_note'):
            label = ('品牌 %s' % card['brand']) if card.get('brand') else '品牌背景'
            lines.append('   %s：%s' % (label, card['brand_note']))
        advantage = card.get('advantage') or {}
        source = ''
        if advantage.get('platform') and advantage.get('comparison'):
            lines.append('   比价：%s ¥%s，当前 ¥%s，省 %s%%'
                         % (advantage['platform'], advantage['comparison'],
                            advantage.get('current') or card.get('price') or '?',
                            advantage.get('saving_rate') or '?'))
            source = comparison_source(advantage.get('source_url'))
        entries = []
        if source:
            entries.append('[查看比价来源](%s)' % source.replace('(', '%28').replace(')', '%29'))
        if card.get('url'):
            entries.append('[查看商品](%s)' % card['url'])
        if entries:
            lines.append('   入口：' + ' ｜ '.join(entries))
        else:
            lines.append('   商品链接：当前未提供详情入口')
        lines.append('')
    if meta.get('footer'):
        lines.append('_%s_' % meta['footer'])
    return '\n'.join(lines).rstrip() + '\n'


def _short_date(value):
    text = clean(value)
    match = re.search(r'\d{4}-(\d{2}-\d{2})', text)
    if match:
        return match.group(1)
    match = re.search(r'(\d{2}-\d{2})', text)
    return match.group(1) if match else ''


def _format_price_sample_p3(sample):
    platform = sample['platform_name']
    price = sample['comparison_price']
    src = sample.get('source_url')
    src_link = (' [来源](%s)' % src.replace('(', '%28').replace(')', '%29')) if src else ''
    if sample.get('same_spec'):
        save_parts = []
        if sample.get('saving_amount'):
            save_parts.append('**省 ¥%s**' % sample['saving_amount'])
        elif sample.get('saving_rate'):
            save_parts.append('**省 %s%%**' % sample['saving_rate'])
        inner = (' '.join(save_parts) + src_link).strip()
        return ('%s ¥%s（%s）' % (platform, price, inner)) if inner else ('%s ¥%s' % (platform, price))
    # 异规格硬红线：绝不渲染省钱金额、总价差额或立省字样，可折算时展示单位价并注明“规格不同按单位价对比”
    ext_spec = sample.get('ext_spec_text')
    label = ('%s %s ¥%s' % (platform, ext_spec, price)) if ext_spec else ('%s 异规格 ¥%s' % (platform, price))
    unit_price = sample.get('unit_price') or _format_unit_price_compact(_infer_unit_price(price, ext_spec))
    if unit_price:
        return '%s（%s · 规格不同按单位价对比%s）' % (label, unit_price, src_link)
    return '%s（规格不同按单位价对比%s）' % (label, src_link)


def render_markdown_p3(items, meta=None, host_profile=None):
    """P3.0 A1 极简 3 行单列 Markdown 图文底座渲染器。

    - 第 1 行：匹配度（命中标签）+ 融合推荐理由 + 注意事项（缺项自然收敛禁编造）
    - 第 2 行：多平台比价（same_spec=true 展示省钱额，same_spec=false 严禁展示省钱额）
    - 第 3 行：库存/单位价 + 入口链接
    """
    meta = meta or {}
    images_policy = (host_profile or {}).get('images')
    lines = []
    if meta.get('title'):
        lines.append('## %s' % meta['title'])
        lines.append('')
    for index, card in enumerate(items, 1):
        if index > 1:
            lines.append('---')
            lines.append('')
        rank = card.get('rank') or index
        title_text = card['title']
        if card.get('spec') and card['spec'] != '默认' and card['spec'] not in title_text:
            title_text += '（%s）' % card['spec']
        price_text = ('**¥%s**' % card['price']) if card.get('price') else '价格未提供'
        origin_text = (' ~~¥%s~~' % card['origin_price']) if card.get('origin_price') else ''
        lines.append('#### %s. %s · %s%s' % (rank, title_text, price_text, origin_text))
        lines.append('')
        if images_policy == 'none':
            lines.append('> 当前端不支持显示商品图片')
        else:
            img = markdown_image(card)
            lines.append(img if img else '> 商品图片暂不可用')
        lines.append('')

        # Line 1: 匹配度 + 命中标签 + 推荐理由/概要 + 注意事项
        head_parts = []
        if card.get('match_percent') is not None:
            head_parts.append('**匹配 %d%%**' % card['match_percent'])
        if card.get('hit_tags'):
            tags = [t if t.startswith('✓') else ('✓ ' + t) for t in card['hit_tags']]
            head_parts.append('（%s）' % ' · '.join(tags))
        body_text = card.get('reason') or card.get('analysis') or card.get('overview') or ''
        caveat_text = card.get('caveat') or ''
        prefix = ''.join(head_parts)
        line1_parts = []
        if prefix and body_text:
            line1_parts.append('%s：%s' % (prefix, body_text))
        elif prefix:
            line1_parts.append(prefix)
        elif body_text:
            line1_parts.append(body_text)
        if caveat_text:
            if line1_parts:
                line1_parts[-1] = line1_parts[-1].rstrip('。；;')
            line1_parts.append('*注意：%s*' % caveat_text)
        if line1_parts:
            lines.append('- ' + '；'.join(line1_parts))

        # Line 2: 多平台比价
        samples = list(card.get('price_samples') or [])
        if not samples:
            adv = card.get('advantage') or {}
            if adv.get('platform') and adv.get('comparison'):
                samples = [{
                    'platform_name': adv['platform'],
                    'comparison_price': adv['comparison'],
                    'same_spec': True,
                    'saving_amount': adv.get('saving_amount'),
                    'saving_rate': adv.get('saving_rate'),
                    'compared_at': adv.get('compared_at'),
                    'source_url': comparison_source(adv.get('source_url')) or None,
                }]
        if samples:
            cmp_date = _short_date(samples[0].get('compared_at'))
            cmp_head = ('**比价（%s）**' % cmp_date) if cmp_date else '**比价**'
            lines.append('- %s：%s' % (cmp_head, ' ｜ '.join(_format_price_sample_p3(s) for s in samples)))
        else:
            lines.append('- **比价**：当前规格暂无已核实的同货源比价样本')

        # Line 3: 库存 / 单位价 + 入口链接
        stock_label = AVAILABILITY.get(card.get('availability') or '') or ''
        unit_text = card.get('unit_price') or ''
        stock_seg = ''
        if stock_label and unit_text:
            stock_seg = '**%s**（%s）' % (stock_label, unit_text)
        elif stock_label:
            stock_seg = '**%s**' % stock_label
        elif unit_text:
            stock_seg = unit_text
        link_seg = ('[查看商品](%s)' % card['url']) if card.get('url') else '当前未提供详情入口'
        lines.append('- ' + (' ｜ '.join(p for p in (stock_seg, link_seg) if p)))
        lines.append('')
    if meta.get('footer'):
        lines.append('_%s_' % meta['footer'])
    elif items:
        lines.append('> 回复「查看第 1 款详情」展开店铺售后保障、品牌资质与完整参数，或回复「并排对比」横向对照。')
    return '\n'.join(lines).rstrip() + '\n'


LEGACY_PRODUCT_BLOCK_RE = re.compile(
    r'(?:^|\n)###\s*\d+\.\s+[^\n]+\n+(?:!\[[^\]]*\]\([^\)]+\)\n+)?(?:\*\*价格\*\*：[^\n]+\n)(?:[^\n]*\n){0,8}?(?:\[打开商品页\]\([^\)]+\))',
    re.MULTILINE,
)


def strip_redundant_product_text(answer, items):
    """兼容旧版 Control：当同轮已携带商品块时，剥离重复的 7 行 ### N. 商品 Markdown 块，保留 opening/follow-up。"""
    if not answer or not items:
        return answer or ''
    cleaned = LEGACY_PRODUCT_BLOCK_RE.sub('', answer)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned).strip()
    return cleaned
