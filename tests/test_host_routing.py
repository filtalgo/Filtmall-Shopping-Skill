import os
import sys
import tempfile
import unittest
from unittest.mock import patch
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
        self.assertEqual(hosts.profile('doubao')['format'], 'html')
        self.assertEqual(hosts.profile('doubao')['cards'], 'required')
        self.assertEqual(hosts.profile('qianwen')['format'], 'html')
        self.assertEqual(hosts.profile('qianwen')['cards'], 'required')
        self.assertEqual(hosts.profile('qoder')['format'], 'widget')
        self.assertEqual(hosts.profile('not-exist')['format'], 'md')
        self.assertEqual(hosts.profile('workbuddy')['cards'], 'required')
        self.assertEqual(hosts.LIVE_HOSTS, frozenset(('workbuddy', 'doubao', 'qianwen', 'qoder')))
        for h in ('workbuddy', 'doubao', 'qianwen', 'qoder'):
            self.assertTrue(hosts.is_live_host(h), h)
        for h in ('lingguang', 'today', 'default'):
            self.assertFalse(hosts.is_live_host(h), h)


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
                                    'compared_at': __import__('time').strftime('%Y-%m-%dT00:00:00Z'),
                                    'source_url': 'https://detail.tmall.com/item.htm?id=123',
                                },
                                {
                                    'platform_name': '京东',
                                    'comparison_price': '129',
                                    'same_spec': same_spec_second,
                                    'ext_spec_text': '10片装',
                                    'saving_amount': '83',
                                    'saving_rate': '64',
                                    'compared_at': __import__('time').strftime('%Y-%m-%dT00:00:00Z'),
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
        self.assertEqual(service.skill_version(), '3.1.2')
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
        self.assertIn('可以这样问', md)
        self.assertNotIn('品类目录', md)
        self.assertNotIn('竞价', md)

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
        self.assertIn('- ✓ 敏感肌友好 · ✓ 药监备案', md)
        self.assertNotIn('匹配 92%', md)
        self.assertIn('天猫 ¥68（**省 ¥22** [来源](https://detail.tmall.com/item.htm?id=123)）', md)
        self.assertIn('京东 10片装 ¥129（折合 ¥12.90/片 · 规格不同，按单位价参考）', md)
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
            self.assertIn('**比价**', display)
            self.assertIn('#### 1. 金陵丝白麒麟竭面膜', display)


class M2M3StaticCardsAndMatrixTests(unittest.TestCase):
    def test_products_html_slim_constraints(self):
        items = cards.collect(_p3_product_result(same_spec_second=False), 'https://m.filtalgo.com/pages/goods/product/detail')
        frag = cards.render_widget(items, {'title': '', 'footer': ''}, 'auto', images=True)
        self.assertIn('object-fit:cover', frag)
        self.assertNotIn('-webkit-line-clamp', frag)
        self.assertNotIn('<script', frag.lower())
        self.assertIn('fcard-hit', frag)
        self.assertIn('>查看商品<', frag)
        self.assertIn('省 ¥22', frag)
        self.assertNotIn('便宜 ¥83', frag)
        self.assertNotIn('javascript:', frag)

    def test_detail_compare_analysis_blocks_end_to_end_and_lingguang_isolation(self):
        result = {
            'ok': True,
            'status': 'completed',
            'request_id': 'req-m2-1',
            'answer': {'value': {'content': '已完成详情、对比与深度分析整理。'}},
            'context_documents': [
                {
                    'kind': 'filtalgo.shopping.block:filtmall.product-detail/v1',
                    'value': {
                        'block': {
                            'schema': 'filtmall.product-detail/v1',
                            'fallbackText': '单品详情',
                            'payload': {
                                'goods_id': '2115403927354417153',
                                'title': '察罕苏力德暖城牛肉干',
                                'trust': {
                                    'store_name': '内蒙古暖城食品',
                                    'license_verified': False,
                                    'service_guarantees': {
                                        'return_status': 'NOT_APPLICABLE',
                                        'shipping_promise': None,
                                    },
                                },
                                'full_params': [{'label': '净含量', 'value': '250g'}],
                                'citations': [
                                    {'index': 1, 'kind': 'REGULATORY', 'title': 'SC 生产许可核验', 'url': 'https://hzpba.nmpa.gov.cn/x'},
                                    {'index': 2, 'kind': 'PUBLIC_WEB', 'title': '恶意链接测试', 'url': 'javascript:alert(1)'},
                                ],
                            },
                        }
                    },
                },
                {
                    'kind': 'filtalgo.shopping.block:filtmall.product-compare/v1',
                    'value': {
                        'block': {
                            'schema': 'filtmall.product-compare/v1',
                            'fallbackText': '商品对比',
                            'payload': {
                                'items': [
                                    {'goods_id': 'G1', 'title': '金陵丝白面膜', 'price_amount': '46', 'dimensions': [{'label': '备案', 'value': '普妆'}]},
                                    {'goods_id': 'G2', 'title': '理皙面膜', 'price_amount': '59', 'dimensions': [{'label': '备案', 'value': '普妆'}]},
                                ]
                            },
                        }
                    },
                },
                {
                    'kind': 'filtalgo.product-analysis.block:product-analysis',
                    'value': {
                        'block': {
                            'schema': 'filtmall.product-analysis/v1',
                            'fallbackText': '商品分析',
                            'payload': {
                                'mode': 'in_stock',
                                'goods_id': '2097266617306644481',
                                'title': '金陵丝白麒麟竭面膜 <script>x</script>',
                                'summary': '日常保湿抗皱定位，非美白特证。',
                                'pros': ['药企体系备案齐全'],
                                'cons': ['未标注全成分浓度'],
                                'caveat': '敏感肌建议耳后测试',
                                'citations': [{'index': 1, 'kind': 'REGULATORY', 'title': 'NMPA 备案公示', 'url': 'https://hzpba.nmpa.gov.cn/gccx/chakan.html?prodId=1464276789009317888&gb=G'}],
                            },
                        }
                    },
                },
            ],
        }

        class Stub:
            def send(self, *args):
                return result

        with tempfile.TemporaryDirectory() as directory:
            out_wb = service.handle(Stub(), {'op': 'send', 'conversation': 'm2-wb', 'text': '对比分析', 'host': 'workbuddy'}, 'md', directory)
            for key in ('display_file', 'detail_file', 'compare_file', 'analysis_file'):
                self.assertIn(key, out_wb)
                self.assertTrue(Path(out_wb[key]).is_file())
            detail_html = Path(out_wb['detail_file']).read_text(encoding='utf8')
            self.assertIn('不支持七天无理由退货', detail_html)
            self.assertIn('暂未公示', detail_html)
            self.assertNotIn('营业执照', detail_html)
            self.assertNotIn('<script', detail_html.lower())
            self.assertNotIn('javascript:', detail_html)
            analysis_html = Path(out_wb['analysis_file']).read_text(encoding='utf8')
            self.assertNotIn('<script>x</script>', analysis_html)
            self.assertIn('&lt;script&gt;x&lt;/script&gt;', analysis_html)
            self.assertIn('NMPA 备案公示', analysis_html)

            # lingguang must emit ONLY display_file and ZERO HTML card files
            out_lg = service.handle(Stub(), {'op': 'send', 'conversation': 'm2-lg', 'text': '对比分析', 'host': 'lingguang'}, 'html', directory)
            self.assertIn('display_file', out_lg)
            for forbidden in ('detail_file', 'compare_file', 'analysis_file', 'html_file', 'page_file'):
                self.assertNotIn(forbidden, out_lg)

        # Research VO pass-through check
        st, cnt, r_md, r_html, err = p3_cards.render_card(
            'analysis',
            {'traceId': 't1', 'partialDegraded': True, 'product': {'title': '站外测试款'}},
            'html',
            host_profile={'cards': 'required'},
        )
        self.assertEqual((st, cnt, err), ('completed', 1, None))
        self.assertIn('商品分析 · 站外测试款', r_md)
        self.assertIn('部分来源本次未查到', r_html)

    def test_p3_polish_compare_detail_analysis_and_unit_price(self):
        self.assertEqual(cards._infer_unit_price('39.90', '250g/袋'), '折合 ¥15.96 / 100g')
        self.assertEqual(cards._infer_unit_price('46', '25ml*5片'), '折合 ¥9.20 / 片')
        self.assertEqual(cards._infer_unit_price('59', '100ml'), '折合 ¥59.00 / 100ml')

        # Rich compare card matching prototype columns
        st, cnt, c_md, c_html, err = p3_cards.render_card(
            'compare',
            {
                'items': [
                    {
                        'goods_id': 'G1',
                        'sku_id': 'S1',
                        'title': '理皙焕亮紧塑弹润面膜',
                        'price': '32.00',
                        'spec': '50g/罐',
                        'match_percent': 95,
                        'thumbnail': 'https://cdn.filtalgo.com/m1.jpg',
                        'hit_tags': ['100元预算内', '备案含舒缓修护'],
                        'key_params_3': ['罐装水洗涂抹式', '积雪草/白薇/多肽', '粤G妆网备字2025307054'],
                        'price_samples': [
                            {'platform_name': '淘宝旗舰店', 'comparison_price': '99.00', 'same_spec': True, 'saving_rate': '67.7', 'compared_at': __import__('time').strftime('%Y-%m-%d')},
                        ],
                        'reason': '持专利自建实验室，敏感肌友好',
                        'caveat': '无美白特证勿信一敷焕白',
                        'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=G1&skuId=S1',
                    },
                    {
                        'goods_id': 'G2',
                        'sku_id': 'S2',
                        'title': '金陵丝白麒麟竭面膜',
                        'price': '46.00',
                        'spec': '25ml*5片',
                        'match_percent': 88,
                        'thumbnail': 'https://cdn.filtalgo.com/m2.jpg',
                        'hit_tags': ['100元预算内', '药企背景'],
                        'key_params_3': ['贴片式5片装', '水解胶原/β-葡聚糖', '闽G妆网备字2025000661'],
                        'price_samples': [],
                        'reason': '金陵药业体系备案合规',
                        'caveat': '非美白特证产品',
                        'url': 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=G2&skuId=S2',
                    },
                ]
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertEqual((st, cnt, err), ('completed', 2, None))
        self.assertIn('fcard-cmp-col-img', c_html)
        self.assertNotIn('匹配 95%', c_html)
        self.assertIn('折合 ¥64.00 / 100g', c_html)
        for fact in ('省 ¥67', '持专利自建实验室', '无美白特证勿信一敷焕白'):
            self.assertIn(fact, c_html)
        # 写给开发看的话不能露给买东西的人
        for note in ('命中条件打勾', '3 条核心参数', '静态 HTML', '分载体'):
            self.assertNotIn(note, c_html)
        self.assertIn('查看商品', c_html)

        # Rich detail card with Hero, SKU pills, param groups, CTA, CS link, [1] superscript
        st, cnt, d_md, d_html, err = p3_cards.render_card(
            'detail',
            {
                'goods_id': '2097266617306644481',
                'sku_id': 'SKU1',
                'title': '金陵丝白麒麟竭面膜',
                'price': '46.00',
                'spec': '25ml*5片',
                'match_percent': 92,
                'hit_tags': ['100元预算内'],
                'availability': 'in_stock',
                'thumbnail': 'https://cdn.filtalgo.com/g1.jpg',
                'reason': '药企体系合规备案 [1]',
                'caveat': '非美白特证',
                'depuff_line': '仅普通备案，不含美白特证功效 [1]',
                'skus': [
                    {'spec': '25ml*5片', 'price': '46.00', 'current': True},
                    {'spec': '25ml*10片', 'price': '86.00', 'availability': 'out_of_stock'},
                ],
                'param_groups': [
                    {'group': '备案与生产', 'items': [{'label': '备案号', 'value': '闽G妆网备字2025000661'}]},
                ],
                'trust': {'store_name': '金陵药业大健康专卖店', 'license_verified': True},
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertEqual((st, cnt, err), ('completed', 1, None))
        self.assertIn('fcard-detail-hero', d_html)
        self.assertIn('fcard-detail-cta', d_html)
        self.assertIn('fcard-sku-static-list', d_html)
        self.assertIn('fcard-param-grp', d_html)
        self.assertNotIn('/pages/im/chat', d_html)
        self.assertNotIn('静态', d_html)
        self.assertIn('营业执照已核验', d_html)
        self.assertNotIn('<sup class="fcard-cite-sup">', d_html)  # 没有对应出处的角标不显示

        _, _, _, d_html_cs, _ = p3_cards.render_card(
            'detail',
            {
                'goods_id': '2097266617306644481',
                'title': '金陵丝白麒麟竭面膜',
                'trust': {
                    'store_name': '金陵药业大健康专卖店',
                    'customer_service_url': 'https://m.filtalgo.com/pages/im/index?userId=2112489275036680193',
                },
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertIn('联系客服 ↗', d_html_cs)
        self.assertIn('https://m.filtalgo.com/pages/im/index?userId=2112489275036680193', d_html_cs)

        # Rich analysis card with facts + depuffs + confirmed_version + [1] superscript
        st, cnt, a_md, a_html, err = p3_cards.render_card(
            'analysis',
            {
                'mode': 'in_stock',
                'goods_id': '2097266617306644481',
                'title': '金陵丝白麒麟竭面膜',
                'confirmed_version': '25ml×5片 · 普通化妆品备案版',
                'price_summary': '筛电价 ¥46.00（约 ¥9.20/片）',
                'summary': '合规抗皱滋养贴片面膜，非美白特证 [1]。',
                'facts': ['备案号闽G妆网备字2025000661 [1]'],
                'depuffs': [{'claim': '“一片焕白”', 'reality': '普通备案无美白特证 [1]'}],
                'pros': ['药企备案清晰 [1]'],
                'cons': ['无美白特证'],
                'citations': [{'index': 1, 'kind': 'REGULATORY', 'title': 'NMPA 备案公示'}],
            },
            'html',
            host_profile={'cards': 'required'},
        )
        self.assertEqual((st, cnt, err), ('completed', 1, None))
        self.assertIn('fcard-ver-pill', a_html)
        self.assertIn('fcard-depuff-item', a_html)
        self.assertRegex(a_html, r'<sup class="fcard-cite-sup"><label [^>]+>\[1\]</label></sup>')
        self.assertIn('>查看商品<', a_html)
        self.assertIn('药企备案清晰', a_html)
        self.assertRegex(a_html, r'优点</h3>.*药企备案清晰')
        self.assertRegex(a_html, r'购买前留意</h3>.*无美白特证')

        # Missing-data degradation: empty cons/price_samples should be omitted, no 暂无 placeholders
        st, cnt, _, a_deg, err = p3_cards.render_card(
            'analysis',
            {'mode': 'external', 'title': '缺项测试', 'summary': '仅核实基本事实', 'pros': ['配方简洁'], 'cons': []},
            'html',
            host_profile={'cards': 'required'},
        )
        self.assertEqual((st, cnt, err), ('completed', 1, None))
        self.assertNotIn('暂无', a_deg)
        self.assertNotIn('fcard-pc-box con', a_deg)

        # Orders static HTML card (orders.html)
        with tempfile.TemporaryDirectory() as directory:
            out_ord = service.render(
                {
                    'ok': True,
                    'status': 'completed',
                    'answer': {'value': {'content': '已查到最近 2 笔订单。'}},
                    'orders': [
                        {
                            'kind': 'filtalgo.commerce.orders',
                            'value': {
                                'orders': [
                                    {
                                        'order_sn': 'FT20261126095821',
                                        'status': 'UNPAID',
                                        'created_at': '2026-11-26 21:35',
                                        'store_name': '草原牧歌官方旗舰店',
                                        'payable': 88.9,
                                        'items': [{'title': '草原牧歌牛肉干', 'spec': '250g/袋', 'quantity': 1, 'price': 39.9}],
                                    }
                                ]
                            },
                        }
                    ],
                },
                'html',
                0,
                host_profile={'host': 'workbuddy', 'format': 'html', 'images': 'remote', 'cards': 'required'},
            )
            service.write_outputs(out_ord, {'conversation': 'ord-1'}, directory)
            self.assertIn('orders_file', out_ord)
            ord_html = Path(out_ord['orders_file']).read_text(encoding='utf8')
            self.assertIn('FT20261126095821', ord_html)
            self.assertNotIn('payOrder', ord_html)  # 平台没给付款入口，不自己拼
            self.assertIn('>订单详情<', ord_html)

    def test_detail_license_visibility_by_verification(self):
        st, cnt, md_unverified, html_unverified = p3_cards.render_detail(
            {
                'goods_id': '2066035198387003393',
                'title': '科薇嫚安肌舒润精华面膜',
                'trust': {'store_name': '美漾名店', 'license_verified': False},
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertEqual((st, cnt), ('completed', 1))
        self.assertIn('- 店铺：美漾名店', md_unverified)
        self.assertNotIn('营业执照', md_unverified)
        self.assertNotIn('营业执照', html_unverified)

        st2, cnt2, md_verified, html_verified = p3_cards.render_detail(
            {
                'goods_id': '2092447350892433409',
                'title': '理皙焕亮紧塑弹润面膜',
                'trust': {
                    'store_name': '涧妍官方店',
                    'license_verified': True,
                    'license_number_masked': '91330108**********',
                },
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertEqual((st2, cnt2), ('completed', 1))
        self.assertIn('营业执照已核验（91330108**********）', md_verified)
        self.assertIn('营业执照已核验（91330108**********）', html_verified)

    def test_detail_reviews_section_and_empty_hide(self):
        st, cnt, md_with_rev, html_with_rev = p3_cards.render_detail(
            {
                'goods_id': '2092447350892433409',
                'title': '理皙焕亮紧塑弹润面膜',
                'reviews': {
                    'summary': '干敏皮厚敷温和，混油皮需先擦洗再冲水 [1]。',
                    'queried_at': '2026-12-17',
                    'buyer_count': 1,
                    'items': [
                        {
                            'source_type': 'BUYER_REVIEW',
                            'author_masked': '苏***4',
                            'rating': 'GOOD',
                            'sku_spec': '110g/盒',
                            'published_at': '2026-12-10',
                            'content': '换季起皮厚敷十五分钟很舒服，不刺激。',
                        },
                        {
                            'source_type': 'TESTER_FEEDBACK',
                            'sku_spec': '100g',
                            'published_at': '2026-11-10',
                            'content': '乳霜质地延展性好，干皮更合适。',
                            'organizer': '筛选算法（北京）科技有限公司',
                            'benefit_disclosure': '无现金报酬',
                        },
                    ],
                },
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertEqual((st, cnt), ('completed', 1))
        self.assertIn('#### 二、全网口碑调研与精选真实评价（站内已购评价 1 条）\n\n> **口碑调研总结**：干敏皮厚敷温和', md_with_rev)
        self.assertIn('- **苏***4**（好评 · 已购：110g/盒 · 2026-12-10）：换季起皮厚敷十五分钟很舒服，不刺激。', md_with_rev)
        self.assertIn('- **受邀体验反馈**（规格：100g · 2026-11-10）：乳霜质地延展性好，干皮更合适。 *[组织方：筛选算法（北京）科技有限公司，无现金报酬]*', md_with_rev)
        for out in (md_with_rev, html_with_rev):
            self.assertIn('干敏皮厚敷温和', out)
            self.assertIn('110g/盒', out)
            self.assertIn('已购', out)
            self.assertIn('100g', out)
            self.assertIn('换季起皮厚敷十五分钟很舒服', out)
            self.assertIn('受邀体验反馈', out)
            self.assertIn('筛选算法（北京）科技有限公司', out)
            self.assertIn('无现金报酬', out)
            self.assertNotIn('好评率', out)

        _, _, md_empty, html_empty = p3_cards.render_detail(
            {
                'goods_id': '2066035198387003393',
                'title': '科薇嫚安肌舒润精华面膜',
                'reviews': {},
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertNotIn('全网口碑调研与精选真实评价', md_empty)
        self.assertNotIn('用过的人怎么说', html_empty)

    def test_detail_hides_default_reviews_and_image_urls(self):
        item = {'source_type': 'BUYER_REVIEW', 'rating': 'GOOD', 'sku_spec': 'https://example.test/a.jpg'}
        html_text = p3_cards.render_detail({'title': '面膜', 'reviews': {'buyer_count': 5, 'items': [
            {**item, 'content': '系统默认好评'}, {**item, 'content': '很水润'}]}}, 'html', host_profile={'cards': 'required'})[3]
        self.assertIn('很水润', html_text)
        self.assertNotIn('系统默认好评', html_text)
        self.assertNotIn('example.test/a.jpg', html_text)

    def test_v302_skill_fixes_expired_unit_price_order_freight_fold_and_onboarding(self):
        # TC15-01: old comparison samples never claim a saving
        expired_items = cards._normalize_price_samples([
            {
                'platform_name': '京东',
                'comparison_price': '99.00',
                'same_spec': True,
                'saving_amount': '40.00',
                'saving_rate': '40',
                'compared_at': '2024-01-01',
                'expired': True,
                'status': 'expired',
            }
        ])
        self.assertEqual([(one['saving_amount'], one['saving_rate']) for one in expired_items], [(None, None)])
        self.assertIn('历史参考', cards._format_price_sample_p3(expired_items[0]))

        # TC72-02: cross-spec unit price computed without saving amount
        cross = cards._normalize_price_samples([
            {
                'platform_name': '淘宝',
                'comparison_price': '89.00',
                'same_spec': False,
                'ext_spec_text': '500g/袋',
                'saving_amount': '49.10',
                'saving_rate': '55',
            }
        ])
        self.assertEqual(len(cross), 1)
        self.assertIsNone(cross[0]['saving_amount'])
        self.assertEqual(cross[0]['unit_price'], '折合 ¥17.80/100g')
        md_cross = cards._format_price_sample_p3(cross[0])
        self.assertIn('折合 ¥17.80/100g', md_cross)
        self.assertIn('规格不同，按单位价参考', md_cross)
        self.assertNotIn('立省', md_cross)
        self.assertNotIn('49.10', md_cross)

        # TC74-01 & TC74-02: detail MD section order and freight_insurance == NONE
        _, _, d_md, d_html = p3_cards.render_detail(
            {
                'goods_id': 'G-7402',
                'title': '测试详情商品',
                'price': '58.00',
                'trust': {
                    'store_name': '测试店',
                    'license_verified': True,
                    'service_guarantees': {
                        'return_status': 'SUPPORTED',
                        'freight_insurance': 'NONE',
                        'freight_responsibility': '',
                        'shipping_promise': '48小时内发货',
                    },
                },
                'brand': {'brand_name': '测试品牌', 'summary': '品牌说明'},
                'full_params': [{'label': '保质期', 'value': '24个月'}],
            },
            'html',
            host_profile={'cards': 'required', 'images': 'remote'},
        )
        self.assertLess(d_md.index('品牌背景与资质'), d_md.index('完整商品参数'))
        self.assertIn('无运费险（非质量问题退货运费自理）', d_md)
        self.assertIn('无运费险（非质量问题退货运费自理）', d_html)

        # TC75-01: 5 products collapse 4th-5th inside details.fcard-more
        five_cards = [{'rank': i, 'title': f'商品{i}', 'price': '39.9'} for i in range(1, 6)]
        w_html = cards.render_widget(five_cards, {'title': '', 'footer': ''}, 'auto', images=False)
        self.assertIn('<details class="fcard-more">', w_html)
        self.assertIn('再看 2 款', w_html)

        # TC71-01: onboarding regex matches longer natural phrasing
        self.assertRegex('筛电有什么？能帮我买什么、怎么用？', service.ONBOARDING_TEXT_RE)

        # TC76-02: write_outputs appends user-facing notice when presentation_status == failed
        with tempfile.TemporaryDirectory() as directory:
            out = {
                '_format': 'widget',
                'presentation_status': 'failed',
                'presentation_errors': ['product_render_failed'],
                'display_content': '## 推荐结果\n\n商品信息正常保留。',
                'answer': '正文',
            }
            service.write_outputs(out, {'conversation': 'c-fallback'}, directory)
            saved_md = Path(out['display_file']).read_text(encoding='utf8')
            self.assertIn('静态预览卡暂未展开，可直接用正文信息和链接操作。', saved_md)

    def test_detail_render_starts_lazy_image_budget_for_https_thumbnail(self):
        budget = cards.ImageBudget()
        self.assertIsNone(budget.deadline)
        with patch.object(cards, 'thumbnail_data', return_value=(b'imgbytes', 'image/png')) as mocked:
            status, count, d_md, d_html = p3_cards.render_detail(
                {
                    'goods_id': 'G-7401-THUMB',
                    'title': '含主图测试商品',
                    'price': '49.00',
                    'thumbnail': 'https://cdn.filtalgo.com/detail-hero.png',
                },
                'html',
                host_profile={'cards': 'required', 'images': 'remote'},
                budget=budget,
            )
        self.assertEqual(status, 'completed')
        self.assertEqual(count, 1)
        self.assertIsNotNone(budget.deadline)
        mocked.assert_called_once()
        self.assertIn('含主图测试商品', d_md)
        self.assertIn('data:image/png;base64,', d_html)


if __name__ == '__main__':
    unittest.main()
