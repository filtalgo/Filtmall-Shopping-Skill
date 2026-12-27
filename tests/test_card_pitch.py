"""几款放在一起时：适合谁、第几款、共同点，都只能来自回答和标签。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_pitch
import cards
import chat_brief

ANSWER = ('先说结论：要轻便省事优先看第1款（188元尼龙斜挎，明确标14英寸）；看重防水和分区收纳看第2款（228元）；'
          '预算紧、想手提斜挎两用看第3款（178元起）。三款均在300元以内。')
TAGS = (['14英寸电脑', '尼龙斜挎', '300元以内'], ['14英寸电脑', '轻度防水', '单肩斜挎'], ['14英寸电脑', '单肩手提'])


def bags():
    return [{'title': '%s号通勤斜挎包' % name, 'price': '%d' % (238 - at * 20), 'rank': at, 'hit_tags': list(TAGS[at - 1]), 'reason': '%d28元，是其中一款' % at,
             'schema': cards.CARD_SCHEMAS[0]} for at, name in enumerate('甲乙丙', 1)]


class PitchTests(unittest.TestCase):
    def test_who_comes_from_the_answer(self):
        self.assertEqual(card_pitch.who_for(ANSWER), {1: '要轻便省事', 2: '看重防水和分区收纳', 3: '预算紧、想手提斜挎两用'})
        self.assertEqual(card_pitch.who_for('三款都在100元以内：想最省钱、主打补水选第1款甲，想要涂抹面膜选第 2 款乙'), {1: '想最省钱、主打补水', 2: '想要涂抹面膜'})
        for text in ('第1款的完整详情已展开', '我看不到你说的“第1款”是哪一件', '回复「查看第 1 款详情」', ''):
            self.assertEqual(card_pitch.who_for(text), {}, text)

    def test_negated_choice_is_not_a_pitch(self):
        self.assertEqual(card_pitch.who_for('想要防水的不要选第1款，看重轻便不建议买第2款'), {})

    def test_price_is_never_the_headline(self):
        self.assertEqual(card_pitch.headline('甲包', '228元，是三款里唯一防水的', ['300元以内', '轻度防水', '单肩斜挎']), '轻度防水，单肩斜挎')
        self.assertEqual(card_pitch.headline('甲包', '小号178元、大号198元，最便宜', []), '甲包')

    def test_pitch_reads_on_its_own(self):
        tags = ['独立小包装', '糖0.6g']
        for reason in ('既标注独立小包装，营养成分表又单独标出糖', '这一款在糖和钠上最轻：碳水1.0克', '不想敷布膜、干皮想厚敷时可选：含积雪草', '同时标注保湿与舒缓，成分表', '筛电在卖，零食'):
            self.assertEqual(card_pitch.headline('甲', reason, tags), '独立小包装，糖0.6g', reason)
        self.assertEqual(card_pitch.headline('甲', '质地温和，续航10小时', tags), '质地温和，续航10小时')

    def test_title_is_the_product_name(self):
        rows = [{'title': name, 'price': '70', 'rank': at, 'reason': '既标注独立小包装，又写明糖', 'hit_tags': ['风干']} for at, name in enumerate(('阿恋 黄柿子牛肉干 独立小包装零食', '阿恋 特干牛肉干 罐装散条零食'), 1)]
        page = cards.render_widget(rows, {}, 'auto', images=False)
        self.assertRegex(page, '<p class="say"[^>]*><span class="out">阿恋 黄柿子牛肉干</span><span class="inn">阿恋 黄柿子牛肉干 独立小包装零食</span></p>')
        self.assertIn('阿恋 黄柿子牛肉干 独立小包装零食', page)  # 点开有全名
        self.assertNotIn('既标注独立小包装</p>', page)
        same = [{**row, 'title': '阿恋 特干牛肉干 ' + size} for row, size in zip(rows, ('100g', '200g'))]
        self.assertRegex(cards.render_widget(same, {}, 'auto', images=False), '<p class="say"[^>]*>阿恋 特干牛肉干 200g</p>')  # 短名撞了用全名

    def test_no_null_price(self):
        for value in ('null', 'None', None, ''):
            self.assertIsNone(cards.money(value))

    def test_numbers_follow_the_chat(self):
        items = bags()
        card_pitch.attach_who(items, ANSWER)
        page = cards.render_widget([items[0], items[2]], {}, 'auto', images=False)
        self.assertIn('aria-label="第 3 款"', page)
        self.assertNotIn('aria-label="第 2 款"', page)
        self.assertNotIn('预算紧、想手提斜挎两用', page)  # 适合谁聊天里说过，卡片不再写，和 MCP、DSH 一样
        brief = chat_brief.build('', [items[0], items[2]])
        self.assertIn('第 3 款：14英寸电脑，单肩手提', brief)
        self.assertNotRegex(brief, '¥|丙号')  # 不逐款列名称和价格
        self.assertNotIn('第 3 款：', chat_brief.build(ANSWER, [items[0], items[2]]))  # 有结论就用结论
        self.assertEqual(card_pitch.numbers([{'rank': 1}, {'rank': 1}]), [1, 2])

    def test_cheap_only_on_the_cheapest(self):
        items = [{'rank': 1, 'price': '188'}, {'rank': 2, 'price': '198'}, {'rank': 3, 'price': '228'}]
        card_pitch.attach_who(items, '想要价格最低看第1款；预算更省、能接受搭扣闭合看第2款；预算紧看第3款')
        self.assertEqual([item['who'] for item in items], ['想要价格最低', '能接受搭扣闭合', ''])

    def test_plain_words(self):
        self.assertEqual(card_pitch.kit.short('14英寸为SPU整体标注，小号SKU没写'), '14英寸为整个型号标注，小号规格没写')
        self.assertEqual(card_pitch.headline('甲包', '两款都能装14英寸电脑，内部有插袋', ['尼龙斜挎', '电脑插袋']), '尼龙斜挎，电脑插袋')

    def test_shared_point_is_said_once(self):
        page = cards.render_widget(bags(), {}, 'auto', images=False)
        self.assertEqual(page.count('14英寸电脑'), 1)
        self.assertIn('3 款均符合', page)
        self.assertNotIn('<b>1</b>', cards.render_widget(bags()[:1], {}, 'auto', images=False))


if __name__ == '__main__':
    unittest.main()
