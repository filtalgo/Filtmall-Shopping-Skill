"""Read-only renderers for public commerce projections. No business requests or body parsing."""
from decimal import Decimal, InvalidOperation, localcontext
from datetime import datetime, timedelta
import html
import re
import card_kit
from urllib.parse import urlsplit, urlunsplit, quote, parse_qsl, urlencode
import cards
import commerce_ui

STYLE = card_kit.style('.fm-commerce', '''
.fm-commerce .cart li{grid-template-columns:14px 60px minmax(0,1fr) auto}
.fm-commerce .tick svg{width:14px;height:16px;fill:var(--hot);stroke:var(--hot);overflow:visible}
.fm-commerce .tick.off svg{fill:none;stroke:var(--soft)}
.fm-commerce .unselected :is(b,.yen){color:var(--soft)}
.fm-commerce .invalid :is(.thumb,.tick){opacity:.45;filter:grayscale(1)}
.fm-commerce .invalid :is(b,.yen){color:var(--soft);font-weight:400}
.fm-commerce .invalid .yen{text-decoration:line-through}
.fm-commerce .part{margin-top:12px;padding-top:12px;border-top:1px solid var(--line);font-size:13px;color:var(--soft)}
.fm-commerce .total{margin-right:auto;font-size:14px;color:var(--soft)}
.fm-commerce .total .yen{margin-left:10px;font-size:26px;line-height:34px;color:var(--ink)}
.fm-commerce .total small{display:block;font-size:12.5px;line-height:18px}
.fm-commerce .ship{margin-bottom:12px;padding:12px 16px;border-radius:16px;background:var(--lift);font-size:14px;line-height:22px}
.fm-commerce .ship b{display:block;font-weight:500}
.fm-commerce .ship span{color:var(--soft)}
.fm-commerce .ship .minor{float:right;margin:4px 0 0 12px}.fm-commerce .wide{width:100%;min-height:44px;margin-bottom:12px;border-radius:14px}
.fm-commerce .unset{margin-bottom:8px;padding-bottom:8px;border-bottom:1px solid var(--line)}
.fm-commerce .note{margin-top:12px;font-size:14px;color:var(--warn)}
.fm-commerce .two>div>.trail{margin-top:14px;padding-top:16px;border-top:1px solid var(--line)}
.fm-commerce .orders{display:grid;gap:10px}
.fm-commerce button.tick{display:grid;place-items:center;width:34px;height:44px;margin:0 -10px}
.fm-commerce .count{display:flex;align-items:center;gap:2px;margin-top:4px;margin-left:-8px;font-size:14px;font-variant-numeric:tabular-nums}
.fm-commerce .count button{display:grid;place-items:center;min-width:32px;height:32px;border-radius:16px;transition:background .16s,scale .2s}
.fm-commerce .count button:hover{background:color-mix(in srgb,var(--ink) 8%,transparent)}.fm-commerce .count button:active{scale:.92}
.fm-commerce .count svg{width:15px;height:15px}
.fm-commerce .count output{min-width:22px;text-align:center}
.fm-commerce .count .drop{margin-left:6px;padding:0 10px;font-size:13px;color:var(--soft)}
.fm-commerce li.gone :is(.thumb,b,small,.yen,output,svg){opacity:.45}.fm-commerce li.gone b{text-decoration:line-through}
.fm-commerce .order{display:grid;grid-template-columns:60px minmax(0,1fr) auto;gap:2px 14px;align-items:center;padding:12px 16px 12px 12px;border-radius:18px;background:var(--lift)}
.fm-commerce .order>.thumb{align-self:start;width:60px;height:60px;border-radius:14px;background:var(--photo);overflow:hidden}
.fm-commerce .order>.thumb img{display:block;width:100%;height:100%;object-fit:cover}
.fm-commerce .order h3{display:flex;flex-wrap:wrap;gap:0 10px;font-size:15px;font-weight:600;line-height:22px}
.fm-commerce .order h3 small{font-size:13px;font-weight:500;color:var(--hot-ink)}
.fm-commerce .order p{font-size:13px;line-height:20px;color:var(--soft)}
.fm-commerce .order>*{grid-row:1}.fm-commerce .order>.yen{grid-column:3;align-self:start;justify-self:end;font-size:16px;line-height:22px}
.fm-commerce .order>.goods{grid-area:2/2/3/-1}.fm-commerce .order .goods li{grid-template-columns:minmax(0,1fr) auto;padding:3px 0}.fm-commerce .order .goods .thumb{display:none}.fm-commerce .order .goods b{font-size:13.5px;font-weight:400}.fm-commerce .order .goods .yen{font-size:13.5px;font-weight:500}
.fm-commerce .order>.acts{grid-column:3;align-self:end;margin:0;gap:8px}
.fm-commerce .order .go{min-width:0;min-height:36px;padding:0 18px;border-radius:18px;font-size:14px}
@container(max-width:560px){.fm-commerce .order>div:not(.thumb,.acts){grid-column:2/-1}.fm-commerce .order h3{padding-right:84px}.fm-commerce .order>.acts{grid-area:3/2/4/-1;margin-top:8px}.fm-commerce .order .acts .go{flex:none}.fm-commerce .cart li{gap:12px}.fm-commerce .goods .thumb{width:52px;height:52px}.fm-commerce .goods li{grid-template-columns:52px minmax(0,1fr) auto}.fm-commerce .cart li{grid-template-columns:14px 52px minmax(0,1fr) auto}}
''')


