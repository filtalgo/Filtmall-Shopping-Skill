"""新样子：三款并排、点开一款、标签页、登录卡。都是静态的，每一页都点得到，退得回来。"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_facts
import card_kit
import card_study
import card_views
import cards
import p3_cards
import service

MODEL = {'mode': 'in_stock', 'title': '飞刀牛肉', 'goods_id': '1', 'summary': '高蛋白属实，但脂肪不低、不支持七天无理由退货，适合爱吃干香肉干的人。',
         'price_summary': '站内在售 68 元/100g', 'pros': ['钠478mg/100g（24%NRV），明显低于同类'], 'cons': ['脂肪22.6g/100g，不算低脂', '不支持七天无理由退货，拆封难退'],
         'facts': ['营养成分表（每100g）：能量2055kJ（24%NRV）、蛋白质67.5g（113%NRV）、钠478mg（24%NRV）', '配料表：牛肉、酱油'],
         'depuffs': [{'claim': '高蛋白', 'reality': '属实：远超国家标准[1]'}, {'claim': '8小时锁鲜', 'reality': '页面未见检测报告'}],
         'citations': [{'index': 1, 'title': '国家标准'}]}



def bags(count):
    return [{'title': '%s号包' % name, 'price': '188.00', 'rank': at, 'url': 'https://m.filtalgo.com/%d' % at, 'reason': '主袋很大，能放电脑', 'hit_tags': ['轻', '防水%d' % at], 'caveat': '只有黑色；肩带偏窄，背久了会累',
             'dimensions': ['容量 20L'], 'trust': {'store_name': '示例店', 'license_verified': True, 'service_guarantees': {'return_status': 'NOT_APPLICABLE'}},
             'price_samples': [{'platform_name': '天猫', 'comparison_price': '223', 'same_spec': True, 'saving_amount': '35', 'compared_at': __import__('time').strftime('%Y-%m-%d')}]} for at, name in enumerate('甲乙丙丁戊'[:count], 1)]


class NewLookTests(unittest.TestCase):
    def setUp(self):
        self.page = p3_cards.render_analysis(MODEL, 'html', {'images': 'none'})[3]

    def test_every_page_is_reachable_without_script(self):
        for page in (self.page, cards.render_widget(bags(3), {}, 'auto', images=False)):
            self.assertNotIn('<script', page)
            radios = re.findall(r'<input type="radio" name="\w+" id="([\w-]+)"', page)
            self.assertGreater(len(radios), 2); self.assertEqual(len(radios), len(set(radios)))
            self.assertEqual(len(re.findall('<input[^>]+ checked', page)), 1)
            for one in radios:
                self.assertIn('for="%s"' % one, page)

    def test_three_side_by_side_then_the_rest_folded(self):
        page = cards.render_widget(bags(5), {}, 'auto', images=False)
        self.assertIn('style="--n:3"', page); self.assertIn('再看 2 款', page)
        self.assertEqual(page.count('class="hit"'), 3)
        self.assertEqual(page.count('>查看商品<'), 5)
        self.assertNotIn('class="hit"', cards.render_widget(bags(1), {}, 'auto', images=False))

    def test_missing_picture_keeps_its_place(self):
        rows = bags(3)
        rows[0]['thumbnail'] = rows[1]['thumbnail'] = 'data:image/png;base64,AA=='
        page = cards.render_widget(rows, {}, 'auto')
        self.assertEqual(page.count(' class="photo'), 3)
        self.assertIn('第 3 款，图片暂不可用', page)

    def test_opened_product_keeps_what_the_old_card_had(self):
        page = cards.render_widget(bags(2), {}, 'auto', images=False)
        for text in ('肩带偏窄', '容量 20L', '天猫同款同规格 ¥223', '示例店，营业执照已核验', '不支持七天无理由退货'):
            self.assertIn(text, page)
        self.assertNotRegex(page, r'\d+%\s*匹配|匹配\s*\d+%')

    def test_opened_product_says_things_once(self):
        """和 MCP、DSH 的详情同一套：上面写过的下面不再写，推荐理由留给聊天。"""
        row = {**bags(1)[0], 'reason': '主袋很大，能放电脑；背着去上班正合适', 'caveat': '钠偏高；页面没写糖含量', 'dimensions': ['净含量 250克', '参考价 79元', '备案号 甲1号'], 'certificate': {'type': 'REGISTRATION', 'number': '甲1号'}}
        page = cards.render_widget([row], {}, 'auto', images=False)
        deep = page.split('class="deep"')[1]
        self.assertEqual(re.findall('<dt>(.*?)</dt>', deep), ['参数', '备案', '店铺'])
        for text in ('钠偏高', '页面没写糖含量', '净含量 250克', '甲1号'):
            self.assertEqual(page.count(text), 1, text)
        for text in ('参考价 79元', '背着去上班正合适'):
            self.assertNotIn(text, page)
        self.assertIn('买前先看', page)

    def test_return_policy_sits_in_one_place(self):
        freight = '质量问题、错发、漏发由商家承担退货运费，个人原因由用户承担；平台暂不提供运费险'
        row = {**bags(1)[0], 'trust': {'store_name': '示例店', 'service_guarantees': {'return_status': 'SUPPORTED', 'freight_responsibility': freight, 'shipping_promise': '48 小时内发货'}}}
        page = cards.render_widget([row], {}, 'auto', images=False)
        self.assertIn('<b class="inn">支持七天无理由退货，自己不想要时运费自付</b><b class="inn">48 小时内发货</b>', page)
        self.assertNotIn('<dt>退货', page)
        self.assertNotIn('买前先看', cards.render_widget([{**row, 'trust': {}}], {}, 'auto', images=False))

    def test_price_row_only_when_it_adds_something(self):
        row, sample = bags(1)[0], bags(1)[0]['price_samples'][0]
        self.assertNotIn('<dt>比价</dt>', cards.render_widget([row], {}, 'auto', images=False))
        self.assertIn('<dt>比价</dt>', cards.render_widget([{**row, 'price_samples': [sample, {**sample, 'platform_name': '京东', 'comparison_price': '230'}]}], {}, 'auto', images=False))
        self.assertIn('暂无同款同规格的比价数据', cards.render_widget([{**row, 'price_samples': []}], {}, 'auto', images=False))

    def test_words(self):
        for dull in ('NRV', 'kJ</small>'):
            self.assertNotIn(dull, self.page)
        for text in ('不支持七天无理由退货', '无依据', '属实', '但脂肪不低', '491<small>千卡'):
            self.assertIn(text, self.page)
        self.assertIn('<u>¥</u>68<', self.page)
        self.assertEqual([card_kit.tidy(text) for text in ('¥344.00', '¥59.80', '1.005')], ['¥344', '¥59.80', '1.005'])

    def test_opening_line_becomes_the_title(self):
        summary = '属于风干牛肉脆：每100g蛋白质67.5g、钠478mg，单价偏高，且不支持七天无理由退货'
        self.assertEqual(card_views.verdict(summary, '**结论：可以买，但更适合当“高蛋白解馋小零食”，而不是日常大口吃的肉食替代。**'),
                         ('可以买，但更适合当“高蛋白解馋小零食”', '而不是日常大口吃的肉食替代'))
        self.assertFalse(card_views.verdict('每100g蛋白质67.5g、钠478mg，且不支持退货')[0].startswith('且'))

    def test_nutrition_with_daily_share_in_brackets(self):
        rows, _ = card_facts.nutrition(['营养成分表（每100g）：能量 2055kJ（24%）、蛋白质 67.5g（NRV 113%）、脂肪 22.6g（38%）、钠 478mg（24%）[1]'])
        self.assertEqual(rows, [('热量', '491 千卡'), ('蛋白质', '67.5 g'), ('脂肪', '22.6 g'), ('钠', '478 mg')])

    def test_stamp_only_when_said(self):
        self.assertEqual([card_study.stamp(text) for text in ('属实：达标', '未见检测报告', '指投料比例，并非成品占比', '与参数里的“风干”不一致，未提供报告', '口感因人而异')], ['属实', '无依据', '未说全', '不一致', ''])


class LoginCardTests(unittest.TestCase):
    URL = 'https://buyer.example/code?user_code=AB&x=1'

    def ask(self, directory, host, url=URL):
        class Fake:
            def send(self, *args):
                return {'ok': True, 'status': 'authorization_required', 'authorization_url': url, 'message': '请打开链接完成商城授权'}
        return service.handle(Fake(), {'op': 'send', 'conversation': 'login-' + host, 'text': '查一下购物车', 'host': host}, 'md', directory)

    def test_card_carries_the_same_link(self):
        with tempfile.TemporaryDirectory() as directory:
            out = self.ask(directory, 'workbuddy')
            self.assertEqual(out['authorization_url'], self.URL)
            self.assertEqual(out['html_file'], out['login_file'])
            self.assertNotIn('brief_file', out)
            page = Path(out['login_file']).read_text(encoding='utf8')
            self.assertIn('href="https://buyer.example/code?user_code=AB&amp;x=1"', page)
            self.assertNotIn('<script', page)
            if os.name != 'nt':
                self.assertEqual(Path(out['login_file']).stat().st_mode & 0o777, 0o600)

    def test_no_card_where_cards_are_off_or_the_link_is_bad(self):
        with tempfile.TemporaryDirectory() as directory:
            for host in ('lingguang', 'today'):
                self.assertNotIn('login_file', self.ask(directory, host))
            self.assertNotIn('login_file', self.ask(directory, 'workbuddy', 'javascript:alert(1)'))


if __name__ == '__main__':
    unittest.main()
