"""比价按采价日期、买前提醒、首次引导。对应用例 TC102-03、TC102-04、TC71-01。"""
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_alerts
import card_kit
import cards
import chat_brief
import p3_cards
import service

TODAY = datetime.now(card_kit.BEIJING)


def ago(days):
    return (TODAY - timedelta(days=days)).strftime('%Y-%m-%d')


def quote(days=10, **more):
    return {'platform_name': '京东', 'comparison_price': '100', 'same_spec': True, 'saving_amount': '99', 'saving_rate': '99',
            'compared_at': ago(days) if days is not None else None, **more}


def card(samples=(), price='70', advantage=None, dimensions=(), caveat='', tags=(), trust=None):
    payload = {'price_samples': list(samples), 'price_advantage': advantage, 'dimensions': list(dimensions), 'caveat': caveat, 'hit_tags': list(tags), 'trust': trust, 'recommendation_reason': '独立小包装，方便分着吃'}
    return cards.pick({}, payload, {'title': '牛肉干', 'price_amount': price, 'goods_id': '1', 'sku_id': '2'}, 'v2', 1)


def face(one):
    """推荐卡：没点开时看到的，和点开后多出来的。"""
    page = cards.render_widget([one, card()], {}, 'auto', images=False)
    page = page[page.index('<ul class="trio"'):]
    first = page[:page.index('</div></li>')]
    front, deep = first.split('<div class="deep">')
    return re.sub('<br>', '\n', front), deep


def detail(**more):
    return p3_cards.render_detail({'title': '牛肉干', 'price': '70', **more}, 'html', {'cards': 'required', 'images': 'none'})


class PriceDateTests(unittest.TestCase):
    def test_within_ninety_days_saves_and_never_shows_a_date(self):
        for days in (0, 10, 31, 90):
            one = card([quote(days)])
            front, deep = face(one)
            page = re.sub('<style.*?</style>', '', detail(price_samples=[quote(days)])[3], flags=re.S)
            self.assertNotIn('京东', deep)  # 上面写过了，点开后不再写一遍
            for text in (front, page, cards.render_markdown_p3([one]), detail(price_samples=[quote(days)])[2]):
                self.assertIn('省 ¥30', re.sub('<[^>]+>', '', text))
                self.assertNotRegex(text + deep, r'\d月\d|采集|历史参考|%s' % ago(days)[5:])

    def test_older_or_undated_is_history_only(self):
        for days in (91, 120, None):
            one = card([quote(days)])
            front, deep = face(one)
            self.assertNotRegex(front, '省|京东')
            self.assertIn('京东同款同规格 ¥100', deep)
            self.assertIn('历史参考', deep)
            self.assertNotRegex(deep, '省|采集')
            _, _, words, page = detail(price_samples=[quote(days)])
            for text in (words, page.split('</style>')[-1]):
                self.assertIn('历史参考', text)
                self.assertNotRegex(text, '省 ')
            self.assertNotRegex(cards.render_markdown_p3([one]), '省 |京东')

    def test_backend_expiry_does_not_decide(self):
        gone = {'valid_until': ago(3), 'expired': True, 'status': 'expired'}
        self.assertIn('省 ¥30', face(card([quote(10, **gone)]))[0])
        self.assertNotIn('省', face(card([quote(120, valid_until=ago(-30))]))[0])
        self.assertEqual(cards._normalize_price_samples([quote(10, status='disabled')]), [])

    def test_other_spec_or_unchecked_never_claims_a_saving(self):
        for more in ({'same_spec': False, 'ext_spec_text': '500g/袋'}, {'same_spec': None}):
            one = card([quote(10, **more)])
            front, deep = face(one)
            self.assertNotIn('省', front + deep)
            self.assertNotIn('**省', cards.render_markdown_p3([one]))

    def test_unchecked_stays_unchecked_when_reused(self):
        once = cards._normalize_price_samples([quote(10, same_spec=None)])
        self.assertFalse(cards._normalize_price_samples(once)[0]['spec_checked'])

    def test_saving_is_other_price_minus_ours(self):
        self.assertEqual(cards._normalize_price_samples([quote()], '59.9')[0]['saving_amount'], '40.1')
        for ours in ('100', '120'):
            self.assertNotIn('省', face(card([quote()], price=ours))[0])
        self.assertEqual(cards._normalize_price_samples([quote()])[0]['saving_amount'], '99')  # 不知道现价时用资料里的

    def test_single_quote_field_follows_the_same_rule(self):
        old = {'platform_name': '京东', 'comparison_price': '100', 'current_price': '70', 'saving_rate': '30', 'compared_at': ago(120)}
        front, deep = face(card(advantage=old))
        self.assertNotIn('京东', front)
        self.assertIn('历史参考', deep)
        self.assertNotIn('京东', cards.render_markdown([card(advantage=old)], {}))
        self.assertIn('省 ¥30', face(card(advantage={**old, 'compared_at': ago(5)}))[0])

    def test_beijing_day_and_bad_dates(self):
        self.assertEqual(card_kit.age(TODAY.isoformat()), 0)
        self.assertEqual(card_kit.age(ago(40) + 'T01:00:00.123Z'), 40)
        for bad in (None, '', '上周', '2026-13-40', ago(-5)):
            self.assertIsNone(card_kit.age(bad), bad)