def clean(value, default=''):
    return re.sub(r'[\x00-\x1f\x7f]+', ' ', value).strip() if isinstance(value, str) else default


def escape(value):
    return html.escape(clean(value), quote=True)


def md(value):
    return re.sub(r'([\\`*_{}\[\]()#+.!|~\-])', r'\\\1', escape(value))


def money(value, major=False):
    currency = 'CNY' if major else value.get('currency') if isinstance(value, dict) else None
    raw = value if major else value.get('minor_units') if isinstance(value, dict) else None
    if currency not in ('CNY', 'USD', 'EUR', 'GBP') or isinstance(raw, bool):
        return None
    if not re.fullmatch(r'\d{1,30}(?:\.\d{1,2})?' if major else r'\d{1,30}', str(raw)):
        return None
    try:
        with localcontext() as context:
            context.prec = 40
            amount = Decimal(str(raw)) / (1 if major else 100)
            return {'CNY': '¥', 'USD': '$', 'EUR': '€', 'GBP': '£'}[currency] + format(amount, '.2f')
    except InvalidOperation:
        return None


def page(fragment, title):
    return commerce_ui.html_page(fragment, clean(title))


def card(title, body, aside='', footer=''):
    """title 直接写状态：人最先想知道的是“待付款”还是“已付款”，不是单据名称。"""
    return '<article class="fm-commerce"><div class="face">%s%s%s</div></article>' % (card_kit.top(title, aside), body, '<footer class="acts">%s</footer>' % footer if footer else '')


def button(url, label, main=False):
    return '<a class="%s" href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % ('go' if main else 'minor', escape(url), label)


def fixed_deadline(text):
    """页面打开后不会自己倒数，“28 分钟内”过一会儿就不对了，换成具体几点。"""
    left = re.fullmatch(r'请在 (\d+) 分钟内完成付款', text)
    if not left:
        return text
    now = datetime.now()
    end = now + timedelta(minutes=int(left.group(1)))
    return '请在 %d 月 %d 日 %s 前付款' % (end.month, end.day, end.strftime('%H:%M'))


def _minor(amount):
    minor = amount.get('minor_units') if isinstance(amount, dict) else None
    return int(minor) if str(minor).isdigit() else None


def bill(amounts, label):
    """应付金额怎么来的，一行一项。平台没返回的不猜。"""
    rows = [('商品金额', escape(money(amounts.get('goods'))))]
    if _minor(amounts.get('discount')):
        rows.append(('优惠', '− ' + escape(money(amounts['discount']))))
    if _minor(amounts.get('shipping')) is not None:
        rows.append(('运费', escape(money(amounts['shipping'])) if _minor(amounts['shipping']) else '免运费'))
    total = money(amounts.get('total'))
    out = card_kit.tidy(card_kit.pairs(rows, 'bill')).replace('</dl>', '') or '<dl class="bill">'
    return out + '<div class="sum"><dt>%s</dt><dd>%s</dd></div></dl>' % (label, card_kit.yen(total) if total else '待确认')


def _is_cart_item_invalid(item):
    if item.get('available') is False or item.get('invalid') is True:
        return True
    return clean(item.get('status')).lower() in ('invalid', 'unavailable', 'off_shelf', 'out_of_stock')


def _cart_item_subtotal(item, quantity):
    raw_sub = item.get('subtotal') if item.get('subtotal') is not None else item.get('sub_total')
    if raw_sub is not None:
        formatted = money(raw_sub, not isinstance(raw_sub, dict))
        if formatted:
            return formatted
    raw_price = item.get('price')
    if raw_price is None or isinstance(raw_price, bool) or quantity is None:
        return None
    if not re.fullmatch(r'\d{1,30}(?:\.\d{1,2})?', str(raw_price)):
        return None
    try:
        with localcontext() as context:
            context.prec = 40
            total = Decimal(str(raw_price)) * Decimal(quantity)
            return '¥' + format(total, '.2f')
    except InvalidOperation:
        return None


MINUS, PLUS = ('<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8h10%s"/></svg>' % more for more in ('', 'M8 3v10'))


