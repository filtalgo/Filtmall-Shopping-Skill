"""短句不能把条件删掉，付款入口只在能付的时候出现，不同的两单不能合成一单。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_kit
import card_views
import cards
import commerce_render
import service


def checkout(cid, title, minor, mode, paid='unpaid'):
    amount = {'currency': 'CNY', 'minor_units': str(minor)}
    return {'value': {'status': 'current', 'mode': mode, 'checkout_id': cid, 'payment_status': paid, 'checkout_status': 'ready_for_payment',
                      'amounts': {'goods': amount, 'total': amount}, 'items': [{'title': title, 'quantity': 1, 'unit_price': amount}],
                      'links': [] if mode == 'preview' else [{'rel': 'payment', 'href': 'https://m.filtalgo.com/pages/mine/payment/payOrder?order_sn=O1'}]}}


class WordingTests(unittest.TestCase):
    def test_conditions_stay(self):
        for text in ('支持七天无理由退货（拆封后不支持）', '不建议购买，除非只打算偶尔用', '适合户外骑行，雨天不能用'):
            self.assertEqual(card_kit.short(text), text)
        self.assertEqual(card_views._cell('8GB+256GB'), '8GB+256GB')
        self.assertIn('量产版不能据此判断', card_views.verdict('检测只覆盖样品，' + '不详' * 40 + '，量产版不能据此判断。')[1])
        self.assertEqual(len(card_views.figures([('', [('长', '20cm'), ('宽', '20cm')])])), 2)

    def test_no_claim_without_evidence(self):
        bare = cards._normalize_price_samples([{'platform_name': '甲', 'comparison_price': '100', 'saving_amount': '10'}])
        self.assertEqual(card_views.saving(bare), '')
        two = [{'platform_name': n, 'comparison_price': p, 'same_spec': True, 'saving_amount': s, 'compared_at': __import__('time').strftime('%Y-%m-%d')} for n, p, s in (('甲', '120', '30'), ('乙', '99', '9'))]
        self.assertIn('乙同款同规格 ¥99', card_views.saving(two)); self.assertNotIn('甲', card_views.saving(two))

    def test_only_payable_orders_show_cashier(self):
        for paid in ('paid', 'cancelled', 'refunded', 'unknown'):
            for fmt in ('html', 'md'):
                self.assertNotIn('payOrder', commerce_render.render([checkout('C1', '包', 18800, 'session', paid)], 'checkout', fmt, cards.ImageBudget())[0])
        self.assertIn('payOrder', commerce_render.render([checkout('C1', '包', 18800, 'session')], 'checkout', 'html', cards.ImageBudget())[0])

    def test_different_goods_never_share_a_cashier(self):
        merge = lambda *pair: service.merge_checkout_documents([(one, 'checkout') for one in pair])
        self.assertEqual(len(merge(checkout('A', '旧包', 18800, 'preview'), checkout('B', '新鞋', 18800, 'session'))), 2)
        same = merge(checkout('A', '旧包', 18800, 'preview'), checkout('A', '新鞋', 20800, 'session'))
        self.assertEqual(len(same), 1)
        shown, links = commerce_render.render([same[0][0]], 'checkout', 'html', cards.ImageBudget())
        self.assertIn('订单内容有变化', shown); self.assertIn('新鞋', shown); self.assertNotIn('旧包', shown); self.assertNotIn('payOrder', shown); self.assertEqual(links, [])


if __name__ == '__main__':
    unittest.main()
