import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import client as c
import cards
import hosts
import p3_cards
import service


class Stub:
    """最小 Client 替身：只提供 host 记忆能力。"""

    def __init__(self, saved=None):
        self.saved = saved
        self.remembered = []

    def locked_host(self, key):
        return self.saved

    def remember_host(self, key, host):
        self.remembered.append(host)
        self.saved = host


class NormalizeTests(unittest.TestCase):
    def test_enum_and_aliases(self):
        for value, expected in (
            ('workbuddy', 'workbuddy'),
            ('WorkBuddy', 'workbuddy'),
            ('  豆包工作  ', 'doubao'),
            ('豆包', 'doubao'),
            ('千问办公', 'qianwen'),
            ('灵光', 'lingguang'),
            ('Today', 'today'),
            ('default', 'default'),
        ):
            self.assertEqual(hosts.normalize(value), expected, value)

    def test_unknown_falls_back_to_none(self):
        for value in ('unknown-host', '', '  ', None, 42, 'chrome'):
            self.assertIsNone(hosts.normalize(value), repr(value))

    def test_profile_formats(self):
        self.assertEqual(hosts.profile('workbuddy')['format'], 'html')
        self.assertEqual(hosts.profile('doubao')['format'], 'md')
        self.assertEqual(hosts.profile('not-exist')['format'], 'md')
        self.assertEqual(hosts.profile('workbuddy')['cards'], 'required')


class ResolveHostTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop('FILTALGO_HOST', None)

    def test_request_wins_and_is_remembered(self):
        stub = Stub()
        host, source, _ = service.resolve_host({'host': '豆包工作'}, stub, 'c1')
        self.assertEqual((host, source), ('doubao', 'request'))
        self.assertEqual(stub.remembered, ['doubao'])

    def test_state_lock_overrides_request(self):
        stub = Stub(saved='today')
        host, source, _ = service.resolve_host({'host': 'workbuddy'}, stub, 'c1')
        self.assertEqual((host, source), ('today', 'state'))
        self.assertEqual(stub.remembered, [])

    def test_env_used_when_request_missing(self):
        os.environ['FILTALGO_HOST'] = 'lingguang'
        stub = Stub()
        host, source, _ = service.resolve_host({}, stub, 'c1')
        self.assertEqual((host, source), ('lingguang', 'env'))

    def test_default_when_nothing_known(self):
        stub = Stub()
        host, source, _ = service.resolve_host({}, stub, 'c1')
        self.assertEqual((host, source), ('default', 'default'))
        self.assertEqual(stub.remembered, [])

    def test_invalid_request_value_degrades_to_default(self):
        stub = Stub()
        host, source, raw = service.resolve_host({'host': 'safari'}, stub, 'c1')
        self.assertEqual((host, source), ('default', 'default'))
        self.assertEqual(raw, 'safari')