def cart_controls(title, quantity, invalid):
    """购物车里的加减和删除。先在页面上改，点“更新购物车”才一次交上去。"""
    step = '' if invalid else card_kit.act('less', MINUS, '', '减少一件 ' + title) + '<output>%s</output>' % quantity + card_kit.act('more', PLUS, '', '增加一件 ' + title)
    return '<div class="count">%s%s</div>' % (step, card_kit.act('drop', '删除', 'drop', '删除 ' + title))


def product_rows(items, fmt, budget, cart=False):
    if not isinstance(items, list) or len(items) > 500 or any(not isinstance(i, dict) for i in items):
        raise ValueError('Invalid items')
    images = []
    for item in items:
        url = item.get('thumbnail')
        images.append({'thumbnail': url if isinstance(url, str) and len(url) <= 2048 and url.startswith(('https://', 'data:image/')) and not re.search(r'[\x00-\x20\x7f]', url) else ''})
    if fmt != 'md':
        cards.inline_images(images, 5, budget)
    valid_rows, invalid_rows = [], []
    valid_lines, invalid_lines = [], []
    for i, item in enumerate(items):
        title = clean(item.get('title')) or '商品'
        quantity = item.get('quantity')
        if type(quantity) is not int or not 0 <= quantity <= 9007199254740991:
            quantity = None
        price = money(item.get('price'), True) if cart else money(item.get('unit_price'))
        subtotal = _cart_item_subtotal(item, quantity) if cart else None
        is_invalid = cart and _is_cart_item_invalid(item)
        invalid_reason = clean(item.get('invalid_reason') or item.get('error_message')) or '暂不可结算'
        if cart:
            bits = (['已失效（%s）' % invalid_reason] if is_invalid else [('已选' if item.get('checked') else '未选')])
        else:
            bits = []
        if item.get('spec'): bits.append(clean(item['spec']))
        if quantity is not None: bits.append('数量 %s' % quantity)
        if price or cart:
            bits.append('单价 ' + price if price else '价格待确认')
        if subtotal and not is_invalid:
            bits.append('小计 ' + subtotal)
        live = cart and card_kit.LIVE.get() is not None
        said = [text for text in (clean(item.get('spec')), '%s 件' % quantity if quantity is not None and not live else '',
                                  '单价 ' + price if price and (quantity and quantity > 1 or live) else '') if text]
        image = '<img src="%s" alt="">' % escape(images[i]['thumbnail']) if images[i].get('thumbnail') and fmt != 'md' else '暂无图'
        row = lambda price_html, before='', css='', label='', after='', mark='': '<li%s%s%s>%s<div class="thumb" aria-hidden="true">%s</div><div><b>%s</b><small>%s</small>%s</div>%s</li>' % (
            ' class="%s"' % css if css else '', ' title="%s"' % label if label and not live else '', mark, before, image, escape(title), escape(card_kit.tidy('，'.join(said))), after, price_html)
        if cart:
            amount = subtotal or price
            checked = bool(item.get('checked')) and not is_invalid
            tick = '<span class="tick%s" aria-hidden="true">%s</span>' % ('' if checked else ' off', card_kit.HEX)
            if is_invalid:
                said.append(invalid_reason)
            elif not checked and not live:
                said.append('未选中')
            after = mark = ''
            if live:
                mark = ' data-sku="%s" data-n="%s" data-on="%d" data-price="%s"%s' % (escape(item['sku_id']), quantity, checked, escape(str(item.get('price') or '')), ' data-off' if is_invalid else '')
                after = cart_controls(title, quantity, is_invalid)
                tick = tick if is_invalid else card_kit.act('tick', tick, 'tick', '选中 ' + title)
            row_html = row(card_kit.yen(amount) if amount else '<span class="quiet">价格待确认</span>', tick,
                           'invalid' if is_invalid else '' if checked else 'unselected', '已失效' if is_invalid else '已选中' if checked else '未选中', after, mark)
            line_md = '- %s：%s' % (md(title), md(' · '.join(bits)))
            if is_invalid:
                invalid_rows.append(row_html)
                invalid_lines.append(line_md)
            else:
                valid_rows.append(row_html)
                valid_lines.append(line_md)
        else:
            unit = item.get('unit_price') if price else None
            whole = money({**unit, 'minor_units': str(int(unit['minor_units']) * quantity)}) if unit and quantity and str(unit.get('minor_units')).isdigit() else price
            valid_rows.append(row(card_kit.yen(whole) if price else '<span></span>'))
            valid_lines.append('- %s：%s' % (md(title), md(' · '.join(bits))))
    listed = lambda rows: '<ul class="goods%s">%s</ul>' % (' cart' if cart else '', ''.join(rows)) if rows else ''
    body = listed(valid_rows[:3])
    if len(valid_rows) > 3:
        body += '<details><summary class="minor">还有 %s 款</summary>%s</details>' % (len(valid_rows) - 3, listed(valid_rows[3:]))
    lines = list(valid_lines)
    if invalid_rows:
        body += '<p class="part">暂不可购买</p>%s' % listed(invalid_rows)
        lines.append('')
        lines.append('### 失效商品（%d 款，不可结算）' % len(invalid_rows))
        lines.extend(invalid_lines)
    return body, lines


