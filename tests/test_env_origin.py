"""Multi-environment origin derivation, link/image rewrites, card_voices pre support, and cards fixes."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import card_voices  # noqa: E402
import cards  # noqa: E402
import env_origin  # noqa: E402
import link_response  # noqa: E402
import runtime_env  # noqa: E402


def _clean_env(**overrides):
    env = {k: v for k, v in os.environ.items() if not k.startswith('FILTALGO_')}
    env.update(overrides)
    return env


class EnvOriginDerivationTests(unittest.TestCase):
    def test_prod_pre_dev_origin_derivation(self):
        self.assertEqual(env_origin.derive_origins('prod'), {
            'gateway_origin': 'https://filtalgo.com',
            'auth_origin': 'https://service.filtalgo.com',
            'buyer_mobile_origin': 'https://m.filtalgo.com',
            'buyer_pc_origin': 'https://buyer.filtalgo.com',
        })
        self.assertEqual(env_origin.derive_origins('pre'), {
            'gateway_origin': 'https://pre-home.filtalgo.com',
            'auth_origin': 'https://pre-service.filtalgo.com',
            'buyer_mobile_origin': 'https://pre-m.filtalgo.com',
            'buyer_pc_origin': 'https://pre-buyer.filtalgo.com',
        })
        self.assertEqual(env_origin.derive_origins('dev'), {
            'gateway_origin': 'https://dev-home.filtalgo.com',
            'auth_origin': 'https://dev-service.filtalgo.com',
            'buyer_mobile_origin': 'https://dev-m.filtalgo.com',
            'buyer_pc_origin': 'https://dev-buyer.filtalgo.com',
        })

    def test_prefix_and_url_hint_resolution(self):
        self.assertEqual(env_origin.env_prefix_of('https://pre-service.filtalgo.com'), 'pre-')
        self.assertEqual(env_origin.env_prefix_of('https://dev-m.filtalgo.com/pages/tabbar/cart'), 'dev-')
        self.assertEqual(env_origin.env_prefix_of('https://filtalgo.com'), '')
        self.assertEqual(env_origin.env_prefix_of('', None, 'https://pre-home.filtalgo.com'), 'pre-')
        self.assertEqual(env_origin.resolve_gateway_origin('https://pre-m.filtalgo.com'), 'https://pre-home.filtalgo.com')
        self.assertEqual(env_origin.resolve_auth_origin('https://pre-home.filtalgo.com'), 'https://pre-service.filtalgo.com')
        self.assertEqual(env_origin.resolve_buyer_mobile_origin('https://pre-service.filtalgo.com'), 'https://pre-m.filtalgo.com')
        self.assertEqual(env_origin.resolve_buyer_pc_origin('https://pre-m.filtalgo.com'), 'https://pre-buyer.filtalgo.com')
        self.assertEqual(env_origin.resolve_gateway_origin('https://dev-buyer.filtalgo.com'), 'https://dev-home.filtalgo.com')
        self.assertEqual(env_origin.resolve_buyer_mobile_origin('https://dev-home.filtalgo.com'), 'https://dev-m.filtalgo.com')

    def test_cross_environment_conflict_validation(self):
        for prod_url in (
            'https://filtalgo.com',
            'https://service.filtalgo.com',
            'https://m.filtalgo.com',
            'https://buyer.filtalgo.com',
            'https://platform.filtalgo.com',
            'https://dev-home.filtalgo.com',
        ):
            with self.subTest(env='pre', url=prod_url):
                with self.assertRaises(env_origin.EnvironmentConflictError) as ctx:
                    env_origin.validate_origin_for_environment('pre', prod_url)
                self.assertEqual(ctx.exception.code, 'ENVIRONMENT_CONFLICT')

        for non_prod in ('https://pre-home.filtalgo.com', 'https://dev-service.filtalgo.com'):
            with self.subTest(env='prod', url=non_prod):
                with self.assertRaises(env_origin.EnvironmentConflictError) as ctx:
                    env_origin.validate_origin_for_environment('prod', non_prod)
                self.assertEqual(ctx.exception.code, 'ENVIRONMENT_CONFLICT')

        # Valid combinations do not raise
        env_origin.validate_origin_for_environment('pre', 'https://pre-home.filtalgo.com')
        env_origin.validate_origin_for_environment('pre', 'https://control.example')
        env_origin.validate_origin_for_environment('prod', 'https://filtalgo.com')


class MallRewriteAndPayPageTests(unittest.TestCase):
    def test_prod_leaves_urls_unchanged_in_rewrite(self):
        href = 'https://buyer.filtalgo.com/cart?from=skill'
        self.assertEqual(env_origin.rewrite_to_active_mall_origin(href, 'https://m.filtalgo.com'), href)
        self.assertEqual(env_origin.rewrite_to_active_mall_origin(href), href)

    def test_pre_rewrites_m_and_buyer_paths_to_pre_m(self):
        pre_m = 'https://pre-m.filtalgo.com'
        cases = (
            (
                'https://m.filtalgo.com/pages/goods/product/detail?goodsId=1&skuId=2',
                'https://pre-m.filtalgo.com/pages/goods/product/detail?goodsId=1&skuId=2',
            ),
            (
                'https://buyer.filtalgo.com/cart?from=skill',
                'https://pre-m.filtalgo.com/pages/tabbar/cart?from=skill',
            ),
            (
                'https://buyer.filtalgo.com/user/home/orderCenter/myOrder?status=UNPAID',
                'https://pre-m.filtalgo.com/pages/mine/order/list?status=UNPAID',
            ),
            (
                'https://buyer.filtalgo.com/user/home/orderCenter/orderDetail?sn=O123',
                'https://pre-m.filtalgo.com/pages/mine/order/detail?sn=O123',
            ),
            (
                'https://buyer.filtalgo.com/user/home/orderCenter/myAddress#top',
                'https://pre-m.filtalgo.com/pages/mine/address/manager#top',
            ),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(env_origin.rewrite_to_active_mall_origin(source, pre_m), expected)

    def test_cashier_rewrites_all_scenes_and_respects_blocked_params(self):
        pre_m = 'https://pre-m.filtalgo.com'
        self.assertEqual(
            env_origin.rewrite_to_active_mall_origin(
                'https://buyer.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T2026122701&keep=1#pay',
                pre_m,
            ),
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?keep=1&trade_sn=T2026122701#pay',
        )
        self.assertEqual(
            env_origin.rewrite_to_active_mall_origin(
                'https://buyer.filtalgo.com/payment/cashier?paymentScene=ORDER&orderSn=O2026122701',
                pre_m,
            ),
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?order_sn=O2026122701',
        )
        self.assertEqual(
            env_origin.rewrite_to_active_mall_origin(
                'https://buyer.filtalgo.com/payment/cashier?paymentScene=RECHARGE&orderSn=R2026122701',
                pre_m,
            ),
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?recharge_sn=R2026122701',
        )
        # Blocked param prevents path rewrite (only host rewrites to pre-m)
        blocked = 'https://buyer.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T2026122701&trade_sn=X'
        self.assertEqual(
            env_origin.rewrite_to_active_mall_origin(blocked, pre_m),
            'https://pre-m.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T2026122701&trade_sn=X',
        )

    def test_leaves_pc_device_login_and_unsafe_urls_untouched(self):
        pre_m = 'https://pre-m.filtalgo.com'
        untouched = (
            'https://pre-buyer.filtalgo.com/oauth/device?user_code=ABCD-1234',
            'http://m.filtalgo.com/pages/goods/product/detail',
            'https://user@m.filtalgo.com/pages/goods/product/detail',
            'https://m.filtalgo.com:8443/pages/goods/product/detail',
            'https://m.filtalgo.com.evil.example/pages/goods/product/detail',
        )
        for href in untouched:
            with self.subTest(href=href):
                self.assertEqual(env_origin.rewrite_to_active_mall_origin(href, pre_m), href)

    def test_pay_page_handles_prod_and_pre_cashier_urls(self):
        self.assertEqual(
            env_origin.pay_page('https://buyer.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T12345678', 'https://m.filtalgo.com'),
            'https://m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678',
        )
        self.assertEqual(
            env_origin.pay_page('https://buyer.filtalgo.com/payment/cashier?orderSn=T12345678'),
            'https://m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678',
        )
        self.assertEqual(
            env_origin.pay_page('https://buyer.filtalgo.com/payment/cashier?orderSn=T12345678', 'https://pre-m.filtalgo.com'),
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678',
        )
        self.assertEqual(
            env_origin.pay_page('https://pre-buyer.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T12345678', 'https://pre-m.filtalgo.com'),
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678',
        )
        self.assertEqual(
            env_origin.pay_page('https://pre-buyer.filtalgo.com/payment/cashier?orderSn=T12345678'),
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678',
        )
        self.assertEqual(
            env_origin.pay_page('https://m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678', 'https://pre-m.filtalgo.com'),
            'https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T12345678',
        )

    def test_normalize_alicdn_image(self):
        self.assertEqual(
            env_origin.normalize_alicdn_image(
                'https://g.search.alicdn.com/img/bao/uploaded/i4/i1/12345/O1CN01abc.jpg_300x300.jpg?foo=1'
            ),
            'https://img.alicdn.com/bao/uploaded/i1/12345/O1CN01abc.jpg_300x300.jpg',
        )
        self.assertEqual(
            env_origin.normalize_alicdn_image(
                'https://g.search2.alicdn.com/img/i1/2200/O1CN01xyz.jpg?bar=2'
            ),
            'https://img.alicdn.com/i1/2200/O1CN01xyz.jpg',
        )
        self.assertEqual(
            env_origin.normalize_alicdn_image('https://img.alicdn.com/bao/uploaded/i1/keep.jpg'),
            'https://img.alicdn.com/bao/uploaded/i1/keep.jpg',
        )
        self.assertEqual(
            env_origin.normalize_alicdn_image('http://g.search.alicdn.com/img/insecure.jpg'),
            'http://g.search.alicdn.com/img/insecure.jpg',
        )


class RuntimeEnvExtendedTargetTests(unittest.TestCase):
    def test_prod_target_exposes_all_origins_and_default_client_id(self):
        with patch.dict(os.environ, _clean_env(), clear=True):
            target = runtime_env.resolve()
        self.assertEqual(target.environment, 'prod')
        self.assertEqual(target.gateway_origin, 'https://filtalgo.com')
        self.assertEqual(target.auth_origin, 'https://service.filtalgo.com')
        self.assertEqual(target.buyer_mobile_origin, 'https://m.filtalgo.com')
        self.assertEqual(target.buyer_pc_origin, 'https://buyer.filtalgo.com')
        self.assertEqual(target.device_client_id, runtime_env.DEFAULT_DEVICE_CLIENT_ID)

    def test_pre_target_derives_pre_origins_and_allows_non_prod_overrides(self):
        base = {
            'FILTALGO_ENVIRONMENT': 'pre',
            'FILTALGO_CONTROL_URL': 'https://pre-control.example',
            'FILTALGO_AGENT_ID': 'pre-agent',
        }
        with patch.dict(os.environ, _clean_env(**base), clear=True):
            target = runtime_env.resolve()
        self.assertEqual(target.environment, 'pre')
        self.assertEqual(target.gateway_origin, 'https://pre-home.filtalgo.com')
        self.assertEqual(target.auth_origin, 'https://pre-service.filtalgo.com')
        self.assertEqual(target.buyer_mobile_origin, 'https://pre-m.filtalgo.com')
        self.assertEqual(target.buyer_pc_origin, 'https://pre-buyer.filtalgo.com')
        self.assertEqual(target.device_client_id, runtime_env.DEFAULT_DEVICE_CLIENT_ID)

        overrides = dict(
            base,
            FILTALGO_GATEWAY_URL='https://pre-gw.example/',
            FILTALGO_AUTH_URL='https://pre-auth.example',
            FILTALGO_DEVICE_CLIENT_ID='cli_custom_pre_123',
        )
        with patch.dict(os.environ, _clean_env(**overrides), clear=True):
            custom = runtime_env.resolve()
        self.assertEqual(custom.gateway_origin, 'https://pre-gw.example')
        self.assertEqual(custom.auth_origin, 'https://pre-auth.example')
        self.assertEqual(custom.device_client_id, 'cli_custom_pre_123')

    def test_prod_rejects_non_prod_override_vars(self):
        for key, value in (
            ('FILTALGO_GATEWAY_URL', 'https://pre-home.filtalgo.com'),
            ('FILTALGO_AUTH_URL', 'https://pre-service.filtalgo.com'),
            ('FILTALGO_DEVICE_CLIENT_ID', 'cli_test'),
        ):
            with self.subTest(key=key):
                with patch.dict(os.environ, _clean_env(**{key: value}), clear=True):
                    with self.assertRaises(runtime_env.ConfigurationError) as ctx:
                        runtime_env.resolve()
                    self.assertEqual(ctx.exception.code, 'ENVIRONMENT_CONFLICT')

    def test_pre_rejects_prod_or_dev_origins(self):
        base = {
            'FILTALGO_ENVIRONMENT': 'pre',
            'FILTALGO_CONTROL_URL': 'https://pre-control.example',
            'FILTALGO_AGENT_ID': 'pre-agent',
        }
        bad_cases = (
            {'FILTALGO_CONTROL_URL': 'https://platform.filtalgo.com'},
            {'FILTALGO_GATEWAY_URL': 'https://filtalgo.com'},
            {'FILTALGO_GATEWAY_URL': 'https://dev-home.filtalgo.com'},
            {'FILTALGO_AUTH_URL': 'https://service.filtalgo.com'},
            {'FILTALGO_AUTH_URL': 'https://dev-service.filtalgo.com'},
        )
        for patch_vars in bad_cases:
            with self.subTest(patch_vars=patch_vars):
                with patch.dict(os.environ, _clean_env(**{**base, **patch_vars}), clear=True):
                    with self.assertRaises(runtime_env.ConfigurationError) as ctx:
                        runtime_env.resolve()
                    self.assertEqual(ctx.exception.code, 'ENVIRONMENT_CONFLICT')


class LinkResponseAndCardVoicesPreTests(unittest.TestCase):
    def test_link_response_call_uses_gateway_origin_and_version_3_1_0(self):
        captured = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def read(self):
                body = json.loads(captured[-1].data)
                return json.dumps({
                    'jsonrpc': '2.0',
                    'id': body['id'],
                    'result': {'structuredContent': {'ok': True}},
                }).encode()

        class Opener:
            def open(self, req, timeout):
                captured.append(req)
                return Response()

        with patch.object(link_response, 'build_opener', return_value=Opener()):
            out = link_response.call('get_spu_detail', {'goods_id': '1'}, gateway_origin='https://pre-home.filtalgo.com')
        self.assertEqual(out, {'ok': True})
        self.assertEqual(captured[-1].full_url, 'https://pre-home.filtalgo.com/gateway/mcp')
        payload = json.loads(captured[-1].data)
        self.assertEqual(payload['params']['_meta']['io.modelcontextprotocol/clientInfo']['version'], '3.1.2')

        # resolve_url remains strictly prod-only even when FILTALGO_ENVIRONMENT=pre
        with patch.dict(os.environ, _clean_env(FILTALGO_ENVIRONMENT='pre'), clear=True):
            with self.assertRaises(ValueError):
                link_response.resolve_url('https://pre-m.filtalgo.com/pages/goods/product/detail?goodsId=1')
            with patch.object(link_response, 'build_opener', return_value=Opener()):
                link_response.resolve_url('https://m.filtalgo.com/pages/goods/product/detail?goodsId=1')
        self.assertEqual(captured[-1].full_url, 'https://filtalgo.com/gateway/mcp')

    def test_link_response_call_propagates_environment_conflict(self):
        conflict_env = _clean_env(
            FILTALGO_ENVIRONMENT='pre',
            FILTALGO_GATEWAY_URL='https://filtalgo.com',
        )
        with patch.dict(os.environ, conflict_env, clear=True):
            with self.assertRaises(runtime_env.ConfigurationError) as ctx:
                link_response.call('get_spu_detail', {'goods_id': '1'})
        self.assertEqual(ctx.exception.code, 'ENVIRONMENT_CONFLICT')

        invalid_env = _clean_env(FILTALGO_ENVIRONMENT='staging')
        with patch.dict(os.environ, invalid_env, clear=True):
            with self.assertRaises(runtime_env.ConfigurationError) as ctx:
                link_response.call('get_spu_detail', {'goods_id': '1'})
        self.assertEqual(ctx.exception.code, 'ENVIRONMENT_INVALID')

    def test_card_voices_plain_title_and_pre_support(self):
        self.assertEqual(card_voices.plain_title('科薇嫚安肌舒润精华面膜 一盒装', '一盒装'), '科薇嫚安肌舒润精华面膜')
        self.assertEqual(card_voices.plain_title('理皙焕亮紧塑弹润面膜 50g/盒', '50g/盒'), '理皙焕亮紧塑弹润面膜')
        self.assertEqual(card_voices.plain_title('阿恋 草原手撕牛肉 250g'), '阿恋 草原手撕牛肉')
        self.assertEqual(card_voices.plain_title('某精华 100ml×2瓶', {'规格': '默认'}), '某精华')

        pre_card = {
            'title': '理皙焕亮紧塑弹润面膜 50g/盒',
            'spec': '50g/盒',
            'url': 'https://pre-m.filtalgo.com/pages/goods/product/detail?goodsId=1&skuId=2',
        }
        calls = []

        def fake_call(name, arguments, timeout=3, gateway_origin=None):
            calls.append((name, arguments, gateway_origin))
            return {
                'result': {
                    'records': [{
                        'goodsName': '理皙焕亮紧塑弹润面膜',
                        'skuSpec': '50g/盒',
                        'content': '敷完很舒服，不紧绷',
                        'sourceType': 'TESTER_FEEDBACK',
                        'publishedAt': '2026-12-20',
                    }]
                }
            }

        with patch.object(link_response, 'call', side_effect=fake_call):
            card_voices.attach(
                [pre_card],
                gateway_origin='https://pre-home.filtalgo.com',
                buyer_origin='https://pre-m.filtalgo.com',
            )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], 'product_feedback_get')
        self.assertEqual(calls[0][1]['goodsName'], '理皙焕亮紧塑弹润面膜')
        self.assertEqual(calls[0][2], 'https://pre-home.filtalgo.com')
        self.assertIsNotNone(pre_card.get('voices'))
        self.assertEqual(pre_card['voices']['rows'][0]['words'], '敷完很舒服，不紧绷')


class CardsSelectionFixesTests(unittest.TestCase):
    def test_pr8_ten_items_not_treated_as_zero_items(self):
        items = [
            {'title': '商品甲', 'schema': cards.CARD_SCHEMAS[0], 'rank': 1},
            {'title': '商品乙', 'schema': cards.CARD_SCHEMAS[0], 'rank': 2},
        ]
        self.assertEqual(len(cards.select_for_answer(items, '为你找到 10 款商品，以下是最合适的几款。')), 2)
        self.assertEqual(len(cards.select_for_answer(items, '共找到 20 件商品供挑选。')), 2)
        self.assertEqual(cards.select_for_answer(items, '找到 0 款商品。'), [])
        self.assertEqual(cards.select_for_answer(items, '没有找到匹配商品。'), [])

    def test_unique_brand_match_in_select_for_answer(self):
        items = [
            {'title': '科薇嫚安肌舒润精华面膜 一盒装', 'brand': '科薇嫚', 'schema': cards.CARD_SCHEMAS[0], 'rank': 1},
            {'title': '理皙焕亮紧塑弹润面膜 50g/盒', 'brand': '理皙', 'schema': cards.CARD_SCHEMAS[0], 'rank': 2},
            {'title': '颐花品 烟酰胺焕颜面膜', 'brand': '颐花品', 'schema': cards.CARD_SCHEMAS[0], 'rank': 3},
        ]
        kept = cards.select_for_answer(items, '优先看理皙，预算有限也可以考虑颐花品。')
        self.assertEqual([c['rank'] for c in kept], [2, 3])

        # Duplicate brand in the same turn must NOT match ambiguously by brand alone
        dup_items = [
            {'title': '阿恋 原味牛肉干', 'brand': '阿恋', 'schema': cards.CARD_SCHEMAS[0], 'rank': 1},
            {'title': '阿恋 香辣牛肉干', 'brand': '阿恋', 'schema': cards.CARD_SCHEMAS[0], 'rank': 2},
            {'title': '理皙 面膜', 'brand': '理皙', 'schema': cards.CARD_SCHEMAS[0], 'rank': 3},
        ]
        kept_dup = cards.select_for_answer(dup_items, '推荐理皙，阿恋今天不选。')
        self.assertEqual([c['rank'] for c in kept_dup], [3])

    def test_device_auth_mobile_url_rewrites_strict_buyer_device_only(self):
        # prod / pre / dev buyer /oauth/device -> matching M-site /pages/oauth/device preserving query & fragment
        self.assertEqual(
            env_origin.device_auth_mobile_url('https://buyer.filtalgo.com/oauth/device?user_code=ABCD-1234'),
            'https://m.filtalgo.com/pages/oauth/device?user_code=ABCD-1234',
        )
        self.assertEqual(
            env_origin.device_auth_mobile_url('https://pre-buyer.filtalgo.com/oauth/device?user_code=PRE1&lang=zh#ok'),
            'https://pre-m.filtalgo.com/pages/oauth/device?user_code=PRE1&lang=zh#ok',
        )
        self.assertEqual(
            env_origin.device_auth_mobile_url('https://dev-buyer.filtalgo.com/oauth/device?user_code=DEV1'),
            'https://dev-m.filtalgo.com/pages/oauth/device?user_code=DEV1',
        )
        # explicit active_mobile_origin overrides target mobile host
        self.assertEqual(
            env_origin.device_auth_mobile_url(
                'https://buyer.filtalgo.com/oauth/device?user_code=X1',
                active_mobile_origin='https://pre-m.filtalgo.com',
            ),
            'https://pre-m.filtalgo.com/pages/oauth/device?user_code=X1',
        )
        # already M-site, non-filtalgo hosts, non-HTTPS, credentials, explicit ports, or non-device paths stay untouched
        for unchanged in (
            'https://m.filtalgo.com/pages/oauth/device?user_code=ABCD',
            'https://buyer.example/oauth/device?user_code=ABCD',
            'http://buyer.filtalgo.com/oauth/device?user_code=ABCD',
            'https://u:p@buyer.filtalgo.com/oauth/device?user_code=ABCD',
            'https://buyer.filtalgo.com:8443/oauth/device?user_code=ABCD',
            'https://buyer.filtalgo.com/other/path?user_code=ABCD',
            '',
        ):
            self.assertEqual(env_origin.device_auth_mobile_url(unchanged), unchanged)

    def test_customer_service_mobile_url_rewrites_buyer_cs_on_both_prod_and_pre(self):
        # prod: buyer.filtalgo.com/customer-service -> m.filtalgo.com/pages/im/index
        self.assertEqual(
            env_origin.customer_service_mobile_url('https://buyer.filtalgo.com/customer-service?userId=10&goodsId=20'),
            'https://m.filtalgo.com/pages/im/index?userId=10&goodsId=20',
        )
        self.assertEqual(
            env_origin.customer_service_mobile_url(
                'https://buyer.filtalgo.com/customer-service?userId=10',
                active_mobile_origin='https://m.filtalgo.com',
            ),
            'https://m.filtalgo.com/pages/im/index?userId=10',
        )
        # pre & dev: buyer -> pre-m / dev-m /pages/im/index preserving query & fragment
        self.assertEqual(
            env_origin.customer_service_mobile_url(
                'https://buyer.filtalgo.com/customer-service?userId=10&orderSn=O1#chat',
                active_mobile_origin='https://pre-m.filtalgo.com',
            ),
            'https://pre-m.filtalgo.com/pages/im/index?userId=10&orderSn=O1#chat',
        )
        self.assertEqual(
            env_origin.customer_service_mobile_url('https://pre-buyer.filtalgo.com/customer-service?userId=11'),
            'https://pre-m.filtalgo.com/pages/im/index?userId=11',
        )
        self.assertEqual(
            env_origin.customer_service_mobile_url('https://dev-buyer.filtalgo.com/customer-service?userId=12'),
            'https://dev-m.filtalgo.com/pages/im/index?userId=12',
        )
        # m.filtalgo.com rewritten to active pre-m on non-prod; preserved on prod
        self.assertEqual(
            env_origin.customer_service_mobile_url(
                'https://m.filtalgo.com/pages/im/index?userId=10',
                active_mobile_origin='https://pre-m.filtalgo.com',
            ),
            'https://pre-m.filtalgo.com/pages/im/index?userId=10',
        )
        # rewrite_to_active_mall_origin also maps /customer-service -> /pages/im/index on non-prod
        self.assertEqual(
            env_origin.rewrite_to_active_mall_origin(
                'https://buyer.filtalgo.com/customer-service?userId=9',
                active_mobile_origin='https://pre-m.filtalgo.com',
            ),
            'https://pre-m.filtalgo.com/pages/im/index?userId=9',
        )
        # Non-HTTPS, creds, ports, external hosts pass through unchanged
        for unchanged in (
            'https://buyer.example/customer-service?userId=1',
            'http://buyer.filtalgo.com/customer-service?userId=1',
            'https://u:p@buyer.filtalgo.com/customer-service?userId=1',
            'https://buyer.filtalgo.com:8443/customer-service?userId=1',
            '',
        ):
            self.assertEqual(env_origin.customer_service_mobile_url(unchanged), unchanged)


if __name__ == '__main__':
    unittest.main()