class AlertTests(unittest.TestCase):
    def test_shown_without_opening(self):
        rows = (({'trust': {'service_guarantees': {'return_status': 'NOT_APPLICABLE'}}}, '不支持七天无理由退货'),
                ({'dimensions': [{'name': '过敏原信息', 'value': '含有大豆'}]}, '含过敏原：大豆'),
                ({'caveat': '孕妇慎用；盒装要分次吃'}, '孕妇慎用'),
                ({'tags': ['临期特价']}, '临期商品'))
        for more, told in rows:
            front, _ = face(card(**more))
            self.assertIn('<p class="must"', front)
            self.assertIn(told, front)
            self.assertEqual(front.count(told), 1)
            self.assertIn(told, cards.render_markdown_p3([card(**more)]))
        plain, _ = face(card(dimensions=['净含量 200g']))
        self.assertNotIn('class="must"', plain)
        self.assertNotRegex(plain, '过敏|不含|慎用|临期')

    def test_all_at_once_one_per_line(self):
        front, _ = face(card(trust={'service_guarantees': {'return_status': 'NOT_APPLICABLE'}}, dimensions=['致敏物质：小麦、大豆'], caveat='孕妇慎用', tags=['临期']))
        self.assertIn('不支持七天无理由退货\n含过敏原：小麦、大豆\n孕妇慎用\n临期商品</p>', front)

    def test_allergen_wording(self):
        for text, told in (('致敏原含麸质谷物及大豆制品', '麸质谷物、大豆制品'), ('致敏提示含大豆及其制品', '大豆制品'), ('致敏物质为含大豆及其制品', '大豆制品'), ('本品含大豆及其制品致敏提示', '大豆制品'), ('本品含有牛奶、花生', '牛奶、花生'), ('过敏原 大豆、小麦', '大豆、小麦'),
                           ('过敏原：含大豆，不含花生', '大豆'),
                           ('过敏原：羽扇豆、大豆', '羽扇豆、大豆'), ('过敏原：大豆及其制品', '大豆制品')):
            self.assertEqual(card_alerts.of({'dimensions': [text]}), ['含过敏原：' + told], text)

    def test_may_contain_stays_may_contain(self):
        for text, told in (('致敏物质提示：可能含有坚果', ['可能含过敏原：坚果']), ('可能含有微量花生', []), ('本品可能含有花生', ['可能含过敏原：花生']),
                           ('过敏原：小麦，此生产线也加工含有花生的产品', ['含过敏原：小麦', '可能含过敏原：花生'])):
            self.assertEqual(card_alerts.of({'dimensions': [text]}), told, text)

    def test_never_turns_a_no_into_a_yes(self):
        for text, told in (('过敏信息：含乳及乳制品（乳粉、酪蛋白酸钠），未见坚果、花生类配料', ['含过敏原：乳制品']), ('过敏原：未见坚果、花生', []), ('过敏原 不含坚果、花生、大豆', []),
                           ('过敏原：含牛奶，不含坚果、花生', ['含过敏原：牛奶']), ('不含坚果、花生，含牛奶', ['含过敏原：牛奶']), ('过敏原：无坚果、花生', [])):
            self.assertEqual(card_alerts.of({'dimensions': [text]}), told, text)
        self.assertEqual(card_alerts.of({'caveat': '奥利奥碎为糕点类配料，可能含小麦、大豆，页面未逐项标注过敏原'}), [])

    def test_who_should_be_careful(self):
        for text in ('孕妇及哺乳期妇女，请先咨询医生', '不建议孕妇食用', '儿童需在成人指导下食用', '敏感肌慎用'):
            self.assertEqual(card_alerts.of({'dimensions': [text]}), [text])
        for text, told in (('高血压、需低盐饮食人群及儿童青少年慎食', None), ('包装提示儿童需在成人指导下食用', '儿童需在成人指导下食用')):
            self.assertEqual(card_alerts.of({'caveat': text}), [told or text])

    def test_what_the_backend_writes_for_this_question_is_not_product_data(self):
        for text in ('商品页未标注「孕妇专用」，仅按成分表核对判断，孕期使用前建议先咨询医生并做耳后局部试用', '页面未见致敏原提示，介意交叉污染需向商家确认',
                     '页面未标注生产线致敏原提示，严重过敏者建议下单前向商家确认', '标签提示儿童青少年应避免过量摄入盐油糖', '过敏提示：敏感肌请先试用'):
            self.assertEqual(card_alerts.of({'caveat': text}), [], text)

    def test_not_written_is_not_mentioned(self):
        for text in ('过敏原：无', '过敏原：未标注', '不含大豆', '无过敏原', '未注明过敏原', '过敏原见包装', '含大豆提取物', '含乳酸菌', '豆香味', '不含孕妇禁用成分', '未说明孕妇是否适合',
                     '老人孩子都不能错过', '避免孩子挑食', '孕妇可用', '适合敏感肌，不建议天天敷', '非临期', '不发临期', '拒绝临期，日期新鲜', '保质期 10 个月', '2026-11 生产'):
            self.assertEqual(card_alerts.of({'dimensions': [text], 'caveat': text}), [], text)

    def test_all_parameters_are_read_and_reason_is_not(self):
        rows = [{'name': '参数%d' % at, 'value': '1'} for at in range(9)] + [{'name': '过敏原', 'value': '芝麻'}]
        self.assertEqual(card(dimensions=rows)['alerts'], ['含过敏原：芝麻'])
        self.assertEqual(card_alerts.of({'reason': '孕妇慎用'}), [])

    def test_said_once(self):
        front, deep = face(card(caveat='孕妇慎用；盒装要分次吃'))
        self.assertIn('盒装要分次吃', front)
        self.assertNotIn('孕妇慎用', deep)
        mixed = '脂肪不低，孕妇慎用'
        self.assertEqual(card_alerts.left(mixed), mixed)  # 同一句里还有别的事，原话留着

    def test_a_warning_is_never_ticked(self):
        front, _ = face(card(dimensions=['净含量 200g', '过敏原：大豆', '注意事项：孕妇慎用'], tags=['临期特价']))
        self.assertIn('净含量 200g', front)
        for good in re.findall('<li class="yes.*?</li>', front):
            self.assertNotRegex(good, '过敏|慎用|临期')

    def test_no_return_said_once(self):
        trust = {'return_status': 'NOT_APPLICABLE'}
        page = detail(trust={'service_guarantees': trust}, caveat='钠偏高；这款不支持七天无理由退货，平台暂不提供运费险，个人原因退货运费由买家承担')[3]
        page = re.sub('<style.*?</style>', '', page, flags=re.S)
        first = page[:page.index('class="tabs"')]
        self.assertEqual(first.count('七天无理由'), 1)
        self.assertIn('钠偏高', first)
        front, _ = face(card(trust={'service_guarantees': trust}, caveat='不支持七天无理由退货，拆封前先看清'))
        self.assertIn('拆封前先看清', front)  # 还说了别的，原话留着

    def test_detail_card(self):
        _, _, words, page = detail(full_params=[{'label': '过敏原', 'value': '大豆'}], caveat='儿童慎食')
        for text in (words, page):
            self.assertIn('含过敏原：大豆', text)
            self.assertIn('儿童慎食', text)
        self.assertNotIn('先看清', detail()[2])


