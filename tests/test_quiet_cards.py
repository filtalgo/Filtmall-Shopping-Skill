"""卡片上不写用户不需要知道的话：按钮已经说清的、系统内部状态、免责套话。影响付多少钱、会不会买错的要留。"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import address_cards
import card_kit
import card_study
import card_views
import cards
import commerce_render
import customer_service_cards


def yuan(value):
    return {'currency': 'CNY', 'minor_units': str(value * 100)}


def order(**extra):
    return {'value': {'status': 'current', 'mode': 'preview', 'checkout_status': 'ready_for_payment', 'items': [{'title': '牛肉干', 'quantity': 2, 'unit_price': yuan(70)}],
                      'amounts': {'goods': yuan(140), 'shipping': yuan(0), 'total': yuan(140)}, **extra}}


def book(region, scene='checkout'):
    here = scene == 'checkout'
    return {'status': 'current', 'scene': scene, 'way': 'CART' if here else None, 'selection_status': 'known' if here else 'not_applicable', 'selected_address_id': '1' if here else None,
            'authorization_binding': 'ab' * 32, 'authorization_expires_at': int(time.time() * 1000) + 60000, 'page': {'number': 1, 'has_more': False},
            'items': [{'address_id': '1', 'recipient_name': '示例甲', 'mobile_display': '138****0001', 'region_path': region, 'detail': '示例路2号', 'is_default': True}]}


class Live(unittest.TestCase):
    def setUp(self):
        self.token = card_kit.LIVE.set({'token': 'x'})

    def tearDown(self):
        card_kit.LIVE.reset(self.token)

    def show(self, document):
        return commerce_render.render([document], 'checkout', 'widget', cards.ImageBudget())[0]

    def test_preview_has_no_status_talk(self):
        for extra in ({}, {'payment_status': 'unpaid'}, {'_ship_to': ('示例路 ** 号', '北京市 海淀区，示** 138****0001')}):  # 真后台预览时不带付款状态
            shown = self.show(order(**extra))
            for text in ('尚未提交', '结算确认预览', '收银台完成', '在对话中', '支付待核实', 'class="note"', 'class="hint"'):
                self.assertNotIn(text, shown)
            self.assertIn('确认订单', shown); self.assertIn('应付金额', shown)
            self.assertIn('提交订单' if '_ship_to' in extra else '选择收货地址', shown)

    def test_risks_still_told(self):
        self.assertIn('请勿重复付款', self.show(order(mode='session', payment_status='unknown')))
        for mode in ('preview', 'session'):
            self.assertIn('暂不要付款', self.show(order(mode=mode, payment_status='unpaid', _changed=True)))
        self.assertIn('暂未取得付款入口', self.show(order(mode='session', payment_status='unpaid')))

    def test_cart_login_and_address(self):
        cart = commerce_render.render_cart({'status': 'current', 'cart_url': 'https://m.filtalgo.com/pages/tabbar/cart', 'items': [{'sku_id': '1', 'title': '牛肉干', 'price': 70, 'quantity': 1, 'checked': True}]}, 'widget')[1]
        self.assertIn('预估，不含优惠和运费', cart); self.assertNotIn('在对话中', cart)
        login = card_views.login('https://m.filtalgo.com/a')
        self.assertIn('前往登录', login); self.assertNotIn('自动继续', login)
        self.assertNotIn('在对话中', address_cards.render([book('浙江省,杭州市,西湖区')], 'widget')[1])


class Still(unittest.TestCase):
    def test_only_way_forward_stays(self):
        self.assertIn('回复“提交订单”', commerce_render.render([order()], 'checkout', 'widget', cards.ImageBudget())[0])
        self.assertIn('回复“已登录”', card_views.login('https://m.filtalgo.com/a'))
        self.assertIn('在对话中说明', address_cards.render([book('浙江省,杭州市,西湖区')], 'widget')[1])
        self.assertNotIn('在对话中', address_cards.render([book('浙江省,杭州市,西湖区', 'address_book')], 'widget')[1])

    def test_region_reads_like_an_address(self):
        for raw, said in (('北京市,北京市,海淀区,学院路街道办事处', '北京市 海淀区 学院路街道办事处'), ('浙江省,杭州市,西湖区', '浙江省 杭州市 西湖区'), ('浙江省 杭州市', '浙江省 杭州市'), (',', ',')):
            self.assertEqual(address_cards.region(raw), said)
        data = book('北京市,北京市,海淀区')
        self.assertEqual(address_cards.chosen([data])[1], '北京市 海淀区，示** 138****0001')
        for fmt in ('md', 'html', 'widget'):
            self.assertIn('北京市 海淀区', address_cards.render([data], fmt)[1])
        self.assertEqual(data['items'][0]['region_path'], '北京市,北京市,海淀区')  # 原值不动

    def test_service_card_has_no_caption(self):
        from test_customer_service_outputs import fixture
        data = fixture()
        for fmt in ('md', 'widget'):
            status, _, shown = customer_service_cards.render([data], fmt)
            self.assertEqual(status, 'current'); self.assertIn('联系客服', shown); self.assertNotIn('可能需要登录', shown); self.assertNotIn('通过下方入口', shown)


if __name__ == '__main__':
    unittest.main()
