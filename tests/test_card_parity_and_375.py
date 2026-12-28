"""Wave 2 UI verification: DSH-parity single-card SPA, all 8 frontend pitfalls,
375px layout invariants, zero-token leakage, non-WorkBuddy static zero-JS, and JS syntax check.
"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
sys.path.insert(0, str(SCRIPTS))

import card_kit  # noqa: E402
import card_study  # noqa: E402
import card_views  # noqa: E402
import cards  # noqa: E402
import outside  # noqa: E402


class SingleCardShellAndSecurityTests(unittest.TestCase):
    def test_build_single_card_shell_and_safe_json_escaping(self):
        payload = card_views.recommendations_state(
            [{
                'rank': 1,
                'goods_id': 'G100',
                'sku_id': 'S100',
                'title': '测试</script><img src=x onerror=alert(1)>面膜',
                'price': '59.9',
                'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=G100&skuId=S100',
                'thumbnail': 'https://g.search2.alicdn.com/img/bao/uploaded/i4/i3/1/a.jpg?foo=1',
                'hit_tags': ['温和保湿'],
                'dimensions': ['净含量 200g'],
            }],
            summary='推荐 1 款',
            shared=('百元内',),
        )
        # Ensure alicdn normalization in state payload
        self.assertEqual(payload['items'][0]['image'], 'https://img.alicdn.com/bao/uploaded/i3/1/a.jpg')

        state = card_kit.build_single_card_state(
            'recommendations',
            payload,
            rev=2,
            turn_id='t-2',
            live_base='http://127.0.0.1:43210/secretkey/',
            environment='pre',
            mcp_signed=True,
            a2a_signed=True,
            member_tail='9876',
        )
        html = card_kit.build_single_card_shell(state, title='筛电购物')
        self.assertTrue(html.startswith('<!doctype html>'))
        self.assertIn('<script id="sd-initial-state" type="application/json">', html)
        self.assertIn('id="sd-root"', html)
        # Must escape </script> inside JSON state so script tag cannot break out
        match = re.search(
            r'<script id="sd-initial-state" type="application/json">(.*?)</script>',
            html,
            re.S,
        )
        self.assertIsNotNone(match)
        raw_json = match.group(1)
        self.assertNotIn('</script>', raw_json.lower())
        self.assertNotIn('<img', raw_json.lower())
        parsed = json.loads(raw_json)
        self.assertEqual(parsed['rev'], 2)
        self.assertEqual(parsed['view'], 'recommendations')
        self.assertEqual(parsed['payload']['items'][0]['goods_id'], 'G100')

    def test_zero_token_leakage_in_single_card_shell(self):
        dirty = {
            'rev': 1,
            'view': 'welcome',
            'payload': {
                'title': '筛电',
                'access_token': 'AT_SECRET_VALUE',
                'refresh_token': 'RT_SECRET_VALUE',
                'device_code': 'DC_SECRET_VALUE',
                'delegation_id': 'DEL_SECRET_VALUE',
                'nested': [{'cookie': 'SID=SECRET', 'authorization_binding': 'BIND_SECRET', 'ok': 'visible'}],
            },
            'token': 'TOP_SECRET',
        }
        html = card_kit.build_single_card_shell(dirty)
        for leak in ('AT_SECRET_VALUE', 'RT_SECRET_VALUE', 'DC_SECRET_VALUE', 'DEL_SECRET_VALUE', 'SID=SECRET', 'BIND_SECRET', 'TOP_SECRET'):
            self.assertNotIn(leak, html)
        self.assertIn('visible', html)

    def test_all_seven_state_payload_builders(self):
        w = card_views.welcome_state('欢迎', '简介', [('买面膜', '补水')])
        self.assertEqual(w['tries'], [['买面膜', '补水']])

        r = card_views.recommendations_state([{'title': 'A包', 'price': '199', 'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=111111&skuId=222222'}])
        self.assertEqual(r['items'][0]['goods_id'], '111111')
        self.assertEqual(r['items'][0]['sku_id'], '222222')

        d = card_study.detail_state({'title': '单品', 'price': '99', 'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=111111&skuId=222222', 'now': '50g', 'params': [('基础', [('净含量', '50g')])]})
        self.assertEqual(d['goods_id'], '111111')
        self.assertIn(['净含量', '50g'], d['params'])

        c = card_views.compare_state([
            {'title': '甲', 'price': '100', 'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=111111&skuId=222222', 'image': '', 'unit_price': '', 'reason': '轻', 'caveat': '', 'good': [], 'samples': [], 'facts': [('重量', '300g')]},
            {'title': '乙', 'price': '120', 'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=333333&skuId=444444', 'image': '', 'unit_price': '', 'reason': '大', 'caveat': '', 'good': [], 'samples': [], 'facts': [('重量', '500g')]},
        ])
        self.assertEqual(len(c['items']), 2)
        self.assertEqual(c['items'][0]['front_facts'][0][0], '重量')

        cand = outside.candidates_state([
            {'title': '站外A', 'shop': '淘宝', 'price': '100', 'url': 'https://item.taobao.com/item.htm?id=1', 'open': '打开商品页', 'image': 'https://g.search3.alicdn.com/img/bao/uploaded/i2/foo.jpg', 'code': ''},
            {'title': '站外B', 'shop': '京东', 'price': '220', 'url': 'https://item.jd.com/2.html', 'open': '打开商品页', 'image': '', 'code': ''},
        ])
        self.assertEqual(cand['items'][0]['image'], 'https://img.alicdn.com/bao/uploaded/foo.jpg')
        self.assertIn('差得比较多', cand['warning'])

        ana = card_study.analysis_state({
            'in_stock': True,
            'title': '牛肉干',
            'summary': '高蛋白属实，值得买',
            'version': '100g',
            'price': '68',
            'price_summary': '68元',
            'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=111111&skuId=222222',
            'image': '',
            'pros': ['蛋白高'],
            'cons': ['钠偏高'],
            'depuffs': [('高蛋白', '属实：达标[1]')],
            'facts': [],
            'caveat': '控制盐分',
            'citations': [{'index': 1, 'title': '标准', 'kind': 'REGULATORY'}],
        })
        self.assertTrue(ana['in_stock'])
        self.assertEqual(ana['depuffs'][0]['stamp'], '属实')

        sc = card_kit.standalone_commerce_state('cart', title='购物车', summary='请查看')
        self.assertEqual(sc['kind'], 'cart')


class NonWorkBuddyZeroScriptTests(unittest.TestCase):
    def test_static_cards_contain_zero_script_tags(self):
        token = card_kit.LIVE.set(None)
        try:
            items = [
                {'title': '甲包', 'price': '188', 'rank': 1, 'url': 'https://m.filtalgo.com/1', 'reason': '轻便', 'hit_tags': ['轻'], 'caveat': '肩带窄', 'dimensions': ['容量 20L']},
                {'title': '乙包', 'price': '218', 'rank': 2, 'url': 'https://m.filtalgo.com/2', 'reason': '大容量', 'hit_tags': ['防水'], 'caveat': '略重', 'dimensions': ['容量 28L']},
            ]
            rec_html = cards.render_widget(items, {}, 'auto', images=False)
            cmp_html = card_views.compare([
                {'title': '甲包', 'image': '', 'price': '188', 'unit_price': '', 'url': 'https://m.filtalgo.com/1', 'reason': '轻', 'caveat': '窄', 'good': ['轻'], 'samples': [], 'facts': [('容量', '20L')]},
                {'title': '乙包', 'image': '', 'price': '218', 'unit_price': '', 'url': 'https://m.filtalgo.com/2', 'reason': '大', 'caveat': '重', 'good': ['防水'], 'samples': [], 'facts': [('容量', '28L')]},
            ])
            wel_html = card_views.welcome('筛电', '帮你挑好东西', [('推荐双肩包', '通勤')])
            cand_html = outside.card([{'title': '站外商品', 'shop': '淘宝', 'price': '99', 'url': 'https://item.taobao.com/item.htm?id=123456', 'open': '打开商品页', 'image': ''}])
            ana_html = card_study.analysis({
                'in_stock': True, 'title': '牛肉干', 'summary': '高蛋白属实', 'version': '100g',
                'price': '68', 'price_summary': '68元', 'url': 'https://m.filtalgo.com/1', 'image': '',
                'pros': ['高蛋白'], 'cons': ['偏咸'], 'depuffs': [('高蛋白', '属实')],
                'facts': ['营养成分表（每100g）：能量 2055kJ、蛋白质 67.5g、钠 478mg'],
                'caveat': '少吃', 'citations': [{'index': 1, 'title': '国标', 'kind': 'REGULATORY'}],
            })
            for page in (rec_html, cmp_html, wel_html, cand_html, ana_html):
                self.assertNotIn('<script', page.lower())
            # 375px static fixes present in card_views & card_study CSS
            self.assertIn('grid-template-columns:repeat(auto-fit,minmax(96px,1fr))', ana_html)
            self.assertIn('@container(max-width:520px)', cmp_html)
        finally:
            card_kit.LIVE.reset(token)


class FrontendParityAnd8PitfallsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_path = SCRIPTS / 'card_app.txt'
        cls.css_path = SCRIPTS / 'card_style.txt'
        cls.app = cls.app_path.read_text(encoding='utf-8')
        cls.css = cls.css_path.read_text(encoding='utf-8')

    def test_size_budgets_and_no_external_cdn(self):
        self.assertLessEqual(self.app_path.stat().st_size, 165 * 1024, 'card_app.txt must be <= 165 KB')
        self.assertLessEqual(self.css_path.stat().st_size, 45 * 1024, 'card_style.txt must be <= 45 KB')
        combined = (self.app + '\n' + self.css).lower()
        for forbidden in ('cdn.jsdelivr', 'unpkg.com', 'cdnjs.cloudflare', 'fonts.googleapis', 'api.qrserver', 'chart.googleapis'):
            self.assertNotIn(forbidden, combined)

    def test_pitfall_1_alicdn_rewrite_and_no_referrer(self):
        self.assertRegex(self.app, r'g\\\.search\\d\*\\\.alicdn\\\.com')
        self.assertIn('img.alicdn.com', self.app)
        self.assertIn('referrerpolicy="no-referrer"', self.app)
        self.assertEqual(
            outside._picture('https://g.search4.alicdn.com/img/bao/uploaded/i1/i2/pic.jpg?x=1'),
            'https://img.alicdn.com/bao/uploaded/i2/pic.jpg_300x300.jpg',
        )

    def test_pitfall_2_electron_safe_customer_service_and_deduped_entry(self):
        # Issue #1: NEVER pre-open window.open('about:blank') (triggers Windows "about" protocol dialog in Electron)
        self.assertNotIn("window.open('about:blank'", self.app)
        self.assertIn("res?.needs_agent_auth || res?.status === 'needs_agent_auth'", self.app)
        self.assertIn('粘贴到对话发给助手获取客服授权', self.app)
        self.assertNotIn('class="service-fallback"', self.app)
        self.assertIn('问商家 ↗', self.app)
        self.assertIn("csfb: '',", self.app)
        # Issue #4: standalone customer_service card renders ONE button (no duplicate 在筛电打开 ↗ or 点此直接打开商家客服)
        cs_start = self.app.index("} else if (sh.stage === 'customer_service') {")
        cs_end = self.app.index("} else if (sh.stage === 'address_form') {", cs_start)
        cs_block = self.app[cs_start:cs_end]
        self.assertIn('打开商家客服 ↗', cs_block)
        self.assertIn('获取商家客服', cs_block)
        self.assertNotIn('在筛电打开 ↗', cs_block)
        self.assertNotIn('点此直接打开商家客服', cs_block)
        # Order detail has both 问商家 (upgraded in-place to 问商家 ↗) and 订单详情 ↗; order list upgrades in-place
        self.assertIn('const ordDetailUrl = safeHttps(ord.order_detail_url || ord.order_url || ord.url);', self.app)
        self.assertIn('const ordCsUrl = safeHttps(ord.customer_service_url || parcel.customer_service_url', self.app)
        self.assertIn('sh.serviceFallbackUrl && sh.serviceFallbackOrderSn === sn', self.app)

    def test_pitfall_3_compare_grid_layout_rules(self):
        self.assertIn('.cmp-img', self.css)
        self.assertIn('width:64px;height:64px', self.css)
        self.assertIn('align-items:start', self.css)
        self.assertIn('grid-template-columns:6.8em minmax(0,1fr)', self.css)
        self.assertIn('.cmp-meta .save b{margin-right:6px', self.css)
        self.assertIn('text-align:left', self.css)
        self.assertIn('overflow-wrap:anywhere', self.css)
        self.assertRegex(self.css, r'@media\s*\(max-width:560px\)\{[^}]*\.cmp-grid\{grid-template-columns:1fr\}')

    def test_pitfall_4_analysis_4tab_prototype_and_citation_jump(self):
        self.assertIn("studyTab: 'sides'", self.app)
        self.assertNotIn('<details name=', self.app)
        self.assertIn("state.studyTab = 'sources'", self.app)
        self.assertIn('[data-no="${no}"]', self.app)
        self.assertIn('class="subject', self.app)
        self.assertIn('优点与不足', self.app)
        self.assertIn('查到的事实', self.app)

    def test_pitfall_5_375px_zero_horizontal_scroll_guards(self):
        self.assertIn('overflow-x:clip', self.css)
        self.assertIn('grid-template-columns:repeat(auto-fit,minmax(96px,1fr))', self.css)
        # Android/X5 WebView compatibility: zero @container, zero container-type, zero color-mix()
        self.assertNotIn('@container', self.css)
        self.assertNotIn('container-type', self.css)
        self.assertNotIn('color-mix(', self.css)
        self.assertIn('--pill:', self.css)
        self.assertIn('--hot-bg:', self.css)
        # Mobile 2-row top bar + prototype 2-col .trio-card with inline buy button + ultra-narrow <=350px full-width body
        self.assertIn('.sd-brand{flex:1 1 100%;width:100%;flex-wrap:wrap', self.css)
        self.assertIn('.sd-chrome-right{flex:1 1 100%;width:100%;margin-left:0;justify-content:flex-start;gap:6px;flex-wrap:wrap}', self.css)
        self.assertIn('.trio-card{display:grid;grid-template-columns:104px minmax(0,1fr);gap:0 12px;align-items:start', self.css)
        self.assertIn('.trio-photo{grid-column:1;grid-row:1 / span 2;width:104px;height:104px;border-radius:14px}', self.css)
        self.assertIn('.trio-cash-row{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap', self.css)
        self.assertIn('.buy-inline{display:inline-flex', self.css)
        self.assertIn('@media (max-width:350px){.trio-card{grid-template-columns:84px minmax(0,1fr)', self.css)
        self.assertIn('.trio-body{grid-column:1 / -1;grid-row:2;padding-top:2px}', self.css)
        self.assertIn('class="trio-cash-row"', self.app)
        self.assertIn('buy buy-inline', self.app)
        self.assertIn("cardEl.querySelectorAll('.buy').forEach", self.app)
        self.assertRegex(self.css, r'@media\s*\(max-width:390px\)\{[^}]*\.region-grid\{grid-template-columns:repeat\(2,minmax\(0,1fr\)\)\}')
        # v3.1.1 polish: sleek elevated snackbar .sd-toast (no 999px giant circle), mobile 4-tab fit, offline isOrders UI
        self.assertIn('--toast-bg:', self.css)
        self.assertRegex(self.css, r'\.sd-toast\{[^}]*border-radius:14px')
        self.assertNotRegex(self.css, r'\.sd-toast\{[^}]*border-radius:999px')
        self.assertIn('.mc-tabs{gap:2px;justify-content:space-between}', self.css)
        self.assertIn('.mc-tabs button{padding:8px 6px 10px;font-size:13.5px}', self.css)
        self.assertIn('.mc-tabs button{padding:8px 4px 10px;font-size:12.5px}', self.css)
        self.assertIn("const isOrders = p.kind === 'orders';", self.app)
        self.assertIn('订单详情 ↗', self.app)
        self.assertIn('去付款 ↗', self.app)
        self.assertIn('cmdText.length > 22', self.app)
        self.assertIn('本地服务已断开，请直接回复对话继续', self.app)
        # v3.1.2 unified M-site login link (no split PC web login)
        self.assertIn('打开筛电登录页 ↗', self.app)
        self.assertNotIn('电脑网页登录', self.app)
        self.assertNotIn('手机/H5 登录', self.app)
        # QA 12-28 Track B: plain add-to-cart toast + toast button reset + findOrd image/spec preservation
        self.assertIn("showToast('已加入购物车');", self.app)
        self.assertNotIn("showToast('已加入购物车', { label:", self.app)
        self.assertIn('.sd-toast button{background:none;border:0;padding:0;font:inherit;cursor:pointer;', self.css)
        self.assertIn('const img = it?.image || it?.thumbnail || hit.image || hit.thumbnail || \'\';', self.app)

    def test_pitfall_6_single_screen_sheet_and_qr_cap(self):
        # Branch B uses full-width .mc-page independent trade cards (no floating .sd-basket/.sd-veil overlay) + QR cap
        self.assertNotIn('.sd-basket{', self.css)
        self.assertNotIn('.sd-veil{', self.css)
        self.assertIn('.mc-page{', self.css)
        self.assertIn('.mc-two{', self.css)
        self.assertIn('grid-template-columns:1.15fr 1fr', self.css)
        self.assertIn('min(208px,45dvh)', self.css)

    def test_pitfall_7_reduced_motion_css_and_js(self):
        self.assertIn('@media (prefers-reduced-motion:reduce)', self.css)
        self.assertIn("matchMedia('(prefers-reduced-motion: reduce)')", self.app)
        self.assertIn("REDUCED() ? 'instant' : 'smooth'", self.app)

    def test_pitfall_8_local_svg_qr_and_dsh_parity_features(self):
        self.assertIn("qrcode(0, 'M')", self.app)
        self.assertIn('renderQrSvg', self.app)
        # Phase 1 六期原型 3-col .trio + in-place expand + silent prefetch + CartSheet + SSE/Poll + wantAdd guard
        for token in (
            'trioOpen',
            'renderTrioCard',
            'renderTrioStrip',
            'renderExpandedCard',
            'patchExpandedSections',
            'prefetchRecommendations',
            'spuPending',
            'skuPending',
            '选规格',
            '问问它',
            '可粘贴到左侧对话继续提问',
            'EventSource(',
            'sseErrors >= 2',
            'state?since=',
            'bypass_cache: Boolean(bypassCache)',
            'fetchSku(want.skuId, want.goodsId, true, true)',
            '未加购',
            '实际到账：尚未确认',
            '去筛电填快递单号',
            'sd-a2a-banner',
            '本地服务已断开',
            'sku?.trust?.return_status',
            'sku?.trust?.delivery_promise',
            'sku?.trust?.approved_brand',
            'v?.uneasy',
            'v.other_spec',
            "['AUTH_EXPIRED', 'AUTH_DENIED', 'AUTH_REQUIRED']",
            'order-buy-again',
            'after_sale_apply_info',
            '没读到商家的退货地址，先问问商家',
            "act === 'open-cart'",
        ):
            self.assertIn(token, self.app)
        # Finding #9: .exp-acts must flex-wrap on 375px; zero dead modal overlay
        self.assertIn('.exp-acts{display:flex;flex-wrap:wrap', self.css)
        self.assertNotIn('.sd-overlay{', self.css)
        self.assertNotIn('.sd-detail-shell{', self.css)
        self.assertNotIn('sd-detail-host', self.app)
        # Issue #4: .mc-tabs zero vertical scrollbar & .mc-page zero bounce animation
        self.assertIn('.mc-page{display:grid;gap:14px}', self.css)
        self.assertIn('overflow-x:auto;overflow-y:hidden;scrollbar-width:none', self.css)
        self.assertIn('.mc-tabs::-webkit-scrollbar{display:none}', self.css)
        self.assertIn('.mc-tabs button[aria-selected=true]::after{content:"";position:absolute;left:12px;right:12px;bottom:0;', self.css)
        # Finding #2: brand_id match must not bypass when spuBrandId is present, and approved_brand dict extracts brand_name
        self.assertNotIn('!spuBrandId || !a.brand_id', self.app)
        self.assertIn("typeof rawApproved === 'object' ? (rawApproved.brand_name || rawApproved.name || '')", self.app)
        self.assertIn("'approved_brand' in sku.trust", self.app)
        # Finding #7: mutateCart busy race guard
        self.assertIn('async function mutateCart(skuId, patch) {\nif (state.sheet.busy) return;', self.app)

    def test_hotfix_53_live_race_deck_image_availability_flip_and_detail_parity(self):
        # 1. Startup connecting grace + es.onopen + ready + retry + clickable reconnect + on-click probeOnline
        for token in (
            'connecting: Boolean(',
            '连接中…',
            '本地服务已断开 · 重连',
            'data-chrome="reconnect"',
            'es.onopen =',
            'es.addEventListener(\'ready\'',
            'pingAttempts < 3',
            'schedulePingRetry(450)',
            '正在连接本地服务，以下为当前快照…',
            "!state.online && state.rootTradeKind && !sh.cartLoaded",
            'async function probeOnline(',
            '!(await probeOnline(1200))',
        ):
            self.assertIn(token, self.app)

        # 2. 六期原型 3-col .trio + .sd-face + Electron 37 / Chromium 138 bulletproof plain-block image CSS (zero honeycomb, zero CSS Grid on images)
        self.assertNotIn('data:image/svg+xml', self.css)
        self.assertIn('.sd-face{position:relative;padding:0 20px 20px;border-radius:24px;background:var(--card)', self.css)
        self.assertIn('.trio{display:grid;grid-template-columns:repeat(var(--n,3),minmax(0,1fr));gap:16px;align-items:stretch}', self.css)
        self.assertIn('.trio-photo{position:relative;display:block;width:100%;height:208px;border-radius:16px;overflow:hidden;background:var(--photo)', self.css)
        self.assertIn('.trio-photo img{display:block;width:100%;height:100%;object-fit:cover;border-radius:0;', self.css)
        self.assertIn('.trio-strip{position:relative;flex:none;width:58px;height:320px;border-radius:18px;overflow:hidden', self.css)
        self.assertNotIn('display:grid;grid-template:100%/100%', self.css)
        self.assertNotIn('calc(100% - (100% - var(--half))', self.css)

        # 3. Availability normalization: NEVER leak raw English in_stock
        rec = card_views.recommendations_state([
            {'title': '商品A', 'price': '¥19.9', 'availability': 'in_stock', 'who': '想兼顾舒缓修护、偏爱涂抹式', 'hit_tags': ['保湿补水']},
            {'title': '商品B', 'price': '¥29.9', 'availability': 'low_stock', 'hit_tags': ['舒缓']},
            {'title': '商品C', 'price': '¥39.9', 'availability': 'out_of_stock', 'hit_tags': ['温和']},
            {'title': '商品D', 'price': '¥49.9', 'availability_code': 'off_shelf', 'hit_tags': ['修护']},
        ])
        items = rec['items']
        self.assertEqual(items[0]['availability'], '')
        self.assertFalse(items[0]['sold'])
        self.assertLessEqual(len(items[0]['tag']), 8)
        self.assertEqual(items[1]['availability'], '库存紧张')
        self.assertFalse(items[1]['sold'])
        self.assertEqual(items[2]['availability'], '暂时无货')
        self.assertTrue(items[2]['sold'])
        self.assertEqual(items[3]['availability'], '已下架')
        self.assertTrue(items[3]['sold'])
        self.assertIn('function formatAvailability(', self.app)

        # 4. In-place WAAPI FLIP animations + incremental patch + unified in-place detail page
        for token in (
            'function animateFlipRect(',
            'function openTrioItem(',
            'function closeTrioItem(',
            'function openDetailPage(',
            'function patchTrioCardMeta(',
            'function patchExpandedSections(',
            'function renderExpandedDeep(',
        ):
            self.assertIn(token, self.app)

        # 5. Expanded detail richness + fold-text + standalone cart CTA + crisp QR + tri-state other_spec + Branch B 6-item polish
        for token in (
            'function normalizeDetailParams(',
            '去药监局核对',
            '<details class="fold-text">',
            '<u>展开</u>',
            'voices.rows',
            '<dl class="tail">',
            'det-shot',
            'det-tale',
            '展开商品详情图',
            'data-exp="ask"',
            '在购物车里管理',
            "dimNames.length > 1 ? `<em>",
            'const rec = sku?.record || sku?.regulatory_evidence || item.certificate || null;',
            "typeof r.other_spec === 'boolean' ? r.other_spec : (typeof r.other === 'boolean' ? r.other : null)",
            "typeof v.other_spec === 'boolean' ? v.other_spec : Boolean(spec && curSpecStr && !/^默认(?:规格)?$/.test(curSpecStr)",
            'shape-rendering="crispEdges" stroke="none" stroke-width="0"',
            "const detTitle = spu?.title || item.title || '商品';",
            # Branch B multi-card + real-WorkBuddy polish invariants
            "cardMode: String(boot.cardMode || boot.card_mode || 'multi')",
            'pageStack: []',
            'function hydrateRootTrade(',
            'function bootRootTradeView(',
            'if (isMulti()) return;',
            "document.addEventListener('visibilitychange'",
            '展开全部参数对比',
            '返回对比',
            '返回分析',
            '已复制，去左侧发送',
            'aria-current="page"',
            'function cleanPlainSummary(',
            '请重新启动筛电购物卡片的本地实时服务',
            '已复制 · 去左侧发送',
            'id="sd-study-photo"',
            'const payCache = new Map();',
            'sd_pay_cache_${state.environment}',
            "api('order_pay', { order_sn: sn, checkout_session_id: csIn })",
            'dropPayEntry(',
            'savePayEntry(',
            "sh.stage === 'a2a_auth'",
            'getA2aAuthUrl()',
            '前往完成授权',
            'data-a2a-done="1"',
            '筛电对话授权',
        ):
            self.assertIn(token, self.app)
        self.assertNotIn('class="sd-basket"', self.app)
        self.assertNotIn('class="sd-veil"', self.app)
        self.assertNotIn('class="sd-overlay"', self.app)
        self.assertNotIn("api('study_candidate'", self.app)
        # Branch B card_kit.py multi-card contract
        st_multi = card_kit.build_single_card_state('recommendations', {'items': []})
        self.assertEqual(st_multi['cardMode'], 'multi')
        shell_multi = card_kit.build_single_card_shell(st_multi, title='筛电推荐')
        self.assertIn('sd-multi-card', shell_multi)
        sc = card_kit.standalone_commerce_state('logistics', title='物流', raw_data={'order_sn': 'O123'})
        self.assertEqual(sc['raw_data']['order_sn'], 'O123')
        for css_tok in (
            '.exp-deep{margin-top:14px',
            '.fold-text .cut',
            '.sd-conn-pill',
            '.study .subject.bare{grid-template-columns:minmax(0,1fr)}',
            '.qr-box .qr-svg,.qr-box .qr-svg *{stroke:none;stroke-width:0}',
        ):
            self.assertIn(css_tok, self.css)

    def test_api_actions_align_with_shop_actions(self):
        called = set(re.findall(r"\bapi\('([a-z_]+)'", self.app))
        self.assertGreater(len(called), 15)
        shop_actions_path = SCRIPTS / 'shop_actions.py'
        if shop_actions_path.is_file():
            src = shop_actions_path.read_text(encoding='utf-8')
            defined = set(re.findall(r"'([a-z_]+)':\s*self\._[a-z_]+", src))
            # study_candidate is handled asynchronously by live.py (not shop_actions.py)
            unknown = called - defined - {'study_candidate'}
            self.assertEqual(unknown, set(), f'Unmatched API actions in card_app.txt: {unknown}')

    def test_card_app_js_syntax_and_qr_smoke_via_node(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node not available in PATH')
        with tempfile.TemporaryDirectory() as td:
            tmp_js = Path(td) / 'card_app.js'
            tmp_js.write_text(self.app, encoding='utf-8')
            res = subprocess.run([node, '--check', str(tmp_js)], capture_output=True, text=True, timeout=15)
            self.assertEqual(res.returncode, 0, f'node --check failed:\n{res.stderr}')

            # Extract embedded qrcode IIFE and verify it builds a real QR matrix
            qr_end = self.app.index('return qrcode; }();') + len('return qrcode; }();')
            qr_start = self.app.index('var qrcode = function()')
            qr_code = self.app[qr_start:qr_end]
            smoke = (
                qr_code
                + "\nconst q=qrcode(0,'M');q.addData('https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T123');q.make();"
                + "const n=q.getModuleCount();if(n<21||n>177)process.exit(2);console.log('QR_OK:'+n);"
            )
            res2 = subprocess.run([node, '-e', smoke], capture_output=True, text=True, timeout=15)
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertIn('QR_OK:', res2.stdout)

    def test_single_item_recommendation_spec_thumbnail_and_cart_sync(self):
        self.assertIn('if (!host || !state.exp.item) return;', self.app)
        self.assertNotIn('if (!host || (state.trioOpen < 0 && !state.inDetail) || !state.exp.item) return;', self.app)
        self.assertIn('if (state.trioOpen >= 0 || items.length === 1) patchExpandedSections();', self.app)
        self.assertIn("document.getElementById('sd-trio-open') && state.exp.item", self.app)
        self.assertIn('const myItem = state.exp.item;', self.app)
        self.assertIn('const alive = () => state.exp.item === myItem && (myDet ? state.inDetail : state.trioOpen === myIdx);', self.app)
        self.assertIn('const keep = state.exp.item === item;', self.app)
        self.assertIn('const curSku = (keep && state.exp.selectedSkuId) ? state.exp.selectedSkuId : sId;', self.app)
        self.assertIn('galleryIdx: keep ? (state.exp.galleryIdx || 0) : 0,', self.app)


if __name__ == '__main__':
    unittest.main()
