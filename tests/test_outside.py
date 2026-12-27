"""站外候选：先列出来，用户认准了才分析；要求逐条对；没有可比的价格不评价贵贱。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import card_asks  # noqa: E402
import card_facts  # noqa: E402
import card_study  # noqa: E402
import outside  # noqa: E402
import service  # noqa: E402

REAL = json.loads((ROOT / 'tests/fixtures/outside-candidates.json').read_text(encoding='utf8'))
AWAY = {'title': '海蓝之谜 修护精萃水 150ml', 'mode': 'external', 'summary': '保湿型精华水', 'pros': ['吸收快'], 'cons': ['气味偏重'],
        'price_summary': '站外同款 150ml 参考价约 628 元', 'citations': [{'index': 1, 'title': '商品页', 'url': 'https://item.taobao.com/item.htm?id=1100446592494'}]}
LISTED = '筛电没有这款的同款，站外候选：\n1. LAMER精粹水150ml（淘宝，¥628）https://item.taobao.com/item.htm?id=1100446592494\n2. 新版 LA MER 精萃水 150ml（京东，799元）\n3. 没写平台的一行'


def reply(model=None, answer='很长的分析', documents=()):
    block = [{'kind': 'x', 'revision': 9, 'value': {'block': {'schema': 'filtmall.product-analysis/v1', 'payload': model}}}] if model else []
    return {'ok': True, 'status': 'completed', 'answer': {'value': {'content': answer}}, 'context_documents': [*documents, *block]}


class Shop:
    """记下交给后台的话，按顺序给回应。"""
    def __init__(self, folder, *replies):
        self.store = mock.Mock(directory=folder)
        self.replies, self.asked = list(replies), []

    def send(self, key, text, *rest):
        self.asked.append(text)
        return self.replies.pop(0)

    def conversation(self, key):
        return {}


class OutsideTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patch = mock.patch.object(outside, '_fetch', return_value='')
        patch.start(); self.addCleanup(patch.stop)

    def say(self, shop, text, host='workbuddy'):
        out = service.handle(shop, {'op': 'send', 'conversation': 'c', 'text': text, 'host': host}, 'md', self.folder.name + '/out')
        return out, {key: Path(value).read_text(encoding='utf8') for key, value in out.items() if key.endswith('_file')}

    def test_real_candidates_have_price_and_link(self):
        rows = outside.from_documents({'context_documents': [REAL]})
        self.assertEqual(len(rows), 4)
        self.assertEqual([row['price'] for row in rows], ['11.84', '39', '28.12', '17.9'])
        self.assertTrue(all(row['url'].startswith('https://item.taobao.com/') and row['image'] for row in rows))

    def test_listed_in_words(self):
        rows = outside.from_answer(LISTED)
        self.assertEqual([(row['shop'], row['price'], row['open']) for row in rows], [('淘宝', '628', '打开商品页'), ('京东', '799', '去京东搜')])

    def _state_of(self, html_text):
        import re
        match = re.search(r'<script id="sd-initial-state" type="application/json">(.*?)</script>', html_text, re.S)
        self.assertIsNotNone(match, 'expected single-card initial state script')
        return json.loads(match.group(1))

    def test_choose_first_then_study(self):
        shop = Shop(self.folder.name, reply(documents=[REAL], answer='站外候选'), reply(AWAY | {'title': '珀莱雅红宝石面霜3.0 50g'}))
        first, text = self.say(shop, '珀莱雅红宝石面霜3.0怎么样')
        self.assertIn('先不分析', shop.asked[0])
        self.assertIn('candidates_file', first); self.assertNotIn('analysis_file', first)
        first_state = self._state_of(text['candidates_file'])
        self.assertEqual(first_state['view'], 'candidates')
        self.assertEqual(len(first_state['payload']['items']), 4)
        second, text = self.say(shop, '第 2 个')
        self.assertIn('992654392191', shop.asked[1]); self.assertIn('认准', shop.asked[1]); self.assertIn('珀莱雅红宝石面霜3.0怎么样', shop.asked[1])
        self.assertIn('analysis_file', second)
        second_state = self._state_of(text['analysis_file'])
        self.assertEqual(second_state['view'], 'analysis')
        self.assertEqual(second_state['payload']['price'], '39')
        self.assertIn('992654392191', second_state['payload']['url'])

    def test_chosen_offer_is_kept_when_the_study_has_a_number(self):
        shop = Shop(self.folder.name, reply(documents=[REAL], answer='站外候选'), reply(AWAY | {'title': '珀莱雅红宝石面霜3.0 50g', 'goods_id': '992654392191', 'price_summary': '页面参考价约 709 元'}), reply(AWAY | {'goods_id': '1'}))
        self.say(shop, '珀莱雅红宝石面霜3.0怎么样')
        _, text = self.say(shop, '第 2 个')
        state = self._state_of(text['analysis_file'])
        self.assertEqual(state['view'], 'analysis')
        self.assertEqual(state['payload']['price'], '39')
        self.assertIn('992654392191', state['payload']['url'])
        out, _ = self.say(shop, '那海蓝之谜修护精萃水呢，值得买吗')
        self.assertNotIn('analysis_file', out)

    def test_study_without_asking_is_held_back(self):
        shop = Shop(self.folder.name, reply(AWAY), reply(AWAY), reply(AWAY))
        out, text = self.say(shop, '海蓝之谜修护精萃水 150ml 值得买吗')
        self.assertNotIn('analysis_file', out)
        state = self._state_of(text['candidates_file'])
        self.assertEqual(state['view'], 'candidates')
        self.assertEqual(len(state['payload']['items']), 1)
        self.assertNotIn('很长的分析', text['display_file'])
        self.assertIn('analysis_file', self.say(shop, '就是这个')[0])
        self.assertIn('analysis_file', self.say(shop, '这款敏感肌能用吗')[0])  # 接着问同一款，不用再认

    def test_sold_here_is_not_held_back(self):
        shop = Shop(self.folder.name, reply(AWAY | {'mode': 'in_stock', 'goods_id': '123456789'}))
        self.assertIn('analysis_file', self.say(shop, '海蓝之谜修护精萃水值得买吗')[0])

    def test_search_that_broke_is_not_called_missing(self):
        shop = Shop(self.folder.name, reply(answer='站内没有同款在售。按你的要求这一轮先不分析，不过站外检索超时，没能返回候选列表。'))
        out, text = self.say(shop, '海蓝之谜修护精萃水 150ml 值得买吗')
        self.assertNotIn('candidates_file', out)
        self.assertIn('不代表没有这款', text['display_file']); self.assertNotIn('按你的要求', text['display_file'])

    def test_picks(self):
        rows = outside.from_documents({'context_documents': [REAL]})
        self.assertIs(outside.picked(rows, '就看第 1 个：' + rows[2]['title']), rows[2])
        self.assertIsNone(outside.picked(rows, '就看第 1 个：早就换掉的另一款商品名称'  + '很长' * 5))
        self.assertIsNone(outside.picked(rows, '都不是')); self.assertIsNone(outside.picked(rows, '第 6 个'))
        self.assertIs(outside.picked(rows, '选2'), rows[1])

    def test_other_requests_go_out_unchanged(self):
        for text in ('推荐三款值得买的面膜', '我的订单怎么样了', '这款怎么样', '想买个包'):
            self.assertEqual(outside.outgoing({}, text), (text, None, False))

    def test_only_shop_pages_and_pictures(self):
        self.assertEqual(outside.page_of('https://item.taobao.com.evil.cn/item.htm?id=1'), '')
        self.assertEqual(outside._picture('https://evil.cn/bao/a.jpg'), '')
        self.assertEqual(outside._picture('http://img.alicdn.com/bao/a.jpg'), '')
        self.assertEqual(outside._picture('https://img.alicdn.com/bao/../secret.jpg'), '')
        self.assertEqual(outside._picture('https://img.alicdn.com/i1/%2e%2e/secret.jpg'), '')
        self.assertEqual(outside._picture('https://img.alicdn.com/i1/%2e%2e%5csecret.jpg'), '')
        self.assertEqual(outside._picture('https://img.alicdn.com:8443/i1/a.jpg'), '')
        self.assertEqual(outside._picture('https://img14.360buyimg.com.evil.cn/n1/a.jpg'), '')
        self.assertTrue(outside._picture('https://g.search2.alicdn.com/img/bao/uploaded/i4/i3/1/a.jpg').startswith('https://img.alicdn.com/bao/uploaded/i3/1/a.jpg'))
        self.assertEqual(
            outside._picture('https://img.alicdn.com/i2/12345/TB2abc.jpg'),
            'https://img.alicdn.com/i2/12345/TB2abc.jpg_300x300.jpg',
        )
        self.assertEqual(
            outside._picture('https://gw.alicdn.com/img/uploaded/i1/999/pic.jpg'),
            'https://gw.alicdn.com/img/uploaded/i1/999/pic.jpg_300x300.jpg',
        )
        self.assertEqual(
            outside._picture('https://img14.360buyimg.com/n1/jfs/t1/123/abc.jpg'),
            'https://img14.360buyimg.com/n1/jfs/t1/123/abc.jpg',
        )
        self.assertEqual(
            outside._picture('https://m.360buyimg.com/mobilecms/s750x750_jfs/t1/a.jpg'),
            'https://m.360buyimg.com/mobilecms/s750x750_jfs/t1/a.jpg',
        )

    def test_tidy_image_fallbacks_and_outside_analysis_keeps_image(self):
        jd_offer = outside._tidy({
            'title': '耐克飞马41 跑鞋',
            'platform': '京东',
            'price': '599',
            'detail_url': 'https://item.jd.com/100012345.html',
            'image_url': 'https://img14.360buyimg.com/n1/jfs/t1/pegasus41.jpg',
        })
        self.assertEqual(jd_offer['image'], 'https://img14.360buyimg.com/n1/jfs/t1/pegasus41.jpg')
        pictured = outside.with_pictures([jd_offer])
        # Even when _fetch fails (mocked to ''), validated HTTPS image URL is preserved
        self.assertEqual(pictured[0]['image'], 'https://img14.360buyimg.com/n1/jfs/t1/pegasus41.jpg')

        # Chosen offer image flows into outside analysis state
        shop = Shop(
            self.folder.name,
            reply(documents=[REAL], answer='站外候选'),
            reply(AWAY | {'title': '珀莱雅红宝石面霜3.0 50g'}),
        )
        self.say(shop, '珀莱雅红宝石面霜3.0怎么样')
        _out2, files2 = self.say(shop, '第 2 个')
        st2 = self._state_of(files2['analysis_file'])
        self.assertEqual(st2['view'], 'analysis')
        self.assertTrue(st2['payload']['image'].startswith('https://img.alicdn.com/'))
        self.assertTrue(st2['historyTitle'].startswith('分析 · '))


class WordingTests(unittest.TestCase):
    def test_asks_are_checked_one_by_one(self):
        ask = '低糖小包装的牛肉干'
        self.assertEqual(card_asks.check(ask, ['糖 0.6g/100g、碳水0.7g/100g', '净含量 200g/盒（独立小包装）']), (['糖 0.6g/100g', '独立小包装'], []))
        self.assertEqual(card_asks.check(ask, ['碳水 6.0g/100g', '10g×25独立袋']), (['独立小包装，10g×25袋'], ['未注明糖含量']))
        self.assertEqual(card_asks.check(ask, ['页面标注为250g袋装，未注明独立小包装，需自行分装']), ([], ['未注明糖含量', '未注明独立小包装']))
        self.assertEqual(card_asks.check('小包装', ['10g×25独立装'])[0], ['独立小包装，10g×25'])
        self.assertEqual(card_asks.check('小包装', ['100g罐装'], ['比第1款的独立小包装便宜']), ([], ['未注明独立小包装']))
        self.assertEqual(card_asks.check('小包装', ['100g/罐'], ['且是100g整罐装而非独立小包']), ([], ['不是独立小包装']))
        self.assertEqual(card_asks.check('小包装', ['250g'], ['内部是独立小包装']), ([], []))
        self.assertEqual(card_asks.check('小包装', ['非独立小包装', '净含量 200g*2'])[0], [])
        self.assertEqual(card_asks.check('低钠的', ['钠1150mg/100g']), ([], ['钠 1150mg/100g，不算低钠']))
        self.assertEqual(card_asks.check('通勤包', ['钠1150mg']), ([], []))

    def test_no_price_verdict_without_comparison(self):
        self.assertEqual(card_facts.unpriced('100g整罐不到60元，每克蛋白约0.85元，性价比突出'), '100g整罐不到60元')
        self.assertEqual(card_facts.unpriced('单价高，同价位可选的较多'), '')
        self.assertEqual(card_facts.unpriced('保湿不错，但单价高、气味个体差异明显'), '保湿不错，但气味个体差异明显')
        self.assertEqual(card_facts.unpriced('想保湿的值得考虑；如果预算敏感，它并不划算。'), '想保湿的值得考虑。')
        self.assertEqual(card_facts.unpriced('68元，性价比高', '京东同款同规格 108 元'), '68元，性价比高')

    def test_price_written_either_way(self):
        view = {'in_stock': True, 'price': '', 'answer': ''}
        for text, price in (('筛电在卖，¥59.9 / 100g 罐装', '59.9'), ('在售 59.9 元', '59.9'), ('¥59.9 / 100g', '59.9'), ('库存 20 件', '')):
            self.assertEqual(card_study.cost_of({**view, 'price_summary': text}), price, text)

    def test_answer_decides_the_headline(self):
        told = '结论：精萃水 150ml 是一款精华水，**口碑不错，但“值不值”主要看肤质和预算**；预算充足、肤质偏干的人值得买；如果想淡化细纹，先降低预期。'
        self.assertEqual(card_study.verdict('以海藻为核心的精华水', told)[0], '预算充足、肤质偏干的人值得买')

    def test_verdict_that_depends_on_the_person(self):
        told = '**结论：如果你是干皮、混干皮或屏障不稳，150ml 以 ¥628 入手是合理选择；油皮、混油皮，或指望它美白、祛痘、缩毛孔，不建议买。**'
        self.assertEqual(card_study.verdict('保湿舒缓的精华水', told), ('适合干皮、混干皮或屏障不稳', '油皮、混油皮，或指望它美白、祛痘、缩毛孔，不建议买'))
        lead, rest = card_study.verdict('纯牛肉干', '钠含量偏高。想补蛋白、爱吃干香嚼劲的可以考虑；需要控盐、牙口不好的人建议谨慎。')
        self.assertIn('可以考虑', lead); self.assertIn('控盐', rest)
        self.assertNotEqual(card_study.verdict('保湿舒缓的精华水', '干皮用着合理，油皮，不建议买')[0], '不建议买')
        self.assertEqual(card_study.verdict('保湿舒缓的精华水', '不建议买，成分和宣传对不上')[0][:4], '不建议买')

    def test_half_a_sentence_about_our_search(self):
        import chat_brief
        self.assertEqual(chat_brief.lead('本次检索覆盖的是部分候选（快照未穷尽全商城），按低糖排序：独立小包装选第 1 款，低钠选第 3 款。'), '按低糖排序：独立小包装选第 1 款，低钠选第 3 款。')

    def test_condition_in_the_middle_of_the_conclusion(self):
        told = '值得买，但要看你想要什么：如果你要的是保湿修护，不是淡纹抗老，那这款值得买；另外，先核实购买渠道。'
        self.assertEqual(card_study.verdict('精华水', told), ('要的是保湿修护，不是淡纹抗老，那这款值得买', '另外，先核实购买渠道'))
        self.assertTrue(card_study.verdict('牛肉干', '筛电有这款，都查到了，结论是：当解馋零食值得买，但天天吃要收敛。')[0].startswith('当解馋零食'))

    def test_conclusion_in_the_second_paragraph(self):
        import chat_brief
        told = '筛电有这款（100g 罐装），已按在售商品核验并发布分析卡。\n\n**结论：配料干净，但钠偏高，适合偶尔解馋，不适合当日常口粮。**\n\n- 事实'
        self.assertEqual(card_study.verdict('纯牛肉干', told)[0], '适合偶尔解馋')
        self.assertTrue(chat_brief.build(told, [], '').startswith('**结论：配料干净'))

    def test_line_under_the_verdict_is_one_sentence(self):
        told = '**结论：这款适合作为保湿的打底水，不算全能功效型选手。** 你是干皮、想要清爽肤感，¥628 的 150ml 属于可以接受的入手价。'
        self.assertEqual(card_study.verdict('精华水', told), ('这款适合作为保湿的打底水', '不算全能功效型选手'))

    def test_same_thing_is_said_once(self):
        self.assertEqual(card_asks.rest(['10g×25小包', '风干牛肉'], ['独立小包装，10g×25小包']), ['风干牛肉'])

    def test_wrong_tags_are_dropped(self):
        sheet = ['碳水 1.0g/100g', '钠 536mg/100g']
        self.assertEqual(card_asks.honest(['低糖1.0g', '低钠536mg', '配料简单'], sheet), ['配料简单'])
        self.assertEqual(card_asks.honest(['低糖0.6g'], ['糖 0.6g/100g']), ['低糖0.6g'])

    def test_our_own_process_is_not_told(self):
        import chat_brief
        self.assertEqual(chat_brief.lead('筛电有同款，已按在售商品做过核验分析（分析卡已出）。结论：**配料干净，但钠偏高。**'), '结论：**配料干净，但钠偏高。**')

    def test_headline_is_never_half_a_sentence(self):
        self.assertNotIn('效果看', card_study.verdict('胜肽路线温和的面霜，适合想抗初老又怕刺激的人', '值得买，但从成本与效果看，胜肽路线温和，肤感好')[0])
        self.assertEqual(card_facts.kit.everyday('确认所选 SKU 确为轻盈版'), '确认所选规格确为轻盈版')

    def test_no_stray_comma(self):
        self.assertEqual(card_facts.kit.everyday('默认规格（站内在售）'), '默认规格（筛电在卖）')


if __name__ == '__main__':
    unittest.main()
