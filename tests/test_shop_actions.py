#!/usr/bin/env python3
"""Unit tests for scripts/shop_actions.py (all mocked MCP/Auth/A2A, zero live writes)."""
import base64
from dataclasses import dataclass
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import mcp_gateway
import member_auth
import shop_actions


@dataclass(frozen=True)
class FakeTarget:
    environment: str = 'pre'
    control_url: str = 'https://pre-platform.filtalgo.com'
    agent_id: str = 'agent-pre'
    buyer_mobile_origin: str = 'https://pre-m.filtalgo.com'
    regions_file: Path = ROOT / 'data' / 'regions-pre.json'
    gateway_origin: str = 'https://pre-home.filtalgo.com'
    auth_origin: str = 'https://pre-service.filtalgo.com'
    buyer_pc_origin: str = 'https://pre-buyer.filtalgo.com'
    device_client_id: str = 'cli_pre_test'


def _rpc_tool_response(req_id, payload):
    return 200, json.dumps({
        'jsonrpc': '2.0',
        'id': req_id,
        'result': {'content': [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False)}]},
    }, ensure_ascii=False).encode('utf-8')


def _gzip_region_selector(nodes):
    compressed = gzip.compress(json.dumps(nodes, ensure_ascii=False).encode('utf-8'))
    return {
        'schema': 'filtmall.region-selector/v1',
        'encoding': 'gzip+base64',
        'columns': ['id', 'parent_id', 'name', 'level'],
        'root_id': '0',
        'count': len(nodes),
        'data': base64.b64encode(compressed).decode('ascii'),
    }


class ShopActionsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name)
        self.target = FakeTarget()
        self.clock = [1_798_300_000.0]  # 2026-12-26T...

    def tearDown(self):
        self._tmp.cleanup()

    def _make_actions(self, rpc_handler, *, signed=True, scopes='openid profile cart:read cart:write order:read order:create order:write address:read address:write payment:write', a2a_client=None):
        calls = []

        def gw_transport(url, body, headers, timeout):
            payload = json.loads(body.decode('utf-8'))
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append((name, args, headers))
            out = rpc_handler(name, args, headers)
            if isinstance(out, tuple) and len(out) == 2 and isinstance(out[0], int):
                return out
            return _rpc_tool_response(payload['id'], out)

        gw = mcp_gateway.McpGateway(self.target.gateway_origin, transport=gw_transport, now=lambda: self.clock[0])
        auth = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin=self.target.auth_origin,
            gateway_origin=self.target.gateway_origin,
            client_id=self.target.device_client_id,
            buyer_mobile_origin=self.target.buyer_mobile_origin,
            buyer_pc_origin=self.target.buyer_pc_origin,
            now=lambda: self.clock[0],
        )
        if signed:
            auth.member_store.write({
                'auth_origin': self.target.auth_origin,
                'gateway_origin': self.target.gateway_origin,
                'client_id': self.target.device_client_id,
                'access_token': 'atk-test',
                'refresh_token': 'rtk-test',
                'expires_at': self.clock[0] + 600,
                'member_id': 'mem_8888',
                'scope': scopes,
            })
        actions = shop_actions.ShopActions(
            self.target,
            self.state_dir,
            gateway=gw,
            auth=auth,
            a2a_client=a2a_client,
            now=lambda: self.clock[0],
        )
        return actions, calls

    # ------------------------------------------------------------------
    # SPU & SKU Detail + wantAdd Price Check
    # ------------------------------------------------------------------
    def test_spu_detail_preserves_out_of_stock_and_7_state_shipping(self):
        def handler(name, args, _headers):
            self.assertEqual(name, 'get_spu_detail')
            return {
                'goods_id': 'G100',
                'goods_name': '保湿修护面霜',
                'brand_id': 'B_MATCH',
                'store_name': '筛电自营店',
                'shipping_scope': 'AREA_LIMITED_FREE',
                'free_shipping': False,
                'gallery_images': ['https://g.search1.alicdn.com/img/bao/uploaded/i1/main.jpg?foo=1'],
                'detail_images': ['https://cdn.filtalgo.com/d1.jpg'],
                'skus': [
                    {'sku_id': 'S1', 'goods_name': '面霜 50g', 'price': 89.0, 'quantity': 12, 'specs': {'规格': '50g'}},
                    {'sku_id': 'S2', 'goods_name': '面霜 100g', 'price': 159.0, 'quantity': 0, 'specs': {'规格': '100g'}},
                ],
            }

        actions, calls = self._make_actions(handler, signed=False)
        res = actions.dispatch('spu_detail', {'goods_id': 'G100'})
        self.assertTrue(res['ok'])
        data = res['data']
        self.assertEqual(data['shipping_scope'], 'AREA_LIMITED_FREE')
        self.assertEqual(data['shipping_label'], '指定地区包邮，其余以结算为准')
        self.assertEqual(data['gallery_images'], ['https://img.alicdn.com/bao/uploaded/main.jpg'])
        self.assertEqual(len(data['skus']), 2)
        self.assertFalse(data['skus'][1]['in_stock'])
        self.assertEqual(data['skus'][1]['quantity'], 0)
        # Cached on 2nd call
        actions.dispatch('spu_detail', {'goods_id': 'G100'})
        self.assertEqual(len(calls), 1)

    def test_sku_detail_dual_comparison_brand_id_evidence_and_voices(self):
        # now = 2026-12-26T... -> 10 days ago is valid, 100 days ago is >90d expired
        def handler(name, args, _headers):
            if name == 'get_product_details':
                return {
                    'products': [{
                        'sku_id': 'S1',
                        'spu_id': 'G100',
                        'title': '润肤修护面霜 50g',
                        'price': 50.0,
                        'stock': 8,
                        'specs': {'净含量': '50g'},
                        'params': [
                            {'name': '净含量', 'values': ['50g']},
                            {'name': '商品条形码', 'values': ['6900000001']},
                            {'name': '产品标准号', 'values': ['GB/T 1234']},
                        ],
                        'price_advantage': {
                            'status': 'available',
                            'current_landed_price': 50.0,
                            'samples': [
                                # Outlier > 50 * 5 = 250 -> MUST BE DROPPED
                                {'platform_name': '京东', 'comparison_price': 260.0, 'same_spec': True, 'compared_at': '2026-12-20T00:00:00Z', 'valid_until': '2027-01-10T00:00:00Z'},
                                # Non-same-spec -> MUST BE DROPPED
                                {'platform_name': '拼多多', 'comparison_price': 70.0, 'same_spec': False, 'compared_at': '2026-12-20T00:00:00Z'},
                                # Live valid comparison
                                {'platform_name': '天猫', 'comparison_price': 68.0, 'same_spec': True, 'compared_at': '2026-12-20T00:00:00Z', 'valid_until': '2027-01-10T00:00:00Z', 'source_url': 'https://detail.tmall.com/item.htm?id=12345&spm=track'},
                                # Expired by valid_until <= now
                                {'platform_name': '京东', 'comparison_price': 65.0, 'same_spec': True, 'compared_at': '2026-12-20T00:00:00Z', 'valid_until': '2026-12-01T00:00:00Z'},
                                # Expired by missing compared_at
                                {'platform_name': '抖音', 'comparison_price': 66.0, 'same_spec': True, 'valid_until': '2027-01-10T00:00:00Z'},
                                # Expired by >90d compared_at
                                {'platform_name': '淘宝', 'comparison_price': 67.0, 'same_spec': True, 'compared_at': '2026-08-01T00:00:00Z'},
                            ],
                        },
                    }],
                }
            if name == 'get_product_trust':
                return {
                    'store': {'name': '筛电精选', 'license_verified': True},
                    'brand_authorizations': [
                        {'brand_id': 'B_OTHER', 'brand_name': '错品牌', 'status': 'APPROVED'},
                        {'brand_id': 'B_MATCH', 'brand_name': '真品牌', 'status': 'APPROVED'},
                    ],
                    'return_status': 'SUPPORTED',
                }
            if name == 'get_product_evidence':
                return {
                    'record_no': '粤G妆网备字20260001',
                    'record_no_origin': 'EVIDENCE',
                    'evidences': [{
                        'evidence_id': 'internal-ev-99',
                        'publisher': '国家药监局',
                        'summary': '已完成国产普通化妆品备案',
                        'public_url': 'https://hzpba.nmpa.gov.cn/detail/1',
                    }],
                }
            if name == 'get_brand_knowledge':
                return {'brand_name': '真品牌', 'summary': '专注温和保湿'}
            if name == 'product_feedback_get':
                self.assertEqual(args['goodsName'], '润肤修护面霜')
                return {
                    'result': {
                        'records': [
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'GOOD', 'content': '很保湿不油腻', 'publishedAt': '2026-12-21'},
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'GOOD', 'content': '吸收挺快', 'publishedAt': '2026-12-20'},
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'GOOD', 'content': '回购第二次', 'publishedAt': '2026-12-19'},
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'GOOD', 'content': '性价比不错', 'publishedAt': '2026-12-18'},
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'WORSE', 'content': '偏厚重', 'publishedAt': '2026-12-17'},
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'GOOD', 'content': '系统默认好评', 'publishedAt': '2026-12-22'},
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'TESTER_FEEDBACK', 'content': '没有刺痛感，整体温和', 'skuSpec': '50g', 'publishedAt': '2026-12-22'},
                            {'goodsName': '润肤修护面霜 50g', 'sourceType': 'TESTER_FEEDBACK', 'content': '涂完脸颊有点泛红刺痛', 'skuSpec': '100g', 'publishedAt': '2026-12-10'},
                        ],
                    },
                }
            raise AssertionError('Unexpected tool: ' + name)

        actions, _calls = self._make_actions(handler, signed=False)
        res = actions.dispatch('sku_detail', {'sku_id': 'S1', 'goods_id': 'G100', 'brand_id': 'B_MATCH'})
        self.assertTrue(res['ok'])
        data = res['data']

        # Noise params stripped
        param_names = [p['name'] for p in data['params']]
        self.assertEqual(param_names, ['净含量'])

        # Brand exact match
        self.assertEqual(data['trust']['approved_brand']['brand_name'], '真品牌')
        # Mismatched brand_id -> no approved_brand
        res_mismatch = actions.dispatch('sku_detail', {'sku_id': 'S1', 'goods_id': 'G100', 'brand_id': 'B_UNKNOWN', 'bypass_cache': True})
        self.assertIsNone(res_mismatch['data']['trust']['approved_brand'])

        # Comparisons: outlier & same_spec=False dropped; 1 live + 3 historical; ZERO raw dates
        comps = data['comparisons']
        self.assertEqual(len(comps), 4)
        self.assertFalse(comps[0]['historical'])
        self.assertEqual(comps[0]['platform_name'], '天猫')
        self.assertEqual(comps[0]['saving_cents'], 1800)
        self.assertEqual(comps[0]['source_url'], 'https://detail.tmall.com/item.htm?id=12345')
        for c in comps[1:]:
            self.assertTrue(c['historical'])
            self.assertEqual(c['label'], '历史参考')
            self.assertIsNone(c['saving_cents'])
        for c in comps:
            self.assertNotIn('compared_at', c)
            self.assertNotIn('valid_until', c)

        # Evidence record_no_origin == EVIDENCE -> 官方核验, no internal evidence_id
        ev = data['regulatory_evidence']
        self.assertEqual(ev['origin_label'], '官方核验')
        self.assertTrue(ev['official_verified'])
        self.assertNotIn('evidence_id', ev['items'][0])

        # Voices: 5 buyer reviews -> liked_rate=80; uneasy tester review FIRST + other_spec=True
        voices = data['voices']
        self.assertEqual(voices['buyer_total'], 5)
        self.assertEqual(voices['liked_rate'], 80)
        self.assertTrue(voices['tester_reviews'][0]['uneasy'])
        self.assertTrue(voices['tester_reviews'][0]['other_spec'])
        self.assertFalse(voices['tester_reviews'][1]['uneasy'])

    def test_sku_price_check_want_add_guard_bypasses_cache(self):
        state = {'price': 50.0, 'stock': 5}

        def handler(name, args, _headers):
            return {'products': [{'sku_id': 'S1', 'price': state['price'], 'stock': state['stock']}]}

        actions, calls = self._make_actions(handler, signed=False)
        # Prime cache with 50.0
        actions.dispatch('sku_detail', {'sku_id': 'S1', 'skip_enrich': True})
        self.assertEqual(len(calls), 1)

        # Price changed to 58.0 -> MUST bypass cache & abort
        state['price'] = 58.0
        r1 = actions.dispatch('sku_price_check', {'sku_id': 'S1', 'expected_price_cents': 5000})
        self.assertTrue(r1['ok'])
        self.assertFalse(r1['data']['allowed'])
        self.assertIn('未加购', r1['data']['reason'])
        self.assertEqual(len(calls), 2)

        # Stock == 0 -> abort
        state['price'] = 50.0
        state['stock'] = 0
        r2 = actions.dispatch('sku_price_check', {'sku_id': 'S1', 'expected_price_cents': 5000})
        self.assertFalse(r2['data']['allowed'])
        self.assertIn('缺货', r2['data']['reason'])
        self.assertIn('未加购', r2['data']['reason'])

        # Match & in stock -> allowed
        state['stock'] = 3
        r3 = actions.sku_price_check('S1', 5000)
        self.assertTrue(r3['allowed'])
        self.assertEqual(r3['current_price_cents'], 5000)

    # ------------------------------------------------------------------
    # Cart Actions
    # ------------------------------------------------------------------
    def test_cart_mutations_and_20_sku_stock_chunking(self):
        def handler(name, args, _headers):
            if name == 'shopping.cart.add_item':
                self.assertFalse(args['cover'])
                self.assertIn('idempotency_key', args['context'])
                return {'ok': True}
            if name == 'shopping.cart.get':
                return {
                    'cart': {
                        'LineItems': [
                            {'SKUId': 'S1', 'Quantity': 2, 'Checked': True},
                            {'SKUId': 'S_BAD', 'Quantity': 1, 'Checked': True},
                        ],
                        'Raw': {
                            'skuList': [
                                {'skuId': 'S1', 'goodsSku': {'id': 'S1', 'goodsId': 'G1', 'goodsName': '洁面乳', 'price': 39.9}},
                                {'skuId': 'S_BAD', 'invalid': True, 'goodsSku': {'id': 'S_BAD', 'goodsName': '已下架商品', 'price': 10.0}},
                            ],
                        },
                    },
                    'buyer_links': {'cart': 'https://buyer.filtalgo.com/cart'},
                }
            if name == 'get_product_details':
                return {'products': [{'sku_id': sid, 'stock': 7} for sid in args['productIds']]}
            if name in ('shopping.cart.update_item', 'shopping.cart.remove_item'):
                return {'ok': True}
            raise AssertionError('Unexpected: ' + name)

        actions, calls = self._make_actions(handler)
        added = actions.dispatch('cart_add', {'sku_id': 'S1', 'quantity': 2, 'client_req_id': 'req1'})
        self.assertTrue(added['ok'])
        self.assertEqual(len(added['data']['items']), 1)
        self.assertEqual(len(added['data']['invalid_items']), 1)
        self.assertEqual(added['data']['total_cents'], 7980)
        self.assertEqual(added['data']['cart_url'], 'https://pre-m.filtalgo.com/pages/tabbar/cart')

        # 25 SKUs -> 2 chunks (20 + 5)
        stock_res = actions.dispatch('cart_stock', {'sku_ids': ['S%d' % i for i in range(25)]})
        self.assertTrue(stock_res['ok'])
        self.assertEqual(len(stock_res['data']['stock']), 25)
        detail_calls = [c for c in calls if c[0] == 'get_product_details']
        self.assertEqual([len(c[1]['productIds']) for c in detail_calls], [20, 5])

    # ------------------------------------------------------------------
    # Address Actions
    # ------------------------------------------------------------------
    def test_address_regions_gzip_and_fallback_and_full_object_update(self):
        region_nodes = [
            ['11', '0', '北京市', '1'],
            ['1101', '11', '北京市', '2'],
            ['110108', '1101', '海淀区', '3'],
            ['11010801', '110108', '中关村街道', '4'],
        ]
        updated_payloads = []
        region_fail = [False]

        def handler(name, args, _headers):
            if name == 'shopping.address.region_selector':
                if region_fail[0]:
                    return 503, json.dumps({'error': {'message': 'down'}}).encode('utf-8')
                return _gzip_region_selector(region_nodes)
            if name == 'shopping.address.list':
                return {
                    'addresses': [{
                        'addressId': 'A1',
                        'name': '张三',
                        'mobile': '13812345678',
                        'region': '北京市,北京市,海淀区,中关村街道',
                        'regionIdPath': '11,1101,110108,11010801',
                        'detail': '丹棱街 1 号',
                        'default': False,
                    }],
                }
            if name == 'shopping.address.update':
                updated_payloads.append(args)
                return {'ok': True}
            if name == 'shopping.address.delete':
                return {'ok': True}
            raise AssertionError('Unexpected: ' + name)

        actions, _calls = self._make_actions(handler)
        # Gzip+base64 region decode
        reg = actions.dispatch('address_regions', {'parent_id': '110108'})
        self.assertTrue(reg['ok'])
        self.assertEqual(reg['data']['items'][0]['name'], '中关村街道')

        # Address list masks phone & collapses municipality
        listed = actions.dispatch('address_list', {})
        self.assertTrue(listed['ok'])
        self.assertEqual(listed['data']['addresses'][0]['mobile'], '138****5678')
        self.assertEqual(listed['data']['addresses'][0]['region_display'], '北京市 海淀区 中关村街道')

        # Address create without 4th-level street rejected with street_candidates
        bad_create = actions.dispatch('address_create', {
            'name': '李四', 'mobile': '13900001111', 'region_path': '北京市,北京市,海淀区', 'detail': '中关村大街10号',
        })
        self.assertFalse(bad_create['ok'])
        self.assertEqual(bad_create['code'], 'STREET_REQUIRED')
        self.assertTrue(bad_create['details']['street_required'])

        # Address update reads list first and merges full object incl. region_id_path & real phone
        upd = actions.dispatch('address_update', {
            'address_id': 'A1',
            'mobile': '138****5678',  # masked echoed back from UI -> must keep raw 13812345678
            'is_default': True,
        })
        self.assertTrue(upd['ok'])
        self.assertEqual(len(updated_payloads), 1)
        self.assertEqual(updated_payloads[0]['region_id_path'], '11,1101,110108,11010801')
        self.assertEqual(updated_payloads[0]['mobile'], '13812345678')
        self.assertEqual(updated_payloads[0]['name'], '张三')
        self.assertTrue(updated_payloads[0]['is_default'])

        # Delete without confirm=True rejected
        no_conf = actions.dispatch('address_delete', {'address_id': 'A1'})
        self.assertFalse(no_conf['ok'])
        self.assertEqual(no_conf['code'], 'CONFIRM_REQUIRED')

        # Fallback to target.regions_file when upstream region_selector fails
        actions._region_cache = (0.0, [])
        region_fail[0] = True
        fb = actions.dispatch('address_regions', {'parent_id': '0'})
        self.assertTrue(fb['ok'])
        self.assertTrue(len(fb['data']['items']) > 0)

    # ------------------------------------------------------------------
    # Checkout (Yuan/Cents Merge, Single-Use Signature, Reconciliation)
    # ------------------------------------------------------------------
    def test_checkout_yuan_cents_merge_signature_and_pay_rewrite(self):
        submit_args = []

        def handler(name, args, _headers):
            if name == 'shopping.checkout.preview_total':
                # YUAN units + rich items
                return {
                    'checkout': {
                        'selected_sku_count': 1,
                        'prices': {'goods_price': 99.5, 'discount_price': 5.0, 'freight_price': 0.0, 'flow_price': 94.5},
                        'cart': {
                            'Raw': {
                                'skuList': [{
                                    'checked': True,
                                    'quantity': 1,
                                    'skuId': 'S1',
                                    'goodsSku': {'id': 'S1', 'goodsName': '氨基酸洁面', 'price': 99.5, 'thumbnail': 'https://cdn.filtalgo.com/a.jpg'},
                                }],
                            },
                        },
                    },
                }
            if name == 'shopping.checkout.create_from_cart':
                # CENTS units + generic line item title
                return {
                    'checkout_session': {
                        'id': 'cs-001',
                        'totals': {'subtotal': 9950, 'discount': 500, 'shipping': 0, 'amount': 9450},
                        'line_items': [{'name': '商品', 'quantity': 1, 'price': 9950}],
                    },
                }
            if name == 'shopping.address.list':
                return {'addresses': [{'addressId': 'A1', 'is_default': True, 'name': '王五', 'mobile': '13800001111'}]}
            if name == 'shopping.checkout.select_address':
                return {
                    'checkout_session': {
                        'id': 'cs-001',
                        'totals': {'shipping': 800, 'amount': 10250},
                    },
                }
            if name == 'shopping.checkout.prepare_payment':
                submit_args.append(args)
                return {
                    'checkout_session': {'id': 'cs-001'},
                    'payment_action': {
                        'order_sn': 'O20261226001',
                        'payment_url': 'https://pre-buyer.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T12345678',
                    },
                }
            raise AssertionError('Unexpected: ' + name)

        actions, _calls = self._make_actions(handler)
        prep = actions.dispatch('checkout_prepare', {'way': 'CART', 'client_req_id': 'r1'}, conversation='c1')
        self.assertTrue(prep['ok'])
        d = prep['data']
        self.assertEqual(d['checkout_session_id'], 'cs-001')
        # Lossless merge kept real title & thumbnail from preview, AND updated cents from select_address!
        self.assertEqual(d['items'][0]['title'], '氨基酸洁面')
        self.assertEqual(d['items'][0]['thumbnail'], 'https://cdn.filtalgo.com/a.jpg')
        self.assertEqual(d['amounts']['goods_cents'], 9950)
        self.assertEqual(d['amounts']['shipping_cents'], 800)
        self.assertEqual(d['amounts']['total_cents'], 10250)
        self.assertEqual(d['amounts']['total'], '¥102.50')
        sig = d['preview_signature']
        self.assertTrue(sig)

        # Amount mismatch rejected (signature not consumed on wrong amount? Wait: rejected before payment)
        bad_amt = actions.dispatch('checkout_submit', {
            'checkout_session_id': 'cs-001',
            'preview_signature': sig,
            'expected_total_cents': 9999,
        }, conversation='c1')
        self.assertFalse(bad_amt['ok'])
        self.assertEqual(bad_amt['code'], 'AMOUNT_MISMATCH')
        self.assertEqual(len(submit_args), 0)

        # Valid submit succeeds, passes buyer_base_url=buyer_pc_origin, rewrites cashier URL via pay_page
        sub = actions.dispatch('checkout_submit', {
            'checkout_session_id': 'cs-001',
            'preview_signature': sig,
            'expected_total_cents': 10250,
        }, conversation='c1')
        self.assertTrue(sub['ok'])
        self.assertEqual(submit_args[0]['buyer_base_url'], 'https://pre-buyer.filtalgo.com')
        self.assertEqual(
            sub['data']['payment_url'],
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678',
        )

        # Reusing same preview_signature MUST be rejected!
        replay = actions.dispatch('checkout_submit', {
            'checkout_session_id': 'cs-001',
            'preview_signature': sig,
        }, conversation='c1')
        self.assertFalse(replay['ok'])
        self.assertEqual(replay['code'], 'PREVIEW_INVALID')
        self.assertEqual(len(submit_args), 1)

    def test_checkout_submit_reconciliation_recovers_via_unpaid_orders_without_retry(self):
        pay_attempts = [0]

        def handler(name, args, _headers):
            if name == 'shopping.checkout.preview_total':
                return {'checkout': {'selected_sku_count': 1, 'prices': {'flow_price': 50.0}}}
            if name == 'shopping.checkout.create_from_cart':
                return {'checkout_session': {'id': 'cs-rec', 'totals': {'amount': 5000}}}
            if name == 'shopping.address.list':
                return {'addresses': []}
            if name == 'shopping.checkout.prepare_payment':
                pay_attempts[0] += 1
                return 409, json.dumps({
                    'jsonrpc': '2.0',
                    'id': 'x',
                    'error': {'message': 'checkout_projection_reconciliation_required', 'data': {'code': 'checkout_projection_reconciliation_required'}},
                }).encode('utf-8')
            if name == 'shopping.order.list':
                self.assertEqual(args['order_status'], 'UNPAID')
                return {
                    'orders': [{
                        'sn': 'O_RECOVERED',
                        'orderStatus': 'UNPAID',
                        'flowPrice': 50.0,
                        'payment_url': 'https://pre-buyer.filtalgo.com/payment/cashier?paymentScene=ORDER&orderSn=O_RECOVERED',
                    }],
                }
            raise AssertionError('Unexpected: ' + name)

        actions, _calls = self._make_actions(handler)
        prep = actions.dispatch('checkout_prepare', {'way': 'CART'})
        sig = prep['data']['preview_signature']
        res = actions.dispatch('checkout_submit', {'checkout_session_id': 'cs-rec', 'preview_signature': sig})
        self.assertTrue(res['ok'])
        self.assertTrue(res['data']['reconciled'])
        self.assertEqual(res['data']['order_sn'], 'O_RECOVERED')
        self.assertEqual(pay_attempts[0], 1)

    # ------------------------------------------------------------------
    # Orders, Logistics, After-Sale
    # ------------------------------------------------------------------
    def test_order_list_paid_fanout_dedupe_and_logistics_cs_cache(self):
        def handler(name, args, _headers):
            if name == 'shopping.order.list':
                st = args['order_status']
                if st == 'PAID':
                    return {'orders': [{'sn': 'O1', 'orderStatus': 'PAID', 'flowPrice': 20.0}]}
                if st == 'WAIT_CONFIRM':
                    return {'orders': [{'sn': 'O1', 'orderStatus': 'PAID', 'flowPrice': 20.0}, {'sn': 'O2', 'orderStatus': 'WAIT_CONFIRM', 'flowPrice': 30.0}]}
                if st == 'UNDELIVERED':
                    return {'orders': [{'sn': 'O3', 'orderStatus': 'UNDELIVERED', 'flowPrice': 40.0}]}
            if name == 'shopping.logistics.get':
                self.assertTrue(args['include_traces'])
                self.assertTrue(args['include_items'])
                return {
                    'packages': [{'logistics_no': 'SF123', 'logistics_name': '顺丰', 'traces': [{'description': '已揽收', 'time': '2026-12-26 10:00'}]}],
                    'buyer_links': {'customer_service': 'https://m.filtalgo.com/pages/im/chat?storeId=9'},
                }
            raise AssertionError('Unexpected: ' + name)

        actions, calls = self._make_actions(handler)
        res = actions.dispatch('order_list', {'status': 'paid'})
        self.assertTrue(res['ok'])
        self.assertEqual([o['order_sn'] for o in res['data']['orders']], ['O1', 'O2', 'O3'])

        logi = actions.dispatch('logistics_get', {'order_sn': 'O1'})
        self.assertTrue(logi['ok'])
        self.assertEqual(logi['data']['customer_service_url'], 'https://pre-m.filtalgo.com/pages/im/chat?storeId=9')
        # Subsequent customer_service_open for O1 hits service-cache.json with zero extra MCP calls!
        before = len(calls)
        cs = actions.dispatch('customer_service_open', {'scene': 'order', 'order_sn': 'O1'})
        self.assertTrue(cs['ok'])
        self.assertEqual(cs['data']['source'], 'cache')
        self.assertEqual(cs['data']['url'], 'https://pre-m.filtalgo.com/pages/im/chat?storeId=9')
        self.assertEqual(len(calls), before)

    def test_after_sale_actions_and_refund_unconfirmed_label(self):
        def handler(name, args, _headers):
            if name == 'shopping.after_sale.get':
                return {'after_sale': {'after_sale_sn': 'AS1', 'order_sn': 'O1', 'service_type': 'RETURN_GOODS', 'service_status': 'BUYER_RETURN', 'apply_refund_price': 49.0}}
            if name == 'shopping.after_sale.get_store_return_address':
                return {'address': {'consignee': '退货仓', 'mobile': '13800009999', 'region_path': '上海市,上海市,浦东新区', 'detail': '张江路1号'}}
            if name == 'shopping.after_sale.cancel':
                self.assertTrue(args['confirm'])
                return {'ok': True}
            raise AssertionError('Unexpected: ' + name)

        actions, _calls = self._make_actions(handler)
        got = actions.dispatch('after_sale_get', {'after_sale_sn': 'AS1'})
        self.assertTrue(got['ok'])
        self.assertFalse(got['data']['after_sale']['actual_refund_confirmed'])
        self.assertEqual(got['data']['after_sale']['actual_refund_text'], '实际到账：尚未确认')

        addr = actions.dispatch('after_sale_return_address', {'after_sale_sn': 'AS1'})
        self.assertTrue(addr['ok'])
        self.assertIn('退货仓', addr['data']['copy_text'])
        self.assertIn('pre-m.filtalgo.com', addr['data']['h5_fill_url'])

        bad_cancel = actions.dispatch('after_sale_cancel', {'after_sale_sn': 'AS1'})
        self.assertFalse(bad_cancel['ok'])
        self.assertEqual(bad_cancel['code'], 'CONFIRM_REQUIRED')

        ok_cancel = actions.dispatch('after_sale_cancel', {'after_sale_sn': 'AS1', 'confirm': True})
        self.assertTrue(ok_cancel['ok'])

    # ------------------------------------------------------------------
    # Customer Service Fast Path (Cache -> Auth-Gated MCP -> Instant Needs-Auth)
    # ------------------------------------------------------------------
    def test_customer_service_returns_instant_needs_agent_auth_when_scope_and_store_missing(self):
        class NeverCallA2A:
            def send(self, *args, **kwargs):
                raise AssertionError('MUST NOT call slow A2A send when customer_service:open scope is missing!')

        def handler(name, args, _headers):
            if name in ('shopping.order.get', 'get_spu_detail', 'get_product_details'):
                return {}
            raise AssertionError('Unexpected MCP call: ' + name)

        actions, calls = self._make_actions(handler, scopes='openid profile order:read', a2a_client=NeverCallA2A())
        res = actions.dispatch('customer_service_open', {'scene': 'order', 'order_sn': 'O99'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['data']['status'], 'needs_agent_auth')
        self.assertTrue(res['data']['needs_agent_auth'])
        self.assertTrue(res['data']['fallback'])
        self.assertEqual(res['data']['source'], 'needs_agent_auth')
        self.assertEqual(res['data']['url'], '')
        self.assertEqual(res['data']['prompt'], '帮我联系订单 O99 的商家客服')
        self.assertEqual([c[0] for c in calls], ['shopping.order.get'])

        # Product scene with no store_id falls back to title-based copyable prompt
        res_p = actions.dispatch('customer_service_open', {'scene': 'product', 'goods_id': 'G1', 'sku_id': 'S1', 'title': '科薇嫚面膜'})
        self.assertTrue(res_p['ok'])
        self.assertTrue(res_p['data']['needs_agent_auth'])
        self.assertEqual(res_p['data']['prompt'], '帮我联系「科薇嫚面膜」的商家客服')

        # General scene without store_id performs 0 MCP calls
        before = len(calls)
        res_g = actions.dispatch('customer_service_open', {'scene': 'general'})
        self.assertTrue(res_g['ok'])
        self.assertTrue(res_g['data']['needs_agent_auth'])
        self.assertEqual(len(calls), before)

    def test_customer_service_direct_im_url_via_store_id_without_scope(self):
        class NeverCallA2A:
            def send(self, *args, **kwargs):
                raise AssertionError('MUST NOT call slow A2A send!')

        def handler(name, args, _headers):
            if name == 'get_spu_detail':
                if args.get('goods_id') == 'G_SPU':
                    return {'goods_id': 'G_SPU', 'goods_name': '测试面膜', 'store_id': '20001', 'skus': [{'sku_id': 'S_SPU', 'price': 29.9}]}
                return {}
            if name == 'get_product_details':
                return {'items': [{'sku_id': 'S_DET', 'goods_id': 'G_DET', 'store': {'store_id': '20002', 'name': '专卖店'}}]}
            if name == 'shopping.order.list':
                return {'orders': [{'sn': 'O_LIST', 'orderStatus': 'UNDELIVERED', 'storeId': '30001', 'flowPrice': 49.0, 'orderItems': []}]}
            if name == 'shopping.order.get':
                if args.get('order_sn') == 'O_GET':
                    return {'order': {'sn': 'O_GET', 'orderStatus': 'UNPAID', 'storeId': '30002', 'flowPrice': 59.0, 'orderItems': []}}
                return {}
            raise AssertionError('Unexpected MCP call: ' + name)

        actions, calls = self._make_actions(handler, scopes='openid profile order:read', a2a_client=NeverCallA2A())

        # 1. Product via get_spu_detail -> im_direct + cached
        r1 = actions.dispatch('customer_service_open', {'scene': 'product', 'goods_id': 'G_SPU', 'sku_id': 'S_SPU'})
        self.assertTrue(r1['ok'])
        self.assertEqual(r1['data']['source'], 'im_direct')
        self.assertFalse(r1['data']['fallback'])
        self.assertEqual(
            r1['data']['url'],
            'https://pre-m.filtalgo.com/pages/im/index?userId=20001&scene=product&storeId=20001&goodsId=G_SPU&skuId=S_SPU',
        )
        before = len(calls)
        r1_cached = actions.dispatch('customer_service_open', {'scene': 'product', 'goods_id': 'G_SPU', 'sku_id': 'S_SPU'})
        self.assertEqual(r1_cached['data']['source'], 'cache')
        self.assertEqual(len(calls), before)

        # 2. Product via get_product_details fallback when get_spu_detail has no store_id
        r2 = actions.dispatch('customer_service_open', {'scene': 'product', 'goods_id': 'G_DET', 'sku_id': 'S_DET'})
        self.assertTrue(r2['ok'])
        self.assertEqual(r2['data']['source'], 'im_direct')
        self.assertEqual(
            r2['data']['url'],
            'https://pre-m.filtalgo.com/pages/im/index?userId=20002&scene=product&storeId=20002&goodsId=G_DET&skuId=S_DET',
        )

        # 3. Order via _order_list cached store_id (0 extra MCP calls!)
        actions.dispatch('order_list', {'status': 'all'})
        before = len(calls)
        r3 = actions.dispatch('customer_service_open', {'scene': 'order', 'order_sn': 'O_LIST'})
        self.assertTrue(r3['ok'])
        self.assertEqual(r3['data']['source'], 'im_direct')
        self.assertEqual(
            r3['data']['url'],
            'https://pre-m.filtalgo.com/pages/im/index?userId=30001&scene=order&storeId=30001&orderSn=O_LIST',
        )
        self.assertEqual(len(calls), before)

        # 4. Cold order via shopping.order.get
        r4 = actions.dispatch('customer_service_open', {'scene': 'order', 'order_sn': 'O_GET'})
        self.assertTrue(r4['ok'])
        self.assertEqual(r4['data']['source'], 'im_direct')
        self.assertEqual(
            r4['data']['url'],
            'https://pre-m.filtalgo.com/pages/im/index?userId=30002&scene=order&storeId=30002&orderSn=O_GET',
        )

    def test_customer_service_prioritizes_mobile_h5_and_normalizes_cached_buyer_url(self):
        def handler(name, args, _headers):
            if name == 'shopping.customer_service.open':
                self.assertEqual(args['scene'], 'order')
                self.assertEqual(args['order_sn'], 'O88')
                return {
                    'buyer_link_targets': {
                        'customer_service': {
                            'default_channel': 'pc_web',
                            'channels': {
                                'pc_web': {'url': 'https://buyer.filtalgo.com/customer-service?id=pc88'},
                                'mobile_h5': {'url': 'https://m.filtalgo.com/pages/im/index?id=h588'},
                            },
                        }
                    }
                }
            raise AssertionError('Unexpected: ' + name)

        actions, calls = self._make_actions(handler, scopes='openid order:read customer_service:open')
        res = actions.dispatch('customer_service_open', {'order_sn': 'O88'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['data']['source'], 'gateway')
        self.assertEqual(res['data']['url'], 'https://pre-m.filtalgo.com/pages/im/index?id=h588')
        self.assertEqual([c[0] for c in calls], ['shopping.customer_service.open'])

        # Even if only pc_web buyer.filtalgo.com/customer-service is cached or returned, normalize to M-site /pages/im/index
        actions.service_cache.put('product|G_LEGACY|S_LEGACY', 'https://buyer.filtalgo.com/customer-service?userId=7', source='cache')
        hit = actions.dispatch('customer_service_open', {'scene': 'product', 'goods_id': 'G_LEGACY', 'sku_id': 'S_LEGACY'})
        self.assertTrue(hit['ok'])
        self.assertEqual(hit['data']['source'], 'cache')
        self.assertEqual(hit['data']['url'], 'https://pre-m.filtalgo.com/pages/im/index?userId=7')
        self.assertEqual(len(calls), 1)  # 0 extra network calls on cache hit!

    def test_buy_now_checkout_select_address_cart_mutation_and_status_fallback(self):
        def handler(name, args, _headers):
            if name in ('shopping.cart.clear', 'shopping.cart.add_item', 'shopping.cart.update_item', 'shopping.cart.remove_item'):
                return {'ok': True}
            if name == 'shopping.cart.get':
                return {'cart': {'LineItems': [{'SKUId': 'S1', 'Quantity': 1, 'Checked': True}], 'Raw': {'skuList': [{'skuId': 'S1', 'goodsSku': {'id': 'S1', 'goodsName': '霜', 'price': 40.0}}]}}}
            if name == 'shopping.checkout.preview_total':
                return {'checkout': {'selected_sku_count': 1, 'prices': {'goods_price': 40.0, 'flow_price': 40.0}}}
            if name == 'shopping.checkout.create_from_cart':
                return {'checkout_session': {'id': 'cs-bn', 'totals': {'subtotal': 4000, 'amount': 4000}}}
            if name == 'shopping.address.list':
                return {'addresses': [{'addressId': 'A1', 'is_default': True, 'name': '甲', 'mobile': '13800001111'}]}
            if name == 'shopping.checkout.select_address':
                return {'checkout_session': {'id': 'cs-bn', 'totals': {'shipping': 600, 'amount': 4600}}}
            if name == 'shopping.checkout.refresh_payment_status':
                return 503, json.dumps({'error': {'message': 'unavailable'}}).encode('utf-8')
            if name == 'shopping.order.get':
                return {'order': {'sn': 'O_BN', 'orderStatus': 'PAID', 'flowPrice': 46.0}}
            raise AssertionError('Unexpected: ' + name)

        actions, _calls = self._make_actions(handler)
        prep = actions.dispatch('checkout_prepare', {'way': 'BUY_NOW', 'sku_id': 'S1', 'quantity': 1}, conversation='c-bn')
        self.assertTrue(prep['ok'])
        sig1 = prep['data']['preview_signature']
        self.assertEqual(prep['data']['total_cents'], 4600)

        # Selecting a different address invalidates sig1 and issues sig2
        sel = actions.dispatch('checkout_select_address', {'checkout_session_id': 'cs-bn', 'address_id': 'A1', 'way': 'BUY_NOW'}, conversation='c-bn')
        self.assertTrue(sel['ok'])
        sig2 = sel['data']['preview_signature']
        self.assertNotEqual(sig1, sig2)
        old_submit = actions.dispatch('checkout_submit', {'checkout_session_id': 'cs-bn', 'preview_signature': sig1}, conversation='c-bn')
        self.assertFalse(old_submit['ok'])
        self.assertEqual(old_submit['code'], 'PREVIEW_INVALID')

        # Cart mutation invalidates sig2 too
        mut = actions.dispatch('cart_toggle', {'sku_id': 'S1', 'selected': False}, conversation='c-bn')
        self.assertTrue(mut['ok'])
        stale_submit = actions.dispatch('checkout_submit', {'checkout_session_id': 'cs-bn', 'preview_signature': sig2}, conversation='c-bn')
        self.assertFalse(stale_submit['ok'])
        self.assertEqual(stale_submit['code'], 'PREVIEW_INVALID')

        # checkout_status falls back from refresh_payment_status (503) to shopping.order.get
        st = actions.dispatch('checkout_status', {'checkout_session_id': 'cs-bn', 'order_sn': 'O_BN'})
        self.assertTrue(st['ok'])
        self.assertEqual(st['data']['status'], 'paid')

    def test_merchant_evidence_less_than_5_buyers_and_after_sale_create_ui_aliases(self):
        def handler(name, args, _headers):
            if name == 'get_product_details':
                return {'products': [{'sku_id': 'S2', 'spu_id': 'G2', 'title': '洗面奶', 'price': 30.0, 'stock': 4}]}
            if name == 'get_product_evidence':
                return {'record_no': '沪G妆网备字20260002', 'record_no_origin': 'MERCHANT', 'evidences': []}
            if name == 'product_feedback_get':
                return {'result': {'records': [
                    {'goodsName': '洗面奶', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'GOOD', 'content': '不错', 'publishedAt': '2026-12-20'},
                    {'goodsName': '洗面奶', 'sourceType': 'PLATFORM_BUYER_REVIEW', 'rating': 'GOOD', 'content': '好用', 'publishedAt': '2026-12-19'},
                ]}}
            if name in ('get_product_trust', 'get_brand_knowledge'):
                return {}
            if name == 'shopping.after_sale.list_reasons':
                self.assertEqual(args['service_type'], 'RETURN_GOODS')
                return {'reasons': ['质量问题', '与描述不符']}
            if name == 'shopping.after_sale.create':
                self.assertEqual(args['service_type'], 'RETURN_GOODS')
                self.assertEqual(args['problem_desc'], '包装破损')
                self.assertEqual(args['num'], 1)
                return {'after_sale': {'after_sale_sn': 'AS9', 'order_sn': 'O9', 'service_type': 'RETURN_GOODS', 'service_status': 'APPLY'}}
            if name == 'shopping.after_sale.list':
                return {'after_sales': [{'after_sale_sn': 'AS9', 'order_sn': 'O9', 'service_type': 'RETURN_GOODS', 'service_status': 'APPLY'}]}
            if name == 'shopping.after_sale.get_apply_info':
                return {'apply_info': {'apply_refund_price': 30.0, 'return_goods': True, 'return_money': True}}
            if name == 'shopping.after_sale.get_return_traces':
                return {'logistics_no': 'YT1', 'logistics_name': '圆通', 'traces': [{'description': '已签收', 'time': '2026-12-26'}]}
            if name == 'shopping.order.get':
                return {'order': {'sn': 'O9', 'orderStatus': 'UNPAID', 'flowPrice': 30.0, 'payment_url': 'https://pre-buyer.filtalgo.com/payment/cashier?paymentScene=ORDER&orderSn=O9'}}
            if name == 'shopping.order.cancel':
                return {'ok': True}
            raise AssertionError('Unexpected: ' + name)

        actions, _calls = self._make_actions(handler)
        sku = actions.dispatch('sku_detail', {'sku_id': 'S2', 'goods_id': 'G2'})
        self.assertTrue(sku['ok'])
        self.assertEqual(sku['data']['regulatory_evidence']['origin_label'], '商家申报')
        self.assertFalse(sku['data']['regulatory_evidence']['official_verified'])
        self.assertEqual(sku['data']['voices']['buyer_total'], 2)
        self.assertIsNone(sku['data']['voices']['liked_rate'])

        # UI-aligned aliases: with_goods + description + default num=1
        rs = actions.dispatch('after_sale_reasons', {'with_goods': True})
        self.assertEqual(rs['data']['reasons'], ['质量问题', '与描述不符'])
        info = actions.dispatch('after_sale_apply_info', {'order_item_sn': 'OI9'})
        self.assertEqual(info['data']['max_refund_cents'], 3000)
        cr = actions.dispatch('after_sale_create', {'order_item_sn': 'OI9', 'goods_id': 'G2', 'sku_id': 'S2', 'with_goods': True, 'reason': '质量问题', 'description': '包装破损'})
        self.assertTrue(cr['ok'])
        self.assertEqual(cr['data']['after_sale']['state'], 'applied')
        al = actions.dispatch('after_sale_list', {})
        self.assertEqual(len(al['data']['items']), 1)
        tr = actions.dispatch('after_sale_return_traces', {'after_sale_sn': 'AS9'})
        self.assertEqual(tr['data']['logistics_no'], 'YT1')
        op = actions.dispatch('order_pay', {'order_sn': 'O9'})
        self.assertEqual(op['data']['pay_url'], 'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?order_sn=O9')
        oc = actions.dispatch('order_cancel', {'order_sn': 'O9', 'confirm': True})
        self.assertTrue(oc['ok'])

    def test_checkout_submit_timeout_reconciles_or_returns_result_unknown(self):
        unpaid_orders = []
        pay_attempts = [0]

        def handler(name, args, _headers):
            if name == 'shopping.checkout.preview_total':
                return {'checkout': {'selected_sku_count': 1, 'prices': {'flow_price': 60.0}}}
            if name == 'shopping.checkout.create_from_cart':
                return {'checkout_session': {'id': 'cs-to', 'totals': {'amount': 6000}}}
            if name == 'shopping.address.list':
                return {'addresses': [{'addressId': 'A1', 'is_default': True, 'name': '甲', 'mobile': '13800001111'}]}
            if name == 'shopping.checkout.select_address':
                return {'checkout_session': {'id': 'cs-to', 'totals': {'amount': 6000}}}
            if name == 'shopping.checkout.prepare_payment':
                pay_attempts[0] += 1
                raise mcp_gateway.GatewayError('UPSTREAM_TIMEOUT', '筛电网关请求超时', retryable=True)
            if name == 'shopping.order.list':
                self.assertEqual(args['order_status'], 'UNPAID')
                return {'orders': list(unpaid_orders)}
            raise AssertionError('Unexpected: ' + name)

        # Case 1: Timeout -> unpaid order found -> reconciled without retry
        unpaid_orders[:] = [{'sn': 'O_TIMEOUT_OK', 'orderStatus': 'UNPAID', 'flowPrice': 60.0,
                             'payment_url': 'https://pre-buyer.filtalgo.com/payment/cashier?paymentScene=ORDER&orderSn=O_TIMEOUT_OK'}]
        actions, _calls = self._make_actions(handler)
        prep = actions.dispatch('checkout_prepare', {'way': 'CART'}, conversation='c-to')
        sig = prep['data']['preview_signature']
        res1 = actions.dispatch('checkout_submit', {'checkout_session_id': 'cs-to', 'preview_signature': sig, 'address_id': 'A1'}, conversation='c-to')
        self.assertTrue(res1['ok'])
        self.assertTrue(res1['data']['reconciled'])
        self.assertEqual(res1['data']['order_sn'], 'O_TIMEOUT_OK')
        self.assertEqual(pay_attempts[0], 1)

        # Case 2: Timeout -> no unpaid order -> RESULT_UNKNOWN with retryable=False
        unpaid_orders[:] = []
        prep2 = actions.dispatch('checkout_prepare', {'way': 'CART'}, conversation='c-to2')
        sig2 = prep2['data']['preview_signature']
        res2 = actions.dispatch('checkout_submit', {'checkout_session_id': 'cs-to', 'preview_signature': sig2, 'address_id': 'A1'}, conversation='c-to2')
        self.assertFalse(res2['ok'])
        self.assertEqual(res2['code'], 'RESULT_UNKNOWN')
        self.assertFalse(res2['retryable'])
        self.assertIn('结果尚未确认', res2['message'])
        self.assertEqual(pay_attempts[0], 2)

    def test_checkout_submit_rejects_mismatched_address_id_and_future_compared_at_is_historical(self):
        def handler(name, args, _headers):
            if name == 'shopping.checkout.preview_total':
                return {'checkout': {'selected_sku_count': 1, 'prices': {'flow_price': 50.0}}}
            if name == 'shopping.checkout.create_from_cart':
                return {'checkout_session': {'id': 'cs-addr', 'totals': {'amount': 5000}}}
            if name == 'shopping.address.list':
                return {'addresses': [{'addressId': 'A1', 'is_default': True, 'name': '甲', 'mobile': '13800001111'}]}
            if name == 'shopping.checkout.select_address':
                return {'checkout_session': {'id': 'cs-addr', 'totals': {'amount': 5000}}}
            if name == 'get_product_details':
                return {'products': [{'sku_id': 'S_FUT', 'price': 50.0, 'price_advantage': {
                    'status': 'available',
                    'samples': [{
                        'platform_name': '天猫',
                        'comparison_price': 68.0,
                        'same_spec': True,
                        'compared_at': '2027-06-01T00:00:00Z',  # Future timestamp -> must be historical
                    }],
                }}]}
            raise AssertionError('Unexpected: ' + name)

        actions, _calls = self._make_actions(handler)
        prep = actions.dispatch('checkout_prepare', {'way': 'CART'}, conversation='c-addr')
        sig = prep['data']['preview_signature']
        bad = actions.dispatch('checkout_submit', {
            'checkout_session_id': 'cs-addr', 'preview_signature': sig, 'address_id': 'A_OTHER',
        }, conversation='c-addr')
        self.assertFalse(bad['ok'])
        self.assertEqual(bad['code'], 'PREVIEW_INVALID')

        sku = actions.dispatch('sku_detail', {'sku_id': 'S_FUT', 'skip_enrich': True})
        self.assertTrue(sku['ok'])
        self.assertEqual(len(sku['data']['comparisons']), 1)
        self.assertTrue(sku['data']['comparisons'][0]['historical'])
        self.assertIsNone(sku['data']['comparisons'][0]['saving_cents'])

    def test_customer_service_mcp_error_falls_back_to_im_direct_or_needs_auth_without_a2a(self):
        def handler(name, args, _headers):
            if name == 'shopping.customer_service.open':
                raise mcp_gateway.GatewayError('UPSTREAM_ERROR', 'cs down')
            if name == 'shopping.order.get':
                return {'order': {'sn': 'O_ERR', 'orderStatus': 'UNPAID', 'storeId': '40001', 'orderItems': []}}
            raise AssertionError('Unexpected: ' + name)

        actions, calls = self._make_actions(handler, scopes='openid customer_service:open')
        res = actions.dispatch('customer_service_open', {'scene': 'order', 'order_sn': 'O_ERR'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['data']['source'], 'im_direct')
        self.assertFalse(res['data']['fallback'])
        self.assertEqual(
            res['data']['url'],
            'https://pre-m.filtalgo.com/pages/im/index?userId=40001&scene=order&storeId=40001&orderSn=O_ERR',
        )
        self.assertEqual([c[0] for c in calls], ['shopping.customer_service.open', 'shopping.order.get'])

    def test_order_pay_cache_persists_restores_cold_fallback_evicts_and_isolates_envs(self):
        # 1. _checkout_submit persists order-pay-cache.json -> _order_pay restores cached URL/cs across restarts
        pay_prepare_calls = []

        def submit_handler(name, args, _headers):
            if name == 'shopping.checkout.preview_total':
                return {'checkout': {'selected_sku_count': 1, 'prices': {'flow_price': 88.0}}}
            if name == 'shopping.checkout.create_from_cart':
                return {'checkout_session': {'id': 'cs-persist-1', 'totals': {'amount': 8800}}}
            if name == 'shopping.address.list':
                return {'addresses': [{'addressId': 'A1', 'is_default': True, 'name': '甲', 'mobile': '13800001111'}]}
            if name == 'shopping.checkout.select_address':
                return {'checkout_session': {'id': 'cs-persist-1', 'totals': {'amount': 8800}}}
            if name == 'shopping.checkout.prepare_payment':
                pay_prepare_calls.append(args.get('checkout_session_id'))
                if len(pay_prepare_calls) == 1:
                    return {
                        'checkout_session': {
                            'id': 'cs-persist-1',
                            'order_sn': 'O_PERSIST_1',
                            'totals': {'amount': 8800},
                        },
                        'buyer_links': {'payment': 'https://buyer.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T_PERSIST_1'},
                    }
                # Simulate expired/failed prepare_payment on re-entry -> falls back cleanly to cached payment_url
                raise mcp_gateway.GatewayError('SESSION_EXPIRED', '结算会话已过期', retryable=False)
            if name == 'shopping.order.get':
                return {'order': {'sn': args['order_sn'], 'orderStatus': 'UNPAID', 'flowPrice': 88.0}}
            raise AssertionError('Unexpected: ' + name)

        actions1, _ = self._make_actions(submit_handler)
        prep = actions1.dispatch('checkout_prepare', {'way': 'CART'}, conversation='c-pay')
        sub = actions1.dispatch('checkout_submit', {
            'checkout_session_id': 'cs-persist-1',
            'preview_signature': prep['data']['preview_signature'],
        }, conversation='c-pay')
        self.assertTrue(sub['ok'])
        self.assertEqual(sub['data']['payment_url'], 'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T_PERSIST_1')
        cache_file = self.state_dir / 'order-pay-cache.json'
        self.assertTrue(cache_file.is_file())
        # Verify ZERO secrets persisted in order-pay-cache.json
        cache_raw = cache_file.read_text('utf-8')
        self.assertNotIn('atk-test', cache_raw)
        self.assertNotIn('rtk-test', cache_raw)

        # New ShopActions instance (simulating daemon restart / new card) without checkout_session_id in request
        actions2, _ = self._make_actions(submit_handler)
        repay = actions2.dispatch('order_pay', {'order_sn': 'O_PERSIST_1'}, conversation='c-pay-2')
        self.assertTrue(repay['ok'])
        self.assertEqual(pay_prepare_calls, ['cs-persist-1', 'cs-persist-1'])
        self.assertEqual(repay['data']['payment_url'], 'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T_PERSIST_1')
        self.assertEqual(repay['data']['pay_url'], repay['data']['payment_url'])
        self.assertEqual(repay['data']['total_cents'], 8800)

        # 2. Cross-environment isolation: prod target must NOT read pre cache entries!
        prod_target = FakeTarget(
            environment='prod',
            control_url='https://platform.filtalgo.com',
            agent_id='filtmall-shopping-skill',
            buyer_mobile_origin='https://m.filtalgo.com',
            gateway_origin='https://filtalgo.com',
            auth_origin='https://service.filtalgo.com',
            buyer_pc_origin='https://buyer.filtalgo.com',
        )
        prod_cache = shop_actions.OrderPayCache(self.state_dir, prod_target.gateway_origin)
        self.assertEqual(prod_cache.get('O_PERSIST_1'), {})

        # 3. Cold-cache unpaid fallback: trade_sn preferred, else order_sn
        def cold_handler(name, args, _headers):
            self.assertEqual(name, 'shopping.order.get')
            osn = args['order_sn']
            if osn == 'O_TRADE':
                return {'order': {'sn': osn, 'tradeSn': 'T_COLD_99', 'orderStatus': 'UNPAID', 'flowPrice': 49.0}}
            if osn == 'O_ONLY':
                return {'order': {'sn': osn, 'orderStatus': 'UNPAID', 'flowPrice': 29.9}}
            if osn == 'O_PAID':
                return {'order': {'sn': osn, 'orderStatus': 'UNDELIVERED', 'payment_status': 'PAID', 'flowPrice': 88.0}}
            if osn == 'O_CLOSED':
                return {'order': {'sn': osn, 'orderStatus': 'CANCELLED', 'flowPrice': 88.0}}
            raise AssertionError('Unexpected order: ' + osn)

        cold_actions, _ = self._make_actions(cold_handler)
        r_trade = cold_actions.dispatch('order_pay', {'order_sn': 'O_TRADE'})
        self.assertTrue(r_trade['ok'])
        self.assertEqual(r_trade['data']['payment_url'], 'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T_COLD_99')
        self.assertEqual(r_trade['data']['detour'], False)

        r_only = cold_actions.dispatch('order_pay', {'order_sn': 'O_ONLY'})
        self.assertTrue(r_only['ok'])
        self.assertEqual(r_only['data']['payment_url'], 'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?order_sn=O_ONLY')
        self.assertEqual(r_only['data']['total_cents'], 2990)

        # 4. Paid & closed orders evict cache and return payment_url: None
        cold_actions.pay_cache.put('O_PAID', checkout_session_id='cs-paid', payment_url='https://pre-m.filtalgo.com/pages/mine/payment/payOrder?order_sn=O_PAID')
        cold_actions.pay_cache.put('O_CLOSED', checkout_session_id='cs-closed', payment_url='https://pre-m.filtalgo.com/pages/mine/payment/payOrder?order_sn=O_CLOSED')
        r_paid = cold_actions.dispatch('order_pay', {'order_sn': 'O_PAID'})
        self.assertTrue(r_paid['ok'])
        self.assertEqual(r_paid['data']['status'], 'paid')
        self.assertIsNone(r_paid['data']['payment_url'])
        self.assertEqual(cold_actions.pay_cache.get('O_PAID'), {})

        r_closed = cold_actions.dispatch('order_pay', {'order_sn': 'O_CLOSED'})
        self.assertTrue(r_closed['ok'])
        self.assertEqual(r_closed['data']['status'], 'closed')
        self.assertIsNone(r_closed['data']['payment_url'])
        self.assertEqual(cold_actions.pay_cache.get('O_CLOSED'), {})

    def test_order_get_backfills_missing_images_from_list_cache_and_spu_fallback(self):
        # 1. Backfill from _order_list cache with ZERO extra get_spu_detail calls
        calls = []

        def list_then_get_handler(name, args, _headers):
            calls.append((name, args))
            if name == 'shopping.order.list':
                return {
                    'orders': [{
                        'sn': 'O_IMG_1',
                        'orderStatus': 'UNPAID',
                        'flowPrice': 68.0,
                        'orderItems': [{
                            'orderItemSn': 'OI_101',
                            'goodsId': 'G_101',
                            'skuId': 'S_101',
                            'name': '科薇嫚面膜',
                            'num': 1,
                            'price': 68.0,
                            'image': 'https://img.alicdn.com/from-list-101.jpg',
                        }],
                    }],
                    'total': 1,
                }
            if name == 'shopping.order.get':
                return {
                    'order': {
                        'sn': 'O_IMG_1',
                        'orderStatus': 'UNPAID',
                        'flowPrice': 68.0,
                        'orderItems': [{
                            'orderItemSn': 'OI_101',
                            'goodsId': 'G_101',
                            'skuId': 'S_101',
                            'name': '科薇嫚面膜',
                            'num': 1,
                            'price': 68.0,
                            # shopping.order.get omits image!
                        }],
                    }
                }
            raise AssertionError('Unexpected tool call: ' + name)

        actions, _ = self._make_actions(list_then_get_handler)
        listed = actions.dispatch('order_list', {'group': 'all'})
        self.assertTrue(listed['ok'])
        detail = actions.dispatch('order_get', {'order_sn': 'O_IMG_1'})
        self.assertTrue(detail['ok'])
        self.assertEqual(detail['data']['order']['items'][0]['image'], 'https://img.alicdn.com/from-list-101.jpg')
        self.assertEqual([c[0] for c in calls], ['shopping.order.list', 'shopping.order.get'])

        # 2. Cold direct _order_get backfills via get_spu_detail (prefers SKU image, falls back to gallery, caps at 5 unique gids)
        spu_calls = []

        def cold_spu_handler(name, args, _headers):
            if name == 'shopping.order.get':
                return {
                    'order': {
                        'sn': 'O_IMG_COLD',
                        'orderStatus': 'UNDELIVERED',
                        'flowPrice': 199.0,
                        'orderItems': [
                            {'orderItemSn': 'OI_A', 'goodsId': 'G_A', 'skuId': 'S_A2', 'name': '商品A', 'num': 1, 'price': 99.0},
                            {'orderItemSn': 'OI_B', 'goodsId': 'G_B', 'skuId': 'S_B1', 'name': '商品B', 'num': 1, 'price': 50.0},
                            {'orderItemSn': 'OI_C', 'goodsId': 'G_C', 'skuId': 'S_C1', 'name': '商品C', 'num': 1, 'price': 50.0},
                            {'orderItemSn': 'OI_D', 'goodsId': 'G_D', 'skuId': 'S_D1', 'name': '商品D', 'num': 1, 'price': 10.0},
                            {'orderItemSn': 'OI_E', 'goodsId': 'G_E', 'skuId': 'S_E1', 'name': '商品E', 'num': 1, 'price': 10.0},
                            {'orderItemSn': 'OI_F', 'goodsId': 'G_F', 'skuId': 'S_F1', 'name': '商品F', 'num': 1, 'price': 10.0},
                        ],
                    }
                }
            if name == 'get_spu_detail':
                gid = args['goods_id']
                spu_calls.append(gid)
                if gid == 'G_A':
                    return {
                        'goods_id': 'G_A',
                        'goods_name': '商品A',
                        'gallery_images': ['https://img.alicdn.com/ga-gallery.jpg'],
                        'skus': [
                            {'sku_id': 'S_A1', 'price': 99.0, 'image': 'https://img.alicdn.com/sa1.jpg'},
                            {'sku_id': 'S_A2', 'price': 99.0, 'image': 'https://img.alicdn.com/sa2.jpg'},
                        ],
                    }
                if gid == 'G_B':
                    return {
                        'goods_id': 'G_B',
                        'goods_name': '商品B',
                        'gallery_images': ['https://img.alicdn.com/gb-gallery.jpg'],
                        'skus': [{'sku_id': 'S_B1', 'price': 50.0}],
                    }
                if gid == 'G_C':
                    # Upstream SPU failure must NEVER fail order_get!
                    raise mcp_gateway.GatewayError('UPSTREAM_DOWN', 'spu lookup failed')
                return {
                    'goods_id': gid,
                    'goods_name': gid,
                    'gallery_images': [f'https://img.alicdn.com/{gid.lower()}.jpg'],
                    'skus': [{'sku_id': 'S_' + gid[-1] + '1', 'price': 10.0}],
                }
            raise AssertionError('Unexpected tool: ' + name)

        cold_actions, _ = self._make_actions(cold_spu_handler)
        cold_detail = cold_actions.dispatch('order_get', {'order_sn': 'O_IMG_COLD'})
        self.assertTrue(cold_detail['ok'])
        items = cold_detail['data']['order']['items']
        self.assertEqual(items[0]['image'], 'https://img.alicdn.com/sa2.jpg')  # exact SKU image
        self.assertEqual(items[1]['image'], 'https://img.alicdn.com/gb-gallery.jpg')  # SPU gallery fallback
        self.assertEqual(items[2]['image'], '')  # G_C raised error -> graceful empty string, order_get still OK
        self.assertEqual(items[3]['image'], 'https://img.alicdn.com/g_d.jpg')
        self.assertEqual(items[4]['image'], 'https://img.alicdn.com/g_e.jpg')
        self.assertEqual(items[5]['image'], '')  # 6th unique goods_id skipped due to max-5 cap
        self.assertEqual(spu_calls, ['G_A', 'G_B', 'G_C', 'G_D', 'G_E'])

        # 3. Cache stays strictly bounded to <= 200 entries
        for i in range(250):
            cold_actions._remember_item_image(f'https://img.alicdn.com/p{i}.jpg', sku_id=f'SKU_CAP_{i}')
        self.assertLessEqual(len(cold_actions._order_item_images), 200)


if __name__ == '__main__':
    unittest.main()