def mobile_navigation_url(href):
    """Map known storefront routes and cashier parameters to their H5 equivalents."""
    hosts = {'buyer.filtalgo.com': 'm.filtalgo.com',
             'pre-buyer.filtalgo.com': 'pre-m.filtalgo.com',
             'dev-buyer.filtalgo.com': 'dev-m.filtalgo.com'}
    paths = {'/cart': '/pages/tabbar/cart',
             '/user/home/orderCenter/myOrder': '/pages/mine/order/list',
             '/user/home/orderCenter/orderDetail': '/pages/mine/order/detail',
             '/user/home/orderCenter/myAddress': '/pages/mine/address/manager'}
    try:
        url = urlsplit(href)
        if url.scheme == 'https' and url.netloc in hosts and url.path == '/payment/cashier':
            pairs = parse_qsl(url.query, keep_blank_values=True)
            scenes = [value for key, value in pairs if key == 'paymentScene']
            numbers = [value for key, value in pairs if key == 'orderSn']
            fields = {'TRADE': 'trade_sn', 'ORDER': 'order_sn', 'RECHARGE': 'recharge_sn'}
            if len(scenes) != 1 or scenes[0] not in fields or len(numbers) != 1 or not numbers[0].strip():
                return href
            # Conflicting H5 identifiers must not change which transaction is paid.
            if any(key in ('trade_sn', 'order_sn', 'recharge_sn', 'sn', 'orderType') for key, _ in pairs):
                return href
            query = [(key, value) for key, value in pairs if key not in ('paymentScene', 'orderSn')]
            query.append((fields[scenes[0]], numbers[0]))
            return urlunsplit(('https', hosts[url.netloc], '/pages/mine/payment/payOrder', urlencode(query), url.fragment))
        if url.scheme == 'https' and url.netloc in hosts and url.path in paths:
            return urlunsplit(('https', hosts[url.netloc], paths[url.path], url.query, url.fragment))
    except ValueError:
        pass
    return href


def navigation(links):
    result = []
    for link in links if isinstance(links, list) else []:
        if not isinstance(link, dict) or link.get('rel') not in ('payment', 'checkout', 'after_sale', 'cart'):
            continue
        href = clean(link.get('href'))
        try:
            url = urlsplit(href)
            if len(href) > 2048 or re.search(r'[\x00-\x20\x7f]', href) or url.scheme != 'https' or not url.hostname or url.username or url.password:
                continue
            url.port
        except ValueError:
            continue
        result.append(({'payment': '打开收银台', 'checkout': '查看结算', 'after_sale': '打开售后详情', 'cart': '打开购物车'}[link['rel']], mobile_navigation_url(href), link['rel']))
    return result


