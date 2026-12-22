"""Read-only renderers for public commerce projections. No business requests or body parsing."""
from decimal import Decimal, InvalidOperation, localcontext
import html
import re
from urllib.parse import urlsplit, urlunsplit, quote, parse_qsl, urlencode
import cards
import commerce_ui

STYLE = '''<style>
.fm-commerce{--fg:var(--color-text-primary,#2a2724);--fg-2:var(--color-text-secondary,#6f6a63);--fg-3:var(--color-text-secondary,#8f897f);--line:var(--color-border-tertiary,#e4dfd7);--line-soft:var(--color-border-tertiary,#f0ebe4);--fill:var(--color-background-secondary,#f8f5f1);--skin:var(--color-background-secondary,#f4f0ec);--surface:var(--color-background-primary,#fff);--accent:#3c6470;--accent-bg:#edf3f4;--accent-line:#cfdde0;--warn:#7d5c2c;--warn-bg:#fbf6ea;--warn-line:#ebe0c4;display:block;max-width:560px;margin:0 0 12px;color:var(--fg);background:var(--surface);border:1px solid var(--line);border-radius:10px;overflow:hidden;font:14px/1.6 var(--font-sans,system-ui,-apple-system,"Segoe UI",sans-serif);font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.fm-commerce *{box-sizing:border-box}.fm-commerce p{margin:8px 0}.fm-commerce a{color:inherit;text-decoration:none}.fm-commerce a:focus-visible,.fm-commerce summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.fm-commerce .hd{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:14px 16px 12px}.fm-commerce h2{margin:0;font-size:15px;line-height:1.35;font-weight:600}.fm-commerce .meta{font-size:12px;color:var(--fg-3)}
.fm-commerce .status{font-size:12px;line-height:1.4;color:var(--accent);background:var(--accent-bg);border:1px solid var(--accent-line);border-radius:999px;padding:2px 9px}
.fm-commerce .body{padding:2px 16px 12px}.fm-commerce .product{display:grid;grid-template-columns:40px minmax(0,1fr) auto;gap:12px;align-items:center;padding:12px 0;border-top:1px solid var(--line-soft)}.fm-commerce .product:first-child{border-top:0}.fm-commerce .thumb{width:40px;height:48px;border-radius:6px;background:var(--skin);display:grid;place-items:center;overflow:hidden;font-size:11px;color:var(--fg-3)}.fm-commerce .thumb img{display:block;width:100%;height:100%;object-fit:contain}.fm-commerce .product b{display:block;font-size:13px;font-weight:600;line-height:1.45}.fm-commerce .price{font-size:13px;color:var(--fg-2);white-space:nowrap}
.fm-commerce .sub{font-size:12px;color:var(--fg-3)}.fm-commerce .h3{margin:14px 0 8px;font-size:12px;color:var(--fg-2)}.fm-commerce .fees{border-top:1px solid var(--line-soft)}.fm-commerce .line{display:flex;justify-content:space-between;gap:12px;padding:7px 0;font-size:13px;color:var(--fg-2)}.fm-commerce .line.sum{border-top:1px solid var(--line);margin-top:4px;padding-top:11px;color:var(--fg)}.fm-commerce .sum b:last-child{font-size:22px;font-weight:600}
.fm-commerce .note{margin:12px 0 2px;padding:9px 12px;border-radius:6px;background:var(--warn-bg);border:1px solid var(--warn-line);color:var(--warn);font-size:12px}.fm-commerce .foot{display:flex;flex-wrap:wrap;gap:8px;padding:12px 16px;border-top:1px solid var(--line-soft);background:var(--fill)}.fm-commerce .button{display:inline-flex;align-items:center;padding:7px 12px;border-radius:6px;border:1px solid var(--line);background:var(--surface);font-size:12px;line-height:1.4}.fm-commerce .button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.fm-commerce .event{padding:2px 0 14px 18px;border-left:1px solid var(--line);font-size:13px}.fm-commerce details{border-top:1px solid var(--line-soft);padding:10px 0 2px}.fm-commerce summary{cursor:pointer;font-size:12px;color:var(--fg-2)}.fm-commerce .product.cart{grid-template-columns:18px 40px minmax(0,1fr) auto}.fm-commerce .tick{width:18px;height:18px;border-radius:5px;display:grid;place-items:center;font-size:11px;line-height:1;background:var(--accent);color:#fff;border:1px solid var(--accent)}.fm-commerce .tick.off{background:transparent;border-color:var(--line);color:var(--fg-3)}.fm-commerce .product.unselected{opacity:.55}.fm-commerce .product.unselected b{font-weight:500}.fm-commerce .product.invalid{opacity:.52;filter:grayscale(.45)}.fm-commerce .product.invalid b{font-weight:500}.fm-commerce .invalid-tag{display:inline-block;margin-right:5px;padding:1px 5px;border-radius:4px;background:var(--fill);border:1px solid var(--line);color:var(--fg-2);font-size:11px;font-weight:500}.fm-commerce .invalid-hd{margin:12px 0 2px;padding-top:10px;border-top:1px dashed var(--line);font-size:12px;color:var(--fg-2);font-weight:600}.fm-commerce .legend{padding:0 0 10px;font-size:12px;color:var(--fg-3)}
@media(prefers-color-scheme:dark){.fm-commerce{--fg:var(--color-text-primary,#e8e3db);--fg-2:var(--color-text-secondary,#aaa399);--fg-3:var(--color-text-secondary,#8c867d);--line:var(--color-border-tertiary,#3b3733);--line-soft:var(--color-border-tertiary,#322e2b);--fill:var(--color-background-secondary,#2e2a27);--skin:var(--color-background-secondary,#37322e);--surface:var(--color-background-primary,#252220);--accent:#9fc2ca;--accent-bg:#26343a;--accent-line:#38505a;--warn:#dcc28f;--warn-bg:#332c1f;--warn-line:#4a3f2a}.fm-commerce .button.primary{color:#1d2528}}
</style>'''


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


