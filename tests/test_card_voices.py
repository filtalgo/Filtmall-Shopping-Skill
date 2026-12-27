import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_voices  # noqa: E402
import cards  # noqa: E402
import link_response  # noqa: E402

URL = 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=111111&skuId=222222'
MASK = {'title': '科薇嫚安肌舒润精华面膜 一盒装', 'spec': '一盒装', 'dimensions': ['规格 28ml×5片'], 'url': URL, 'price': '99', 'rank': 1}


def tried(words, name='科薇嫚安肌舒润精华面膜', spec='28ml×5片', **more):
    return {'goodsName': name, 'skuSpec': spec, 'content': words, 'sourceType': 'TESTER_FEEDBACK', 'publishedAt': '2026-08-06', 'organizer': '某公司', 'benefitDisclosure': '无现金报酬', **more}


class VoicesTests(unittest.TestCase):
    def test_only_this_product(self):
        self.assertTrue(card_voices.same_goods('科薇嫚安肌舒润精华面膜', MASK))
        self.assertTrue(card_voices.same_goods('理皙焕亮紧塑弹润面膜', {'title': '理皙焕亮紧塑弹润面膜 50g/盒'}))
        for name, title in (('阿恋 手撕奶芙', '阿恋 手撕奶芙260g盒装 奥利奥味'), ('阿恋 特干牛肉干', '阿恋 黄柿子牛肉干'), ('', '甲')):
            self.assertFalse(card_voices.same_goods(name, {'title': title}))
        self.assertIsNone(card_voices.choose([tried('很滋润', spec='颐花品 焕颜面霜 50g/瓶'), tried('很滋润', name='别的面膜')], MASK))
        self.assertEqual(len(card_voices.choose([tried('很香', name='甲', spec='100g 每罐')], {'title': '甲', 'dimensions': ['净含量 100g罐装']})['rows']), 1)

    def test_other_size_says_so(self):
        cream = {'title': '理皙焕亮紧塑弹润面膜 50g/盒', 'spec': '50g/盒'}
        big = tried('敷着凉凉的，洗完也不拔干，很舒服', name='理皙焕亮紧塑弹润面膜', spec='110g/瓶')
        self.assertIn('体验的是另一规格 110g/瓶', card_voices.html(card_voices.choose([big], cream)))
        got = card_voices.choose([big, tried('挺滋润的', name='理皙焕亮紧塑弹润面膜', spec='50g/盒')], cream)
        self.assertEqual(got['rows'][0]['words'], '挺滋润的')
        self.assertNotIn('另一规格', card_voices.html(got))

    def test_default_praise_is_not_a_review(self):
        self.assertIsNone(card_voices.choose([{**tried('系统默认好评'), 'sourceType': 'PLATFORM_BUYER_REVIEW', 'skuSpec': ''}], MASK))

    def test_bad_experience_is_not_left_out(self):
        got = card_voices.choose([tried('精华很多，敷完脸部明显水润，不会脱皮了'), tried('敷了一次有点泛红，第二次敷完还爆痘，后来就没再用了'), tried('不错')], MASK)
        self.assertEqual([row['words'][:4] for row in got['rows']], ['精华很多', '敷了一次'])
        page = card_voices.html(got)
        for word in ('也有人不适应：', '共 3 条', '受邀体验', '由某公司组织', '无现金报酬'):
            self.assertIn(word, page)
        self.assertEqual(len(card_voices.choose([tried('没有刺激感，很水润'), tried('不错')], MASK)['rows']), 1)

    def test_bought_goes_first(self):
        got = card_voices.choose([tried('精华很多，敷完脸部明显水润，不会脱皮了'), {**tried('自己买的，用了一个月还不错'), 'sourceType': 'PLATFORM_BUYER_REVIEW'}], MASK)
        self.assertEqual(got['rows'][0]['kind'], '已购评价')
        self.assertNotIn('组织', card_voices.html({'rows': got['rows'][:1], 'total': 1}))

    def test_card_shows_it_or_nothing(self):
        item = dict(MASK)
        self.assertNotIn('<dt>评价</dt>', cards.render_widget([item], {}, 'auto', images=False))
        card_voices.attach([item], ask=lambda title: [tried('精华很多<b>')])
        page = cards.render_widget([item], {}, 'auto', images=False)
        self.assertIn('<dt>评价</dt>', page)
        self.assertIn('精华很多&lt;b&gt;', page)

    def test_slow_or_broken_lookup_never_blocks(self):
        def ask(title):
            if title == '坏的':
                raise OSError
            time.sleep(1)
        rows, begin = [{**MASK}, {**MASK, 'title': '坏的'}], time.monotonic()
        card_voices.attach(rows, ask=ask, limit=.2)
        self.assertLess(time.monotonic() - begin, .8)
        self.assertFalse(any(row.get('voices') for row in rows))
        card_voices.attach([{**MASK, 'url': 'https://pre-m.filtalgo.com/x'}], ask=lambda title: self.fail('预发商品不查'))

    def test_real_answers_look_it_up_and_fakes_do_not(self):
        """出卡时真的会去查；之前查的那句放错了函数，一直没跑。"""
        import tempfile
        from unittest.mock import patch
        import service
        from test_live import Fake
        rows = [{'title': '科薇嫚安肌舒润精华面膜', 'price': '99', 'url': URL, 'rank': 1, 'reason': '补水'}]
        for environment, times in ((None, 0), ('pre', 1), ('prod', 1)):
            with self.subTest(environment=environment), tempfile.TemporaryDirectory() as folder, patch.object(card_voices, 'attach') as attach, \
                    patch.object(cards, 'collect', return_value=[dict(rows[0])]), patch.object(cards, 'inline_images'), patch.object(service.link_response, 'finalize_payload'):
                fake = Fake(Path(folder), sends=[{'ok': True, 'status': 'completed', 'answer': {'markdown': '第 1 款补水。'}}])
                if environment:
                    fake.environment = environment
                service.handle(fake, {'op': 'send', 'conversation': 'talk', 'text': '面膜', 'host': 'qoder'}, 'html', Path(folder))
                self.assertEqual(attach.call_count, times)

    def test_only_the_name_is_sent(self):
        sent = []
        real, link_response.call = link_response.call, lambda *args: sent.append(args) or {'result': {'records': []}}
        try:
            card_voices.attach([dict(MASK)])
        finally:
            link_response.call = real
        self.assertEqual(
            sent[0][1],
            {'goodsName': '科薇嫚安肌舒润精华面膜', 'type': 'tester_review', 'pageNumber': 1, 'pageSize': 20},
        )


if __name__ == '__main__':
    unittest.main()