def render_documents(documents, kind, fmt, budget):
    bodies, texts, public_links = [], [], []
    for document in documents:
        value = document.get('value') if isinstance(document, dict) else None
        value = value if isinstance(value, dict) else {}
        title = '结算' if kind == 'checkout' else '售后列表' if kind == 'after_sale_list' else '售后详情'
        if value.get('status') != 'current':
            message = '状态暂不可用。操作可能已生效，请先查询确认，避免重复操作。'
            bodies.append(card(title, '<p>%s</p>' % message, '待核实'))
            texts.append('## %s\n\n%s' % (md(title), message))
            continue
        if kind == 'after_sale_list':
            records = value.get('records')
            if not isinstance(records, list) or len(records) > 500:
                raise ValueError('Invalid after-sale list')
            pagination = value.get('page') if isinstance(value.get('page'), dict) else {}
            summary = '本页 %s 笔' % len(records)
            for key, label in (('current', '页码'), ('total', '总数'), ('size', '每页')):
                if type(pagination.get(key)) is int and pagination[key] >= 0:
                    summary += ' · %s %s' % (label, pagination[key])
            bodies.append(card(title, '<p>暂无售后记录。</p>' if not records else '', summary.replace(' · ', '，') if records else ''))
            texts.append('## 售后列表\n\n' + summary + ('\n\n暂无售后记录。' if not records else ''))
            if records:
                body, text, links = render_documents([{'value': r} for r in records], 'after_sale', fmt, budget)
                bodies.append(body); texts.append(text); public_links.extend(links)
            continue
        body, lines = product_rows(value.get('items', []), fmt, budget)
        side, meta, aside, log_body, log_lines, number = '', [], '', '', [], ''  # side 是右边一栏，meta 是名称和内容一行一对
        terminal_checkout = kind == 'checkout' and clean(value.get('checkout_status')).lower() in ('canceled', 'cancelled', 'completed')
        preview_checkout = kind == 'checkout' and clean(value.get('mode')).lower() == 'preview'
        paid_checkout = kind == 'checkout' and clean(value.get('payment_status')).lower() == 'paid'
        unpaid_checkout = kind == 'checkout' and clean(value.get('payment_status')).lower() == 'unpaid' and not terminal_checkout
        hide_payment_action = kind == 'checkout' and (preview_checkout or not unpaid_checkout or bool(value.get('_changed')))
        if kind == 'checkout':
            payment = {'paid': '已付款', 'unpaid': '待付款', 'cancelled': '已取消', 'refunded': '已退款'}.get(value.get('payment_status'), '支付待核实')
            state = '订单内容有变化' if value.get('_changed') else '预览' if preview_checkout else payment
            amounts = value.get('amounts') if isinstance(value.get('amounts'), dict) else {}
            fees = [(label, money(amounts.get(key)) or '待确认', key == 'total') for key, label in (('goods', '商品金额'), ('discount', '优惠'), ('shipping', '运费'), ('total', '应付金额' if preview_checkout or unpaid_checkout else '订单金额')) if key == 'total' or money(amounts.get(key)) is not None]
            if value.get('checkout_status'):
                checkout_state = {'not_ready_for_payment': '信息待完善', 'ready_for_payment': '可提交结算',
                                  'in_progress': '处理中', 'completed': '结算已完成', 'canceled': '已取消',
                                  'cancelled': '已取消', 'authentication_required': '待验证'}.get(value['checkout_status'], '待核实')
                lines.insert(0, '结算状态：' + checkout_state)
                if value['checkout_status'] not in ('ready_for_payment', 'completed') and not terminal_checkout:
                    aside = checkout_state
                if terminal_checkout and not paid_checkout:
                    state = checkout_state
                    meta.append(('支付状态', '未支付' if value.get('payment_status') == 'unpaid' else payment))
            lines.insert(0, '支付状态：' + ('未支付' if value.get('payment_status') == 'unpaid' else payment))
            extra_meta = []
            if paid_checkout:
                pay_sn = clean(value.get('payment_sn') or value.get('trade_sn') or value.get('out_trade_no'))
                if pay_sn:
                    extra_meta.append('支付单号：%s' % commerce_ui.mask_identifier(pay_sn))
                ship_status = clean(value.get('deliver_status_label') or value.get('logistics_status') or value.get('deliver_status'))
                if ship_status:
                    ship_label = {'UNDELIVER': '待发货', 'UNDELIVERED': '待发货', 'DELIVERED': '运输中', 'RECEIVED': '已签收'}.get(ship_status.upper(), ship_status)
                    extra_meta.append('物流状态：%s' % ship_label)
                track_no = clean(value.get('logistics_no'))
                if track_no:
                    extra_meta.append('运单号：%s' % commerce_ui.mask_identifier(track_no))
            elif value.get('payment_status') == 'unpaid' and not hide_payment_action:
                countdown = clean(value.get('countdown_text'))
                if not countdown and type(value.get('countdown_minutes')) is int and value['countdown_minutes'] > 0:
                    countdown = '请在 %d 分钟内完成付款' % value['countdown_minutes']
                if not countdown:
                    exp = clean(value.get('expire_time') or value.get('auto_cancel_at'))
                    if exp:
                        countdown = '请在 %s 前完成付款' % exp
                if countdown:
                    extra_meta.append('关单倒计时：%s' % countdown)
            for item_meta in extra_meta:
                label, _, said = item_meta.partition('：')
                if label == '关单倒计时':
                    aside = fixed_deadline(said)
                else:
                    meta.append((label, said))
                lines.append(item_meta)
            if value.get('_ship_to'):
                side += '<div class="ship">%s<b>%s</b><span>%s</span></div>' % (card_kit.act('address', '更换', 'minor') if preview_checkout else '', *(escape(text) for text in value['_ship_to']))
            elif preview_checkout:
                side += card_kit.act('address', '选择收货地址', 'minor wide') or '<p class="quiet unset">收货地址尚未核实</p>'
            if preview_checkout and not value.get('_changed'):
                note = '当前为结算确认预览，尚未创建订单，请确认摘要后再提交。'
            elif value.get('payment_status') == 'unpaid' and not hide_payment_action:
                note = '请前往收银台完成付款。'
            elif value.get('_changed'):
                note = '内容与刚才核对的不一致，请重新核对商品和金额，暂不要付款。'
            elif payment == '支付待核实' and not terminal_checkout:
                note = '付款状态尚未核实，请勿重复付款。'
            else:
                note = ''
        else:
            state = clean(value.get('service_status_label')) or {'APPLY': '申请中', 'PASS': '审核通过', 'REFUSE': '已拒绝',
                    'BUYER_RETURN': '待卖家收货', 'SELLER_CONFIRM': '卖家已确认收货', 'SELLER_TERMINATION': '卖家终止售后',
                    'BUYER_CANCEL': '买家取消售后', 'WAIT_REFUND': '等待平台退款', 'COMPLETE': '售后完成'}.get(value.get('service_status'), '待核实')
            fees = [('申请退款', money(value.get('requested_refund')) or '待确认', False)]
            if money(value.get('refund_amount')): fees.append(('退款金额', money(value['refund_amount']), False))
            fees.append(('实际到账', '尚未确认', False))
            for key, label in (('after_sale_id', '售后号'), ('service_type', '售后类型')):
                if value.get(key):
                    if key == 'service_type':
                        field = {'RETURN_GOODS': '退货退款', 'RETURN_MONEY': '仅退款'}.get(value[key], '待核实')
                    else:
                        field = commerce_ui.mask_identifier(value[key])
                    lines.insert(0, label + '：' + md(field))
                    if key == 'service_type':
                        aside = field
                    else:
                        number = field
            logs = value.get('logs') if isinstance(value.get('logs'), list) else []
            if logs:
                log_lines.append('### 处理记录')
                for log in logs:
                    if isinstance(log, dict):
                        event = ' · '.join(commerce_ui.mask_text_identifiers(clean(log.get(k))) for k in ('message', 'status', 'occurred_at') if clean(log.get(k)))
                        log_body += '<li>%s%s</li>' % (card_kit.HEX, re.sub(r'^(.*?) · (.*)$', r'\1<p class="quiet">\2</p>', escape(event)))
                        log_lines.append('- ' + md(event))
            note = ' '.join(clean(v) for v in value.get('next_actions', []) if isinstance(v, str)) if isinstance(value.get('next_actions'), list) else ''
        if kind == 'checkout':
            side += bill(amounts, next(label for label, _, total in fees if total))
        else:
            side += card_kit.pairs([(label, escape(card_kit.tidy(amount))) for label, amount, _ in fees] + [('售后号', escape(number))], 'bill')
        side += card_kit.pairs([(label, escape(text)) for label, text in meta], 'bill')
        if log_body:
            body += '<ol class="trail" aria-label="处理记录">%s</ol>' % log_body
        lines.extend('%s：%s' % (label, amount) for label, amount, _ in fees)
        lines.extend(log_lines)
        if note:
            if kind != 'checkout' or value.get('_changed') or (payment == '支付待核实' and not preview_checkout):  # 预览时本来就没有付款状态
                side += '<p class="note">%s</p>' % escape(note)
            lines.append('> 下一步：' + md(note))
        links = [link for link in navigation(value.get('links')) if kind != 'checkout' or link[2] != 'checkout']
        if hide_payment_action:
            links = [link for link in links if link[2] != 'payment']
        public_links.extend(links)
        footer = ''.join(button(url, label, rel == 'payment') for label, url, rel in links)
        if preview_checkout:
            submit = card_kit.act('submit', '提交订单', total=money(amounts.get('total'))) if value.get('_ship_to') and money(amounts.get('total')) and not value.get('_changed') else ''
            if card_kit.LIVE.get() is None:
                footer = '<p class="hint">核对无误后，在对话中回复“提交订单”</p>' + footer
            else:
                footer = submit + footer
        lines.extend('[%s](%s)' % (label, quote(url, safe=':/?=&%#@+;,~')) for label, url, _ in links)
        if not links and unpaid_checkout and not preview_checkout and not value.get('_changed'):
            message = '暂未取得付款入口。'
            footer = '<p class="hint">%s</p>' % message
            lines.append(message)
        said = '确认订单' if state == '预览' else state or title
        bodies.append(card(said, '<div class="two"><div>%s</div><div>%s</div></div>' % (body, side), aside, footer))
        texts.append('## %s\n\n**状态：** %s\n\n%s' % (md('售后' if kind == 'after_sale' else title), md(state), '\n\n'.join(lines)))
    return ''.join(bodies), '\n\n'.join(texts) + '\n', public_links