def card(title, state, body, footer=''):
    return '<article class="fm-commerce"><div class="hd"><h2>%s</h2>%s</div><div class="body">%s</div>%s</article>' % (escape(title), '<span class="status">%s</span>' % escape(state) if state else '', body, '<footer class="foot">%s</footer>' % footer if footer else '')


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
        image = '<img src="%s" alt="">' % escape(images[i]['thumbnail']) if images[i].get('thumbnail') and fmt != 'md' else '暂无图'
        if cart:
            price_html = '<span class="price">%s</span>' % (subtotal or price or '待确认')
            checked = bool(item.get('checked')) and not is_invalid
            tick = '<span class="tick off" aria-hidden="true">×</span>' if is_invalid else '<span class="tick%s" aria-hidden="true">%s</span>' % ('' if checked else ' off', '\u2713' if checked else '\u25CB')
            if is_invalid:
                row_class = 'product cart invalid'
                label = '已失效'
                title_html = '<span class="invalid-tag">已失效</span>%s' % escape(title)
            else:
                row_class = 'product cart' + ('' if checked else ' unselected')
                label = '已选中' if checked else '未选中'
                title_html = escape(title)
            row_html = (
                '<div class="%s" title="%s">%s<div class="thumb" aria-hidden="true">%s</div><div><b>%s</b><div class="sub">%s</div></div>%s</div>'
                % (row_class, label, tick, image, title_html, escape(' · '.join(bits)), price_html)
            )
            line_md = '- %s：%s' % (md(title), md(' · '.join(bits)))
            if is_invalid:
                invalid_rows.append(row_html)
                invalid_lines.append(line_md)
            else:
                valid_rows.append(row_html)
                valid_lines.append(line_md)
        else:
            price_html = '<span class="price">%s</span>' % (price or '待确认') if price else ''
            valid_rows.append('<div class="product"><div class="thumb" aria-hidden="true">%s</div><div><b>%s</b><div class="sub">%s</div></div>%s</div>' % (image, escape(title), escape(' · '.join(bits)), price_html))
            valid_lines.append('- %s：%s' % (md(title), md(' · '.join(bits))))
    body = ''.join(valid_rows[:3])
    if len(valid_rows) > 3:
        body += '<details><summary>展开另外 %s 款商品</summary>%s</details>' % (len(valid_rows) - 3, ''.join(valid_rows[3:]))
    lines = list(valid_lines)
    if invalid_rows:
        body += '<div class="invalid-hd">失效商品（%d 款，不可结算）</div>%s' % (len(invalid_rows), ''.join(invalid_rows))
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
            bodies.append(card(title, '待核实', '<p>%s</p>' % message))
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
            bodies.append(card(title, summary, '<p>暂无售后记录。</p>' if not records else ''))
            texts.append('## 售后列表\n\n' + summary + ('\n\n暂无售后记录。' if not records else ''))
            if records:
                body, text, links = render_documents([{'value': r} for r in records], 'after_sale', fmt, budget)
                bodies.append(body); texts.append(text); public_links.extend(links)
            continue
        body, lines = product_rows(value.get('items', []), fmt, budget)
        log_body, log_lines = '', []
        terminal_checkout = kind == 'checkout' and clean(value.get('checkout_status')).lower() in ('canceled', 'cancelled', 'completed')
        preview_checkout = kind == 'checkout' and clean(value.get('mode')).lower() == 'preview'
        paid_checkout = kind == 'checkout' and clean(value.get('payment_status')).lower() == 'paid'
        hide_payment_action = terminal_checkout or preview_checkout or paid_checkout
        if kind == 'checkout':
            payment = {'paid': '已付款', 'unpaid': '待付款', 'cancelled': '已取消', 'refunded': '已退款'}.get(value.get('payment_status'), '支付待核实')
            state = '预览' if preview_checkout else payment
            amounts = value.get('amounts') if isinstance(value.get('amounts'), dict) else {}
            fees = [(label, money(amounts.get(key)) or '待确认', key == 'total') for key, label in (('goods', '商品金额'), ('discount', '优惠'), ('shipping', '运费'), ('total', '应付金额')) if key == 'total' or money(amounts.get(key)) is not None]
            if value.get('checkout_status'):
                checkout_state = {'not_ready_for_payment': '信息待完善', 'ready_for_payment': '可提交结算',
                                  'in_progress': '处理中', 'completed': '结算已完成', 'canceled': '已取消',
                                  'cancelled': '已取消', 'authentication_required': '待验证'}.get(value['checkout_status'], '待核实')
                lines.insert(0, '结算状态：' + checkout_state)
                body += '<div class="sub">结算状态：%s</div>' % checkout_state
                if terminal_checkout and not paid_checkout:
                    state = checkout_state
                    body += '<div class="sub">支付状态：%s</div>' % ('未支付' if value.get('payment_status') == 'unpaid' else payment)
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
                body += '<div class="sub">%s</div>' % escape(item_meta)
                lines.append(item_meta)
            if preview_checkout:
                note = '当前为结算确认预览，尚未创建订单，请确认摘要后再提交。'
            elif value.get('payment_status') == 'unpaid' and not hide_payment_action:
                note = '请前往收银台完成付款。'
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
                    body += '<div class="sub">%s：%s</div>' % (label, escape(field))
            logs = value.get('logs') if isinstance(value.get('logs'), list) else []
            if logs:
                log_body += '<h3 class="h3">处理记录</h3>'
                log_lines.append('### 处理记录')
                for log in logs:
                    if isinstance(log, dict):
                        event = ' · '.join(commerce_ui.mask_text_identifiers(clean(log.get(k))) for k in ('message', 'status', 'occurred_at') if clean(log.get(k)))
                        log_body += '<div class="event">%s</div>' % escape(event)
                        log_lines.append('- ' + md(event))
            note = ' '.join(clean(v) for v in value.get('next_actions', []) if isinstance(v, str)) if isinstance(value.get('next_actions'), list) else ''
        fee_rows = []
        for label, amount, total in fees:
            tag = 'b' if total else 'span'
            fee_rows.append('<div class="line%s"><%s>%s</%s><%s>%s</%s></div>' % (' sum' if total else '', tag, label, tag, tag, amount, tag))
        body += '<div class="fees">' + ''.join(fee_rows) + '</div>'
        lines.extend('%s：%s' % (label, amount) for label, amount, _ in fees)
        body += log_body
        lines.extend(log_lines)
        if note:
            body += '<div class="note">%s</div>' % escape(note)
            lines.append('> 下一步：' + md(note))
        links = [link for link in navigation(value.get('links')) if kind != 'checkout' or link[2] != 'checkout']
        filtered_payment = terminal_checkout and any(rel == 'payment' for _, _, rel in links)
        if hide_payment_action:
            links = [link for link in links if link[2] != 'payment']
        has_payment_link = kind == 'checkout' and any(rel == 'payment' for _, _, rel in links)
        public_links.extend(links)
        footer = ''.join('<a class="button%s" href="%s" target="_blank" rel="noopener noreferrer">%s ↗</a>' % (' primary' if rel == 'payment' else '', escape(url), label) for label, url, rel in links)
        lines.extend('[%s](%s)' % (label, quote(url, safe=':/?=&%#@+;,~')) for label, url, _ in links)
        if has_payment_link:
            disclaimer = '页面信息以打开后的实时展示为准。'
            body += '<p class="sub">%s</p>' % disclaimer
            lines.append(disclaimer)
        elif not links and not preview_checkout and not paid_checkout:
            message = '该结算已结束，暂无可用的详情入口。' if filtered_payment else '暂未取得可用入口。'
            body += '<p class="sub">%s</p>' % message
            lines.append(message)
        bodies.append(card(title, state, body, footer))
        texts.append('## %s\n\n**状态：** %s\n\n%s' % (md('售后' if kind == 'after_sale' else title), md(state), '\n\n'.join(lines)))
    return ''.join(bodies), '\n\n'.join(texts) + '\n', public_links


