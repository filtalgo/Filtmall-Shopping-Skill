import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import service


def document(document_id, revision, display_order, value):
    return {
        'document_id': document_id,
        'revision': revision,
        'display_order': display_order,
        'value': value,
    }


def preview(checkout_id='checkout-1', revision=2, display_order=2, status='current',
            total_minor=7900, quantity=1):
    return document('preview-doc', revision, display_order, {
        'status': status,
        'mode': 'preview',
        'checkout_id': checkout_id,
        'items': [{'sku_id': 'sku-1', 'title': '测试商品', 'quantity': quantity}],
        'amounts': {
            'goods': {'currency': 'CNY', 'minor_units': total_minor},
            'discount': {'currency': 'CNY', 'minor_units': 0},
            'shipping': {'currency': 'CNY', 'minor_units': 0},
            'total': {'currency': 'CNY', 'minor_units': total_minor},
        },
        'links': [],
    })


def session(checkout_id='checkout-1', revision=1, display_order=1, status='current',
            checkout_status='ready_for_payment', total_minor=7900, quantity=1, links=None):
    if links is None:
        links = [{'rel': 'payment', 'href': 'https://example.com/pay'}]
    return document('session-doc', revision, display_order, {
        'status': status,
        'mode': 'session',
        'checkout_id': checkout_id,
        'items': [{'sku_id': 'sku-1', 'quantity': quantity}],
        'amounts': {'total': {'currency': 'CNY', 'minor_units': total_minor}},
        'checkout_status': checkout_status,
        'payment_status': 'unpaid',
        'links': links,
    })