def render(documents, kind, fmt, budget):
    body, markdown, links = render_documents(documents, kind, fmt, budget)
    fragment = STYLE + body
    return (markdown if fmt == 'md' else page(fragment, '结算' if kind == 'checkout' else '售后') if fmt == 'html' else fragment), links


def cart_total(selected):
    """勾选了几件、大概多少钱。有一件没价格就不算合计。"""
    if not selected:
        return '<p class="total">未选中商品</p>'
    whole = sum((Decimal(str(item['price'])) * item['quantity'] for item in selected if _is_number(item.get('price'))), Decimal(0)) if all(_is_number(item.get('price')) for item in selected) else None
    total = money(str(whole), True) if whole is not None else None
    return '<p class="total">已选 %d 款，共 %d 件%s</p>' % (len(selected), sum(item['quantity'] for item in selected), card_kit.yen(total) + '<small>预估，不含优惠和运费</small>' if total else '')


def _is_number(value):
    try:
        return not isinstance(value, bool) and value is not None and Decimal(str(value)).is_finite()
    except InvalidOperation:
        return False


def render_cart(value, fmt='md', budget=None):
    budget = budget or cards.ImageBudget()
    items = value.get('items') if isinstance(value, dict) else None
    valid = isinstance(value, dict) and value.get('status') == 'current' and isinstance(items, list) and len(items) <= 500
    valid = valid and all(isinstance(i, dict) and isinstance(i.get('sku_id'), str) and i['sku_id'] and type(i.get('quantity')) is int and 0 <= i['quantity'] <= 9007199254740991 and type(i.get('checked')) is bool for i in items)
    if not valid:
        message = '购物车状态正在更新或暂不可用。操作可能已生效，请先查询确认，避免重复操作。'
        body, total, markdown, status = '<p>%s</p>' % message, '', message + '\n', 'unavailable'
    else:
        status, total = 'current', ''
        if not items:
            body, markdown = '<p>购物车为空。</p>', '购物车为空。\n'
        else:
            selected = [i for i in items if i['checked']]
            summary = '已选 %s 款 / %s 件 · 全车 %s 款 · %s 件' % (len(selected), sum(i['quantity'] for i in selected), len(items), sum(i['quantity'] for i in items))
            rows, lines = product_rows(items, fmt, budget, cart=True)
            body = rows; total = cart_total(selected)
            markdown = '## 购物车\n\n%s\n\n%s\n' % (summary, '\n'.join(lines))
    links = navigation([{'rel': 'cart', 'href': value.get('cart_url')}]) if valid else []
    footer = total + ''.join(button(url, label, True) for label, url, _ in links)
    if valid and items and card_kit.LIVE.get() is not None:
        footer = total + card_kit.act('checkout', '去结算')
    markdown += ''.join('\n[%s](%s)\n' % (label, quote(url, safe=':/?=&%#@+;,~')) for label, url, _ in links)
    fragment = STYLE + card('购物车', body, '待核实' if not valid else '全车 %d 款，%d 件' % (len(items), sum(i['quantity'] for i in items)) if items else '', footer)
    return status, markdown if fmt == 'md' else page(fragment, '购物车') if fmt == 'html' else fragment