def render(documents, kind, fmt, budget):
    body, markdown, links = render_documents(documents, kind, fmt, budget)
    fragment = STYLE + body
    return (markdown if fmt == 'md' else page(fragment, '结算' if kind == 'checkout' else '售后') if fmt == 'html' else fragment), links


def render_cart(value, fmt='md', budget=None):
    budget = budget or cards.ImageBudget()
    items = value.get('items') if isinstance(value, dict) else None
    valid = isinstance(value, dict) and value.get('status') == 'current' and isinstance(items, list) and len(items) <= 500
    valid = valid and all(isinstance(i, dict) and isinstance(i.get('sku_id'), str) and i['sku_id'] and type(i.get('quantity')) is int and 0 <= i['quantity'] <= 9007199254740991 and type(i.get('checked')) is bool for i in items)
    if not valid:
        message = '购物车状态正在更新或暂不可用。操作可能已生效，请先查询确认，避免重复操作。'
        body, markdown, status = '<p>%s</p>' % message, message + '\n', 'unavailable'
    else:
        status = 'current'
        if not items:
            body, markdown = '<p>购物车为空。</p>', '购物车为空。\n'
        else:
            selected = [i for i in items if i['checked']]
            summary = '已选 %s 款 / %s 件 · 全车 %s 款 · %s 件' % (len(selected), sum(i['quantity'] for i in selected), len(items), sum(i['quantity'] for i in items))
            rows, lines = product_rows(items, fmt, budget, cart=True)
            unselected = [i for i in items if not i['checked']]
            extra = (' · 未选 %s 款' % len(unselected)) if unselected else ''
            body = ('<div class="fees"><div class="line"><b>已选 %s 款 / %s 件</b><span class="sub">全车 %s 款 · %s 件%s</span></div></div>'
                    '<div class="legend">\u2713 已选中参与结算　\u25CB 未选中</div>%s') % (
                len(selected), sum(i['quantity'] for i in selected), len(items), sum(i['quantity'] for i in items), extra, rows)
            markdown = '## 购物车\n\n%s\n\n%s\n' % (summary, '\n'.join(lines))
    links = navigation([{'rel': 'cart', 'href': value.get('cart_url')}]) if valid else []
    footer = ''.join('<a class="button" href="%s" target="_blank" rel="noopener noreferrer">%s ↗</a>' % (escape(url), label) for label, url, _ in links)
    markdown += ''.join('\n[%s](%s)\n' % (label, quote(url, safe=':/?=&%#@+;,~')) for label, url, _ in links)
    fragment = STYLE + card('购物车', '' if valid else '待核实', body, footer)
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
    bodies, md_lines = [], ['## 我的订单' + title_suffix, '']
    for order in visible_orders:
        sn = clean(order.get('order_sn') or order.get('sn'))
        if not sn:
            continue
        raw_status = clean(order.get('status') or order.get('order_status')).upper()
        status_label = clean(order.get('status_label')) or ORDER_STATUS_LABELS.get(raw_status, raw_status or '状态未知')
        created = clean(order.get('created_at') or order.get('create_time'))
        store = clean(order.get('store_name') or order.get('shop_name'))
        meta_bits = []
        if created:
            meta_bits.append('下单时间：%s' % created)
        if store:
            meta_bits.append('店铺：%s' % store)
        meta_html = ('<div class="sub">%s</div>' % escape(' · '.join(meta_bits))) if meta_bits else ''
        raw_items = order.get('items') if isinstance(order.get('items'), list) else []
        rows_html, item_md = product_rows(raw_items, fmt, budget, cart=False)
        amount = money(order.get('payable_amount') or order.get('payable') or order.get('total_amount'), major=True)
        amt_label = '应付金额' if raw_status == 'UNPAID' else '订单金额'
        fee_html = ('<div class="fees"><div class="line sum"><b>%s</b><b>%s</b></div></div>' % (amt_label, escape(amount))) if amount else ''
        order_url = mobile_navigation_url(order.get('order_url') or (buyer_origin + '/pages/mine/order/detail?sn=' + quote(sn, safe='')))
        pay_url = mobile_navigation_url(order.get('payment_url') or (buyer_origin + '/pages/mine/payment/payOrder?order_sn=' + quote(sn, safe=''))) if raw_status == 'UNPAID' else None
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
        extra_html = ''.join('<div class="sub">%s</div>' % escape(x) for x in order_extra)
        btns = []
        if pay_url:
            btns.append('<a class="button primary" href="%s" target="_blank" rel="noopener noreferrer">打开收银台 ↗</a>' % escape(pay_url))
        if order_url:
            btns.append('<a class="button" href="%s" target="_blank" rel="noopener noreferrer">打开订单详情 ↗</a>' % escape(order_url))
        bodies.append(card('订单 ' + masked_sn, status_label, meta_html + rows_html + extra_html + fee_html, ''.join(btns)))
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
        bodies.append(
            '<div class="fm-commerce"><div class="body"><div class="sub">仅展示最近 %d 笔（共 %d 笔，进行中订单优先）</div></div>'
            '<footer class="foot"><a class="button" href="%s" target="_blank" rel="noopener noreferrer">查看全部订单 ↗</a></footer></div>'
            % (len(bodies), total_count, escape(list_url))
        )
    md_out = '\n'.join(md_lines).rstrip() + '\n'
    fragment = STYLE + ''.join(bodies)
    html_out = '' if fmt == 'md' else (page(fragment, '我的订单') if fmt == 'html' else fragment)
    return len(visible_orders), md_out, html_out
