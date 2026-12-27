"""出处编号要连续、能点开；卡片打开时聊天只给短正文，涉及交易的一律给完整正文。"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_facts
import card_study
import card_views
import cards
import chat_brief
import citations
import p3_cards
import service

FACT = '公开数据：每100g约117千卡、蛋白质16.8g、脂肪2.8g，优于猪肉肠（每100g 300千卡）[1]'
MODEL = {'mode': 'external', 'title': '大胖棍鸡肉肠', 'summary': '适合解馋，不适合当正餐[1][4]。', 'facts': [FACT, '第三方数据库的数据[9]'],
         'pros': ['肉感扎实[2]'], 'cons': ['钠含量没查到[4]'], 'price_summary': '公开信息约4–5元/根',
         'depuffs': [{'claim': '配料干净', 'reality': '未核验到配料表原件[4]'}, {'claim': '高蛋白', 'reality': '在肉肠里不错[1]'}],
         'citations': [{'index': n, 'title': t, 'url': None} for n, t in ((1, '营养成分数据'), (2, '公开测评分享'), (3, '没有引用的页面'), (4, '多口味与单根价格信息'))]}
ANSWER = '**结论：解馋可以。** 筛电没有卖。\n\n**几个事实**\n- 很多内容\n\n### 参考资料\n[1] [每100g营养成分数据](https://a.example/1)\n[2] [完全无关的标题](https://a.example/2)\n[4] [多口味单根价格信息](https://a.example/4)'


def result(model, **more):
    block = {'value': {'block': {'schema': 'filtmall.product-analysis/v1', 'payload': model}}}
    return {'ok': True, 'status': 'completed', 'answer': {'value': {'content': ANSWER}}, 'context_documents': [block], **more}


class CitationTests(unittest.TestCase):
    def test_numbers_are_continuous_and_match(self):
        fixed, rows = citations.align(MODEL, cards._normalize_citations)
        self.assertEqual([row['index'] for row in rows], [1, 2, 3])
        self.assertEqual(rows[2]['title'], '多口味与单根价格信息')
        self.assertEqual(fixed['summary'], '适合解馋，不适合当正餐[1][3]。')
        self.assertNotIn('[9]', str(fixed))
        self.assertIn('[4]', MODEL['summary'])  # 不改传进来的数据

    def test_url_only_when_number_and_title_agree(self):
        urls = [row['url'] for row in citations.fill_urls(MODEL, ANSWER)['citations']]
        self.assertEqual(urls, ['https://a.example/1', None, None, 'https://a.example/4'])

    def test_every_mark_leads_somewhere(self):
        page = p3_cards.render_analysis(citations.fill_urls(MODEL, ANSWER), 'html', {'images': 'none'})[3]
        marks = re.findall(r'<sup class="fcard-cite-sup">(.*?)</sup>', page)
        self.assertTrue(marks)
        for mark in marks:
            target = re.search('(?:href|for)="([^"]+)"', mark).group(1)  # 有网址的点开，没网址的升起“看过的资料”那张
            self.assertTrue(target.startswith('https://a.example/') or 'type="radio"' in page and 'id="%s"' % target in page, target)
        self.assertNotIn('javascript', p3_cards.render_analysis({**MODEL, 'citations': [{'index': 1, 'title': 'x', 'url': 'javascript:1'}]}, 'html', {'images': 'none'})[3])


class MetricTests(unittest.TestCase):
    def test_only_numbers_that_were_written(self):
        view = {'facts': [FACT, '第三方数据库的数据'], 'price_summary': '约4–5元/根', 'in_stock': False, 'caveat': ''}
        rows, note = card_facts.metrics(view)
        self.assertEqual(rows, [('网上价，每根', '4–5 元'), ('热量', '117 千卡'), ('蛋白质', '16.8 g'), ('脂肪', '2.8 g')])
        self.assertIn('第三方', note)
        self.assertNotIn('30 元', str(card_facts.metrics({**view, 'price_summary': '参考价约30元上下'})))
        self.assertEqual(card_facts.metrics({**view, 'facts': ['蛋白质很高', '脂肪2g']}), ([], ''))

    def test_numbers_do_not_become_the_verdict(self):
        summary = '原味每100g 蛋白质16.8g、脂肪2.8g、钠556mg，一根130g约152kcal，在同类里属蛋白偏高的一档；但它是深加工肉肠。'
        told = '**结论：作为控卡加餐的蛋白肠，大胖棍原味值得买：营养数据确实扎实，只是它属于深加工肉肠。**'
        self.assertEqual(card_views.verdict(summary, told), ('作为控卡加餐的蛋白肠，大胖棍原味值得买', '营养数据确实扎实，只是它属于深加工肉肠'))
        self.assertEqual(card_views.verdict(summary, '我不能给你一个“值不值得买”的结论')[0], '在同类里属蛋白偏高的一档')
        self.assertEqual(card_views.verdict(summary)[0], '在同类里属蛋白偏高的一档')

    def test_condition_stays_with_the_verdict(self):
        told = '先给结论：**如果把这款鸡肉肠当作“取代普通零食的加餐”，值得买；如果希望靠吃它“减肥”，期望需要降低。** 同时，商城无此同款在售。'
        lead, rest = card_views.verdict('每100g约117千卡、蛋白16.8g、脂肪2.8g，属加工肉肠', told)
        self.assertEqual(lead, '当作“取代普通零食的加餐”，值得买')
        self.assertEqual(rest, '如果希望靠吃它“减肥”，期望需要降低')

    def test_other_sites_pictures_never_show_broken(self):
        self.assertEqual(p3_cards._inline_img_src('https://g.search.alicdn.com/a.jpg', cards.ImageBudget(0)), '')
        self.assertTrue(p3_cards._inline_img_src('https://x.oss-cn-beijing.aliyuncs.com/a.jpg', cards.ImageBudget(0)))

    def test_label_numbers_are_not_blamed_on_a_database(self):
        view = {'facts': ['每100g：蛋白质16.8g、脂肪2.8g', '有第三方委托检验报告'], 'in_stock': False, 'price_summary': '', 'caveat': ''}
        self.assertNotIn('第三方', card_facts.metrics(view)[1])

    def test_proof_mark(self):
        self.assertEqual(card_facts.proof('未核验到配料表原件'), '没查到依据')
        self.assertEqual(card_facts.proof('在肉肠里不错'), '')


class PickTests(unittest.TestCase):
    def test_short_names_still_count_as_named(self):
        titles = ('阿恋 草原手撕牛肉 250g', '阿恋 黄柿子牛肉干 独立小包装休闲肉类零食', '察罕苏力德暖城牛肉干', '阿恋 手撕奶芙 260g', '阿恋 手撕奶芙 500g')
        items = [{'title': title, 'schema': cards.CARD_SCHEMAS[0]} for title in titles]
        kept = cards.select_for_answer(items, '低钠选阿恋 草原手撕牛肉，高蛋白选阿恋 黄柿子牛肉干，小包选察罕苏力德暖城牛肉干。')
        self.assertEqual([card['title'] for card in kept], list(titles[:3]))
        self.assertNotIn(titles[3], [card['title'] for card in cards.select_for_answer(items, '察罕苏力德暖城牛肉干比阿恋 手撕奶芙好')])

        crisp = [{'title': title, 'schema': cards.CARD_SCHEMAS[0]} for title in ('察罕苏力德牛薄脆 芥末味', '阿恋 飞刀牛肉')]
        self.assertEqual(len(cards.select_for_answer(crisp, '低钠选阿恋飞刀牛肉，换口味选察罕苏力德牛薄脆')), 2)

    def test_places_and_first_half_of_a_name_count(self):
        titles = ('阿恋 黄柿子牛肉干 独立小包装休闲肉类零食', '察罕苏力德暖城牛肉干', '察罕苏力德牛薄脆 香辣味', '阿恋 手撕奶芙 260g')
        items = [{'title': title, 'schema': cards.CARD_SCHEMAS[0], 'rank': rank} for rank, title in enumerate(titles, 1)]
        told = '前两款有独立小包装：阿恋黄柿子牛肉干糖最低；察罕苏力德暖城是10g×25小条；更看重高蛋白可以看第三款牛薄脆。'
        self.assertEqual([card['rank'] for card in cards.select_for_answer(items, told)], [1, 2, 3])
        self.assertEqual([card['rank'] for card in cards.select_for_answer(items, '察罕苏力德暖城小条装方便')], [2])

    def test_all_three_when_the_answer_says_three(self):
        items = [{'title': title, 'schema': cards.CARD_SCHEMAS[0], 'rank': rank} for rank, title in enumerate(('科薇嫚安肌舒润精华面膜 一盒装', '理皙焕亮紧塑弹润面膜 50g/盒', '颐花品 烟酰胺焕颜面膜'), 1)]
        count = lambda told: [card['rank'] for card in cards.select_for_answer(items, told)]
        self.assertEqual(count('三款都在100元以内，优先看科薇嫚安肌舒润，修护紧致可选理皙，再考虑颐花品。'), [1, 2, 3])
        self.assertEqual(count('优先看科薇嫚安肌舒润，另外三款没有库存。'), [1])
        self.assertEqual(count('科薇嫚安肌舒润最合适，第三款不建议。'), [1, 3])

    def test_headline_is_a_judgement(self):
        self.assertEqual(card_facts.judgement('这是即食零食，口味多，控卡期解馋值得买；但蛋白不高，当正餐不划算'), ('控卡期解馋值得买', '但蛋白不高，当正餐不划算'))
        self.assertEqual(card_facts.judgement('筛电无同款在售，配料表暂无法核实；属高蛋白鸡肉肠'), ('配料表暂无法核实', '属高蛋白鸡肉肠'))
        self.assertEqual(card_facts.judgement('按公开资料看，它属于热量偏低的鸡肉肠（约117千卡/100g）；但钠没核实，建议看清包装再决定'), ('建议看清包装再决定', '属于热量偏低的鸡肉肠'))
        self.assertIsNone(card_facts.judgement('适合日常补水，敏感肌先试用'))


class BriefTests(unittest.TestCase):
    def test_lead_stops_before_any_list(self):
        self.assertEqual(chat_brief.lead('结论在这[1]。\n\n三点判断：\n1. 甲\n2. 乙'), '结论在这。')
        self.assertEqual(chat_brief.lead('结论。\n\n**配料（本次核实的是鸡肉金枪鱼口味）**\n\n- 甲'), '结论。')
        self.assertEqual(chat_brief.lead('结论。\n\n**已核实（甲）：**\n- 乙'), '结论。')

    def run_once(self, reply, host='workbuddy'):
        class Stub:
            def send(self, *args):
                return reply
        with tempfile.TemporaryDirectory() as directory:
            out = service.handle(Stub(), {'op': 'send', 'conversation': 'b', 'text': '用户已经认准是这一款，直接分析：鸡肉肠', 'host': host}, 'md', directory)
            return out, {key: Path(out[key]).read_text(encoding='utf8') for key in ('brief_file', 'display_file') if key in out}

    def test_short_only_beside_an_open_card(self):
        out, text = self.run_once(result(MODEL))
        self.assertIn('analysis_file', out)
        self.assertIn('结论：解馋可以', text['brief_file'])
        self.assertNotIn('很多内容', text['brief_file'])
        self.assertIn('很多内容', text['display_file'])
        for host in ('lingguang', 'today', 'qianwen', 'default'):
            self.assertNotIn('brief_file', self.run_once(result(MODEL), host)[0], host)

    def test_trade_and_login_always_get_the_full_text(self):
        self.assertNotIn('brief_file', self.run_once(result(MODEL, cart={'status': 'current', 'items': []}))[0])
        self.assertNotIn('brief_file', self.run_once(result(MODEL, authorization_url='https://m.filtalgo.com/x'))[0])

    def shop(self, schema, model, answer):
        out, text = self.run_once({'ok': True, 'status': 'completed', 'answer': {'value': {'content': answer}},
                                   'context_documents': [{'value': {'block': {'schema': schema, 'payload': model}}}]})
        self.assertNotRegex(text['brief_file'], r'¥|元|https?:|\*\*|有货|已发布|如下|(?m:^\d\. )')
        self.assertIn(answer.split('\n')[0], text['display_file'])  # 完整正文一句不少
        return out, text['brief_file']

    def test_detail_says_the_point_not_the_listing(self):
        model = {'title': '黄柿子牛肉干', 'goods_id': '1', 'price': '70', 'hit_tags': ['低糖0.6g/100g', '独立小包装'], 'caveat': '不支持七天无理由退货；配料含味精',
                 'trust': {'service_guarantees': {'return_status': 'NOT_APPLICABLE'}}}
        for answer in ('第 1 款详情已发布，下面是要点：\n\n**黄柿子牛肉干 · 70元**（页面快照，库存 100）\n\n- 甲', '这款是黄柿子牛肉干，价格 70 元，目前有货。\n\n**规格**\n- 甲', '**规格**\n- 甲'):
            out, brief = self.shop('filtmall.product-detail/v1', model, answer)
            self.assertIn('detail_file', out)
            self.assertIn('特点：低糖0.6g/100g，独立小包装。', brief)
            self.assertEqual(brief.count('不支持七天无理由退货'), 1)
        self.assertIn('更适合办公室分着吃', self.shop('filtmall.product-detail/v1', model, '详情已发布。它更适合办公室分着吃。\n\n- 甲')[1])

    def test_compare_says_who_picks_which(self):
        model = {'items': [{'title': '理皙焕亮紧塑弹润面膜 110g/盒', 'goods_id': '1', 'price': '59', 'reason': '保湿功效最全'},
                           {'title': '科薇嫚安肌舒润精华面膜 一盒装', 'goods_id': '2', 'price': '29.9', 'reason': '配方里没有香精'}]}
        told = '三款都已并排对比，结论如下：\n\n- **只想补水、肤质偏敏感**：理皙焕亮紧塑弹润面膜（59元），要清洗。\n- **如果想省预算：**科薇嫚安肌舒润精华面膜（29.9元）\n- **关于孕妇**：都没有标注'
        out, brief = self.shop('filtmall.product-compare/v1', model, told)
        self.assertIn('compare_file', out)
        self.assertIn('只想补水、肤质偏敏感，选理皙焕亮紧塑弹润面膜；想省预算，选科薇嫚安肌舒润精华面膜。', brief)
        told = '三款对比如上。\n\n**按需直接选**\n- 想均衡、又怕咸：**第 1 款 理皙焕亮紧塑弹润面膜**（¥59）——好\n- 预算紧：第 2 款（¥29.9）'
        self.assertIn('想均衡、又怕咸，选理皙焕亮紧塑弹润面膜；预算紧，选第 2 款。', self.shop('filtmall.product-compare/v1', model, told)[1])
        told = '按温和来比较，差异主要在功效的侧重点不同。\n\n**1. 科薇嫚安肌舒润精华面膜（29.9元，28ml×5片×两盒装）**\n成分最简洁，是最划算的选择。'
        brief = self.shop('filtmall.product-compare/v1', model, told)[1]
        self.assertNotRegex(brief, '成分最简洁|侧重')  # 小标题下面的话单独拿出来，不知道说的是谁
        self.assertIn('保湿功效最全', brief)
        self.assertIn('要补水先看科薇嫚，敏感肌更适合理皙。', self.shop('filtmall.product-compare/v1', model, told + '\n\n**建议**：要补水先看科薇嫚，敏感肌更适合理皙。')[1])
        told = '1. **最稳妥**：甲\n\n按你的条件，优先看理皙；想省钱，就选科薇嫚。'
        self.assertIn('按你的条件，优先看理皙；想省钱，就选科薇嫚。', self.shop('filtmall.product-compare/v1', model, told)[1])
        long = [{'title': '户外大师男士通勤户外休闲运动尼龙斜挎包', 'hit_tags': ['带电脑插袋']}, {'title': '户外大师男士手提单肩邮差包斜挎包', 'hit_tags': ['可手提']}]
        self.assertTrue(chat_brief.build('', long, kind='compare').startswith('第 1 款：带电脑插袋；第 2 款：可手提。'))
        brief = self.shop('filtmall.product-compare/v1', model, '**参数**\n- 甲')[1]
        self.assertIn('理皙焕亮紧塑弹润面膜：保湿功效最全；科薇嫚安肌舒润精华面膜：配方里没有香精。', brief)

    def test_a_name_that_fits_two_or_none_is_dropped(self):
        items = [{'title': '阿恋牛肉干 原味'}, {'title': '阿恋牛肉干 香辣'}]
        for said in ('阿恋牛肉干，便宜', '不确定是哪一款', ''):
            self.assertEqual(chat_brief.named(said, items), '', said)


class WordingTests(unittest.TestCase):
    def test_stock_is_only_written_when_it_matters(self):
        for state, shown in (('in_stock', ''), ('low_stock', '库存紧张'), ('out_of_stock', '缺货')):
            card = {'title': '牛肉干', 'price': '70', 'url': 'https://m.filtalgo.com/a', 'availability': state, 'unit_price': '¥35 / 100g', 'hit_tags': ['独立小包装']}
            for text in (cards.render_markdown([card], {'title': '', 'footer': ''}), cards.render_markdown_p3([card]), cards.render_widget([card], {}, 'auto', images=False)):
                self.assertNotIn('有货', text)
                self.assertIn(shown, text)
            self.assertIn('¥35 / 100g', cards.render_markdown_p3([card]))  # 去掉有货，单价还在

    def test_a_dash_does_not_glue_the_verdict(self):
        verdict = card_study.verdict
        self.assertEqual(verdict('', '核验结论：配料很干净，但钠偏高——值得买，前提是你愿意控量。'), ('值得买，前提是你愿意控量', '配料很干净，但钠偏高'))
        self.assertEqual(verdict('', '结论：值得买——但更适合当零食')[0], '值得买，但更适合当零食')
        self.assertEqual(verdict('', '结论：适合干皮——油皮不建议买')[0], '适合干皮，油皮不建议买')
        self.assertIn('神奇面霜——经典款', card_facts.undash('神奇面霜——经典款'))


if __name__ == '__main__':
    unittest.main()