ORDER_STATUS_LABELS = {
    'UNPAID': '待付款',
    'UNDELIVERED': '待发货',
    'DELIVERED': '待收货 · 运输中',
    'COMPLETED': '已完成',
    'CANCELLED': '已取消',
    'AFTER_SALE': '售后处理中',
}


DEFAULT_ORDER_LIMIT = 3


def render_orders(documents, fmt='md', budget=None, limit=DEFAULT_ORDER_LIMIT):
    """渲染静态 HTML 订单列表卡（orders.html，复用 .fm-commerce 对齐 P3.0 原型，默认最多展示 3 笔）。"""
    budget = budget or cards.ImageBudget()
    orders = []
    for doc in (documents or []):
        val = doc.get('value') if isinstance(doc, dict) and isinstance(doc.get('value'), dict) else doc
        if isinstance(val, dict):
            if isinstance(val.get('orders'), list):
                orders.extend(o for o in val['orders'] if isinstance(o, dict))
            elif val.get('order_sn') or val.get('sn'):
                orders.append(val)
    if not orders:
        return 0, '', ''
    total_count = len(orders)
    max_items = max(1, int(limit)) if isinstance(limit, int) else DEFAULT_ORDER_LIMIT
    # 优先展示进行中（非已取消）订单，再按原顺序补足到最多 max_items 笔
    active = [o for o in orders if clean(o.get('status') or o.get('order_status')).upper() != 'CANCELLED']
    cancelled = [o for o in orders if clean(o.get('status') or o.get('order_status')).upper() == 'CANCELLED']
    visible_orders = (active + cancelled)[:max_items]
    buyer_origin = cards.BUYER_MOBILE_ORIGIN.rstrip('/')
    title_suffix = ('（展示 %d / 共 %d 笔）' % (len(visible_orders), total_count)) if total_count > len(visible_orders) else ('（共 %d 笔）' % total_count)
    footer = ''
    bodies, md_lines = [], ['## 我的订单' + title_suffix, '']
    for order in visible_orders:
        sn = clean(order.get('order_sn') or order.get('sn'))
        if not sn:
            continue
        raw_status = clean(order.get('status') or order.get('order_status')).upper()
        status_label = clean(order.get('status_label')) or ORDER_STATUS_LABELS.get(raw_status, raw_status or '状态未知')
        created = clean(order.get('created_at') or order.get('create_time'))
        raw_items = order.get('items') if isinstance(order.get('items'), list) else []
        rows_html, item_md = product_rows(raw_items, fmt, budget, cart=False)
        amount = money(order.get('payable_amount') or order.get('payable') or order.get('total_amount'), major=True)
        order_url = mobile_navigation_url(order.get('order_url') or (buyer_origin + '/pages/mine/order/detail?sn=' + quote(sn, safe='')))
        pay_url = mobile_navigation_url(order['payment_url']) if raw_status == 'UNPAID' and order.get('payment_url') else None  # 没给付款入口就不自己拼
        masked_sn = commerce_ui.mask_identifier(sn)
        order_extra = []
        if raw_status in ('UNDELIVERED', 'DELIVERED', 'COMPLETED'):
            pay_sn = clean(order.get('payment_sn') or order.get('trade_sn') or order.get('out_trade_no'))
            if pay_sn:
                order_extra.append('支付单号：%s' % commerce_ui.mask_identifier(pay_sn))
            ship_status = clean(order.get('deliver_status_label') or order.get('logistics_status') or order.get('deliver_status'))
            if ship_status:
                order_extra.append('物流状态：%s' % ship_status)
        elif raw_status == 'UNPAID':
            countdown = clean(order.get('countdown_text'))
            if not countdown and type(order.get('countdown_minutes')) is int and order['countdown_minutes'] > 0:
                countdown = '请在 %d 分钟内完成付款' % order['countdown_minutes']
            if not countdown:
                exp = clean(order.get('expire_time') or order.get('auto_cancel_at'))
                if exp:
                    countdown = '请在 %s 前完成付款' % exp
            if countdown:
                order_extra.append('关单倒计时：%s' % countdown)
        urgent = [text for text in order_extra if text.startswith('关单倒计时')]
        goods = [clean(item.get('title') or item.get('name') or item.get('goods_name')) for item in raw_items if isinstance(item, dict)]
        thumb = re.search(r'<img [^>]*>', rows_html)
        rows_html = re.sub(r'<img [^>]*>', '', rows_html)  # 照片只在左边放一张
        store = clean(order.get('store_name') or order.get('shop_name'))
        btns = []
        if pay_url:
            btns.append(button(pay_url, '去付款', True))
        if order_url:
            btns.insert(0, button(order_url, '订单详情'))
        said = (goods[0] + (' 等 %d 款' % len(goods) if len(goods) > 1 else '') if goods and goods[0] else masked_sn)
        due = ''.join('<small>%s</small>' % escape(fixed_deadline(text.split('：', 1)[1])) for text in urgent)
        spec = clean(raw_items[0].get('spec')) if len(raw_items) == 1 and isinstance(raw_items[0], dict) else ''
        count = sum(item['quantity'] for item in raw_items if isinstance(item, dict) and type(item.get('quantity')) is int)
        lines_html = [said, '，'.join(text for text in (spec, '共 %d 件' % count if count else '', store) if text), '，'.join(text for text in (created[:16], '单号 ' + masked_sn) if text)]
        bodies.append('<li class="order"><div class="thumb" aria-hidden="true">%s</div><div><h3>%s%s</h3>%s</div>%s%s<div class="acts">%s</div></li>' % (
            thumb.group(0) if thumb else '', escape(status_label), due, ''.join('<p>%s</p>' % escape(text) for text in lines_html if text),
            card_kit.yen(amount) if amount else '<span></span>', rows_html if len(raw_items) > 1 else '', ''.join(btns)))
        summary_bits = [status_label] + ([created] if created else []) + ([amount] if amount else [])
        md_lines.append('- **订单 %s**（%s）' % (md(masked_sn), ' · '.join(md(b) for b in summary_bits)))
        for x in order_extra:
            md_lines.append('  - %s' % md(x))
        for line in item_md[:3]:
            md_lines.append('  ' + line)
        link_bits = []
        if order_url:
            link_bits.append('[订单详情](%s)' % order_url)
        if pay_url:
            link_bits.append('[去付款](%s)' % pay_url)
        if link_bits:
            md_lines.append('  入口：' + ' ｜ '.join(link_bits))
    if not bodies:
        return 0, '', ''
    if total_count > len(bodies):
        list_url = mobile_navigation_url(buyer_origin + '/pages/mine/order/list')
        md_lines.append('')
        md_lines.append('仅展示最近 %d 笔（共 %d 笔，进行中订单优先） · [查看全部订单](%s)' % (len(bodies), total_count, list_url))
        footer = button(list_url, '查看全部 %d 笔订单' % total_count)
    md_out = '\n'.join(md_lines).rstrip() + '\n'
    fragment = STYLE + card('订单', '<ul class="orders">%s</ul>' % ''.join(bodies), '共 %d 笔' % total_count, footer)
    html_out = '' if fmt == 'md' else (page(fragment, '我的订单') if fmt == 'html' else fragment)
    return len(visible_orders), md_out, html_out