class HostStateTests(unittest.TestCase):
    def test_remember_and_lock_persist_across_clients(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        first = c.Client('https://control.test', 'agent', c.Store(tmp.name))
        self.assertIsNone(first.locked_host('conv'))
        first.remember_host('conv', 'workbuddy')
        self.assertEqual(first.locked_host('conv'), 'workbuddy')
        second = c.Client('https://control.test', 'agent', c.Store(tmp.name))
        self.assertEqual(second.locked_host('conv'), 'workbuddy')

    def test_remember_does_not_override(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        client = c.Client('https://control.test', 'agent', c.Store(tmp.name))
        client.remember_host('conv', 'today')
        client.remember_host('conv', 'workbuddy')
        self.assertEqual(client.locked_host('conv'), 'today')

    def test_conversation_state_untouched(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = c.Store(tmp.name)
        client = c.Client('https://control.test', 'agent', store)
        client.remember_host('conv', 'doubao')
        with store.locked() as state:
            self.assertEqual(state.get('hosts'), {'conv': 'doubao'})
            self.assertNotIn('conv', state.get('conversations', {}))


def _p3_product_result(same_spec_second=False, include_legacy_text=False):
    answer = '先给结论：日常补水选第 1 款金陵丝白面膜。'
    if include_legacy_text:
        answer += (
            '\n\n### 1. 金陵丝白麒麟竭面膜\n\n'
            '![金陵丝白](https://cdn.filtalgo.com/g1.jpg)\n\n'
            '**价格**：46 元（原价 69 元）\n'
            '**规格**：25ml*5片\n'
            '**商品分析**：抗皱滋养贴片面膜\n'
            '**推荐理由**：药企背景备案齐全\n'
            '[打开商品页](https://m.filtalgo.com/pages/goods/product/detail?goodsId=2097266617306644481&skuId=SKU1)\n\n'
            '回复“查看第1款详情”了解更多。'
        )
    return {
        'ok': True,
        'status': 'completed',
        'request_id': 'req-p3-1',
        'answer': {'value': {'content': answer}},
        'context_documents': [
            {
                'kind': 'filtalgo.shopping.block:filtmall.product-card/v1',
                'document_id': 'doc-1',
                'request_id': 'req-p3-1',
                'revision': 1,
                'value': {
                    'block': {
                        'schema': 'filtmall.product-card/v1',
                        'fallbackText': '1. 金陵丝白麒麟竭面膜',
                        'payload': {
                            'rank': 1,
                            'score': '4.8',
                            'match_percent': 92,
                            'hit_tags': ['敏感肌友好', '药监备案'],
                            'recommendation_reason': '药企体系出品，备案信息齐全',
                            'caveat': '非美白特证产品，仅日常保湿抗皱',
                            'price_samples': [
                                {
                                    'platform_name': '天猫',
                                    'comparison_price': '68',
                                    'same_spec': True,
                                    'saving_amount': '22',
                                    'saving_rate': '32.4',
                                    'compared_at': '2026-12-10T10:00:00Z',
                                    'source_url': 'https://detail.tmall.com/item.htm?id=123',
                                },
                                {
                                    'platform_name': '京东',
                                    'comparison_price': '129',
                                    'same_spec': same_spec_second,
                                    'ext_spec_text': '10片装',
                                    'saving_amount': '83',
                                    'saving_rate': '64',
                                    'compared_at': '2026-12-10T10:00:00Z',
                                    'source_url': 'javascript:alert(1)',
                                },
                            ],
                            'trust': {
                                'store_name': '金陵药业大健康产品专卖店',
                                'license_verified': False,
                                'license_number_masked': None,
                                'id_card': '320102199001011234',
                                'bank_account': '6222020000001234',
                                'license_url': 'https://internal.oss/secret.jpg',
                                'brand_authorizations': [
                                    {'brand_name': '金陵丝白', 'status': 'APPROVED', 'internal_id': 'secret'},
                                ],
                                'service_guarantees': {
                                    'return_status': 'SUPPORTED',
                                    'freight_insurance': 'NONE',
                                },
                            },
                            'certificate': {
                                'type': 'REGISTRATION',
                                'number': '闽G妆网备字2025000661',
                                'origin': 'MERCHANT',
                            },
                            'brand': {
                                'brand_name': '金陵丝白',
                                'summary': '金陵药业旗下护肤线',
                                'qualifications': ['国企药厂背景'],
                                'citation_count': 8,
                            },
                            'product': {
                                'goods_id': '2097266617306644481',
                                'sku_id': 'SKU1',
                                'title': '金陵丝白麒麟竭面膜',
                                'price_amount': '46',
                                'original_price_amount': '69',
                                'spec_summary': '25ml*5片',
                                'unit_price': '约 9.2 元/片',
                                'availability': 'in_stock',
                                'thumbnail': 'https://cdn.filtalgo.com/g1.jpg',
                            },
                        },
                    }
                },
            }
        ],
    }


class M1P3PresentationTests(unittest.TestCase):
    def test_version_and_six_hosts_with_qoder(self):
        self.assertEqual(service.skill_version(), '3.0.0')
        self.assertEqual(len(hosts.HOSTS), 6)
        self.assertEqual(hosts.normalize('Qoder'), 'qoder')
        self.assertEqual(
            hosts.profile('qoder'),
            {'format': 'widget', 'images': 'remote_data', 'cards': 'required'},
        )

    def test_registry_isolates_renderer_exception_and_lingguang_blocks_html(self):
        def broken(model, fmt, host_profile=None, budget=None):
            raise RuntimeError('boom')

        p3_cards.register('_test_broken', broken)
        try:
            status, count, md, html_out, err = p3_cards.render_card('_test_broken', {}, 'html')
            self.assertEqual((status, count, md, html_out, err), ('failed', 0, '', '', '_test_broken_render_failed'))
        finally:
            p3_cards.CARD_RENDERERS.pop('_test_broken', None)

        status, count, md, html_out, err = p3_cards.render_card(
            'welcome',
            None,
            'html',
            host_profile={'host': 'lingguang', 'format': 'md', 'images': 'local_first', 'cards': 'none'},
        )
        self.assertEqual((status, count, html_out, err), ('completed', 1, '', None))
        self.assertIn('当前在售核心品类目录', md)

    def test_welcome_op_for_workbuddy_and_lingguang(self):
        with tempfile.TemporaryDirectory() as directory:
            out_wb = service.handle(None, {'op': 'welcome', 'conversation': 'c-wb', 'host': 'workbuddy'}, 'md', directory)
            self.assertTrue(out_wb['ok'])
            self.assertEqual(out_wb['host_profile']['format'], 'html')
            self.assertIn('display_file', out_wb)
            self.assertIn('welcome_file', out_wb)
            html_text = Path(out_wb['welcome_file']).read_text(encoding='utf8')
            self.assertIn('<!doctype html>', html_text.lower())
            self.assertNotIn('<script', html_text.lower())

            out_lg = service.handle(None, {'op': 'welcome', 'conversation': 'c-lg', 'host': 'lingguang'}, 'html', directory)
            self.assertTrue(out_lg['ok'])
            self.assertEqual(out_lg['host_profile']['cards'], 'none')
            self.assertIn('display_file', out_lg)
            self.assertNotIn('welcome_file', out_lg)
            self.assertNotIn('html_file', out_lg)

    def test_p3_same_spec_guard_whitelist_and_legacy_dedup(self):
        items = cards.collect(_p3_product_result(same_spec_second=False), 'https://m.filtalgo.com/pages/goods/product/detail')
        item = items[0]
        self.assertNotIn('id_card', item['trust'])
        self.assertNotIn('bank_account', item['trust'])
        self.assertNotIn('license_url', item['trust'])
        jd = item['price_samples'][1]
        self.assertFalse(jd['same_spec'])
        self.assertIsNone(jd['saving_amount'])
        self.assertIsNone(jd['saving_rate'])
        self.assertIsNone(jd['source_url'])

        md = cards.render_markdown_p3(items, host_profile={'images': 'remote'})
        self.assertIn('**匹配 92%**（敏感肌友好 · 药监备案）', md)
        self.assertIn('天猫 ¥68（**省 ¥22** [来源](https://detail.tmall.com/item.htm?id=123)）', md)
        self.assertIn('京东 10片装（¥129）', md)
        self.assertNotIn('省 ¥83', md)
        self.assertNotIn('javascript:', md)

        class Stub:
            def send(self, *args):
                return _p3_product_result(same_spec_second=False, include_legacy_text=True)

        with tempfile.TemporaryDirectory() as directory:
            out = service.handle(Stub(), {'op': 'send', 'conversation': 'c-today', 'text': '推荐面膜', 'host': 'today'}, 'md', directory)
            self.assertEqual(out['host_profile']['images'], 'none')
            display = Path(out['display_file']).read_text(encoding='utf8')
            self.assertIn('> 当前端不支持显示商品图片', display)
            self.assertNotIn('**价格**：46 元', display)
            self.assertIn('**比价（12-10）**', display)
            self.assertIn('#### 1. 金陵丝白麒麟竭面膜', display)


if __name__ == '__main__':
    unittest.main()