class WelcomeTests(unittest.TestCase):
    def test_chat_is_short_when_the_card_is_open(self):
        with tempfile.TemporaryDirectory() as directory:
            out = service.handle(None, {'op': 'welcome', 'conversation': 'c', 'host': 'workbuddy'}, 'md', directory)
            brief = Path(out['brief_file']).read_text(encoding='utf8')
            full = Path(out['display_file']).read_text(encoding='utf8')
            page = Path(out['welcome_file']).read_text(encoding='utf8')
        self.assertIn('挑商品、比价', brief)  # 用户问的就是能做什么、有哪些品类，要直接答
        self.assertIn('食品', brief)
        self.assertLess(len(brief), 120)
        for text in (brief, full, page):
            self.assertNotRegex(text, '竞价|抽成|广告|货比三家')
        self.assertEqual(full.count('\n- '), 4)
        self.assertNotIn('食品', page)  # 品类只在聊天里说一次
        self.assertEqual(full.count('箱包'), 1)

    def test_other_hosts_get_the_full_text(self):
        with tempfile.TemporaryDirectory() as directory:
            out = service.handle(None, {'op': 'welcome', 'conversation': 'c', 'host': 'lingguang'}, 'md', directory)
        self.assertNotIn('brief_file', out)

    def test_kinds_are_told_once_when_asked(self):
        answer = '**我能帮你做什么**\n- **查找商品**：按预算、品牌推荐\n- **事务办理**：购物车、订单\n- **核验商品**：价格、规格\n\n**已覆盖的品类**\n- 食品：糖果、米线\n- **箱包**：双肩包、腰包\n- 美妆工具：化妆刷\n\n上面是可筛选的类目。\n'
        self.assertIn('现在有食品、箱包、美妆工具等。', chat_brief.hello(answer, '有哪些品类'))
        self.assertEqual(chat_brief.hello(answer, '怎么用').count('箱包'), 1)

    def test_an_answer_is_kept(self):
        self.assertIn('暂时没有卖奶粉', chat_brief.hello('筛电暂时没有卖奶粉。\n\n- 零食\n- 面膜'))


if __name__ == '__main__':
    unittest.main()