class CheckoutMergeTests(unittest.TestCase):
    def test_same_checkout_preview_and_session_become_one_card(self):
        merged = service.merge_checkout_documents([
            (preview(), 'checkout'),
            (session(), 'checkout'),
        ])

        self.assertEqual(len(merged), 1)
        document, kind = merged[0]
        self.assertEqual(kind, 'checkout')
        value = document['value']
        self.assertEqual(value['mode'], 'preview')
        self.assertEqual(value['checkout_id'], 'checkout-1')
        self.assertEqual(value['items'][0]['title'], '测试商品')
        self.assertEqual(value['amounts']['goods'], {'currency': 'CNY', 'minor_units': 7900})
        self.assertEqual(value['checkout_status'], 'ready_for_payment')
        self.assertEqual(value['payment_status'], 'unpaid')
        self.assertEqual(value['links'][0]['rel'], 'payment')
        self.assertEqual(document['revision'], 2)
        self.assertEqual(document['display_order'], 1)

    def test_equal_total_keeps_session_shipping_and_discount(self):
        quote = preview()
        order = session()
        amounts = order['value']['amounts']
        amounts.update({
            'goods': {'currency': 'CNY', 'minor_units': 7900},
            'shipping': {'currency': 'CNY', 'minor_units': 500},
            'discount': {'currency': 'CNY', 'minor_units': 500},
        })

        merged = service.merge_checkout_documents([(quote, 'checkout'), (order, 'checkout')])

        self.assertEqual(len(merged), 1)
        value = merged[0][0]['value']
        self.assertEqual(value['amounts'], amounts)
        self.assertEqual(value['items'], quote['value']['items'])
        self.assertEqual(quote['value']['amounts']['shipping']['minor_units'], 0)

    def test_total_only_session_preserves_preview_breakdown(self):
        quote = preview()
        merged = service.merge_checkout_documents([(quote, 'checkout'), (session(), 'checkout')])
        self.assertEqual(merged[0][0]['value']['amounts'], quote['value']['amounts'])

    def test_partial_session_breakdown_does_not_inherit_stale_preview_fees(self):
        quote = preview()
        order = session()
        amounts = order['value']['amounts']
        amounts['shipping'] = {'currency': 'CNY', 'minor_units': 500}

        merged = service.merge_checkout_documents([(quote, 'checkout'), (order, 'checkout')])
        self.assertEqual(merged[0][0]['value']['amounts'], amounts)

    def test_different_checkout_ids_same_amount_quantity_are_merged(self):
        merged = service.merge_checkout_documents([
            (preview('checkout-1'), 'checkout'),
            (session('checkout-2'), 'checkout'),
        ])

        self.assertEqual(len(merged), 1)
        value = merged[0][0]['value']
        self.assertEqual(value['mode'], 'preview')
        self.assertEqual(value['items'][0]['title'], '测试商品')
        self.assertEqual(value['amounts']['goods'], {'currency': 'CNY', 'minor_units': 7900})
        self.assertEqual(value['links'][0]['rel'], 'payment')

    def test_string_minor_units_cross_id_are_merged(self):
        merged = service.merge_checkout_documents([
            (preview('checkout-1', total_minor=5900), 'checkout'),
            (session('checkout-2', total_minor='5900'), 'checkout'),
        ])

        self.assertEqual(len(merged), 1)
        value = merged[0][0]['value']
        self.assertEqual(value['items'][0]['title'], '测试商品')
        self.assertEqual(value['links'][0]['rel'], 'payment')

    def test_different_amounts_are_not_merged(self):
        merged = service.merge_checkout_documents([
            (preview('checkout-1', total_minor=7900), 'checkout'),
            (session('checkout-2', total_minor=8000), 'checkout'),
        ])

        self.assertEqual(len(merged), 2)

    def test_different_quantities_are_not_merged(self):
        merged = service.merge_checkout_documents([
            (preview('checkout-1', quantity=1), 'checkout'),
            (session('checkout-2', quantity=2), 'checkout'),
        ])

        self.assertEqual(len(merged), 2)

    def test_missing_checkout_ids_same_amount_quantity_are_merged(self):
        merged = service.merge_checkout_documents([
            (preview(checkout_id=None), 'checkout'),
            (session(checkout_id=None), 'checkout'),
        ])

        self.assertEqual(len(merged), 1)

    def test_multiple_same_signature_documents_are_not_merged(self):
        merged = service.merge_checkout_documents([
            (preview('checkout-1'), 'checkout'),
            (preview('checkout-2'), 'checkout'),
            (session('checkout-3'), 'checkout'),
            (session('checkout-4'), 'checkout'),
        ])

        self.assertEqual(len(merged), 4)

    def test_terminal_session_keeps_only_session_card(self):
        merged = service.merge_checkout_documents([
            (preview(), 'checkout'),
            (session(checkout_status='completed'), 'checkout'),
        ])

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0][0]['value']['mode'], 'session')
        self.assertEqual(merged[0][0]['value']['checkout_status'], 'completed')

    def test_unavailable_document_blocks_merge(self):
        merged = service.merge_checkout_documents([
            (preview(status='unavailable'), 'checkout'),
            (session(), 'checkout'),
        ])

        self.assertEqual(len(merged), 2)

    def test_merged_document_renders_single_card_with_amount_breakdown(self):
        merged = service.merge_checkout_documents([
            (preview(), 'checkout'),
            (session(), 'checkout'),
        ])
        out = service.render(
            {'answer': {'value': {'content': '下单预览'}}, 'checkouts': [item[0] for item in merged]},
            'widget',
            3,
        )
        content = out['checkout_content']
        self.assertEqual(out['checkout_count'], 1)
        self.assertEqual(content.count('<article class="fm-commerce">'), 1)
        self.assertIn('确认订单', content); self.assertNotIn('尚未提交', content)
        self.assertIn('商品金额', content)
        self.assertNotIn('支付待核实', content)

    def test_cross_id_post_order_renders_one_card_with_product_and_payment(self):
        merged = service.merge_checkout_documents([
            (preview('checkout-1'), 'checkout'),
            (session('checkout-2', checkout_status='in_progress'), 'checkout'),
        ])
        out = service.render(
            {'answer': {'value': {'content': '下单预览'}}, 'checkouts': [item[0] for item in merged]},
            'widget',
            3,
        )
        content = out['checkout_content']
        self.assertEqual(out['checkout_count'], 1)
        self.assertEqual(content.count('<article class="fm-commerce">'), 1)
        self.assertIn('测试商品', content)
        self.assertIn('处理中', content)
        self.assertIn('打开收银台', content)


if __name__ == '__main__':
    unittest.main()
