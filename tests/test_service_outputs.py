import base64
import gzip
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import client
import cards
import service

class OutputTests(unittest.TestCase):
    def test_invalid_output_directory_is_rejected_before_submission(self):
        class Stub:
            def send(self, *args):
                raise AssertionError('invalid output path must not submit a business request')

        for value in (123, False, None, '', '  ', [], {}):
            with self.subTest(out_dir=value):
                with self.assertRaises(client.ClientError) as caught:
                    service.handle(Stub(), {'op': 'send', 'conversation': 'c',
                                           'text': 'new request', 'out_dir': value}, 'widget')
                self.assertEqual(caught.exception.code, 'INVALID_REQUEST')

    def test_commerce_families_coexist_without_a_text_answer(self):
        class Stub:
            def send(self, *args):
                return {
                    'ok': True, 'status': 'completed',
                    'cart': {'status': 'current', 'items': []},
                    'address_snapshots': [service.address_cards.unavailable()],
                    'logistics_snapshots': [service.logistics_cards.unavailable()],
                    'customer_service_snapshots': [service.customer_service_cards.unavailable()],
                    'checkouts': [{'schema_version': 1, 'value': {'status': 'unavailable'}}],
                    'after_sales': [{'schema_version': 1, 'value': {'status': 'unavailable'}}],
                }

        with tempfile.TemporaryDirectory() as directory:
            output = service.handle(Stub(), {'op': 'send', 'conversation': 'coexist',
                                            'text': '查询各组件'}, 'widget', directory)
            for family in ('cart', 'address', 'logistics', 'customer_service', 'checkout', 'after_sale'):
                with self.subTest(family=family):
                    self.assertEqual(output[family + '_fragment_file'], output[family + '_file'])
                    self.assertTrue(Path(output[family + '_file']).is_file())
            self.assertNotIn('answer_file', output)
            self.assertNotIn('presentation_errors', output)

    def test_v2_text_only_result_writes_current_answer_without_a_card(self):
        with tempfile.TemporaryDirectory() as d:
            api = client.Client('https://control.test', 'agent', client.Store(str(Path(d) / 'state')))
            text = '该状态下未查到订单，可以继续查询最近订单。'
            api.documents = lambda *args: [
                {'kind': 'request.status', 'schema_version': 1, 'request_id': 'r',
                 'value': {'status': 'completed', 'answer_document_id': 'answer'}},
                {'kind': 'message', 'schema_version': 2, 'document_id': 'answer',
                 'request_id': None, 'revision': 43,
                 'value': {'role': 'assistant', 'content': text}}]
            api.send = lambda *args: api.settle('c', {
                'id': 's', 'pending': {'request_id': 'r', 'start_revision': 40}}, 'completed')
            output = service.handle(api, {'op': 'send', 'conversation': 'c',
                                         'text': '查我已发货订单的物流'}, 'widget', str(Path(d) / 'out'))
            self.assertTrue(output['ok'])
            self.assertEqual(output['status'], 'completed')
            self.assertEqual(Path(output['answer_file']).read_text(encoding='utf8').strip(), text)
            self.assertNotIn('logistics_file', output)
            self.assertNotIn('error', output)

    def test_cart_and_products_follow_each_format(self):
        item = {'title': '推荐商品', 'rank': 1, 'price': '29.9', 'url': None, 'thumbnail': ''}
        cart = {'status': 'current', 'items': [{'sku_id': 's', 'title': '<script> & 面膜',
                                                 'quantity': 2, 'checked': False, 'price': 9.5}]}
        with tempfile.TemporaryDirectory() as d:
            for fmt in ('widget', 'html', 'md'):
                with self.subTest(format=fmt), patch.object(cards, 'collect', return_value=[item.copy()]):
                    output = service.render({'cart': cart}, fmt, 0, True)
                    service.write_outputs(output, {'conversation': 'c'}, d)
                    product = Path(output['html_file']).read_text(encoding='utf8')
                    cart_content = Path(output['cart_file']).read_text(encoding='utf8')
                    self.assertIn('推荐商品', product)
                    self.assertIn('&lt;script&gt; &amp; 面膜', cart_content)
                    self.assertNotIn('<script>', cart_content)
                    if fmt == 'md':
                        self.assertIn(r'未选 · 数量 2 · 单价 ¥9\.50', cart_content)
                    else:
                        self.assertIn('class="fm-commerce"', cart_content)
                        self.assertIn('2 件', cart_content)
                        self.assertIn('单价 ¥9.50', cart_content)
                        self.assertIn('未选', cart_content)
                        self.assertNotIn('合计', cart_content)
                    if fmt == 'widget':
                        self.assertEqual(output['cart_fragment_file'], output['cart_file'])
                        self.assertNotIn('<!doctype', cart_content)
                        self.assertNotIn('page_file', output)
                    elif fmt == 'html':
                        self.assertEqual(output['cart_page_file'], output['cart_file'])
                        self.assertTrue(cart_content.startswith('<!doctype html>'))
                        self.assertTrue(product.startswith('<!doctype html>'))
                        self.assertNotIn('fragment_file', output)
                    else:
                        self.assertTrue(output['cart_file'].endswith('.md'))
                        self.assertTrue(output['html_file'].endswith('.cards.md'))
                        self.assertNotIn('<section', cart_content)

    def test_cart_document_is_rendered_and_written_privately(self):
        class Stub:
            def send(self, *args):
                return {'ok': True, 'status': 'completed', 'cart': {'status': 'current', 'items': [
                    {'sku_id': 'sku', 'title': '<面膜> [特价]', 'quantity': 2, 'checked': True, 'price': 29.9},
                    {'sku_id': 'sku2', 'quantity': 1, 'checked': False}]}}
        with tempfile.TemporaryDirectory() as d:
            result = service.handle(Stub(), {'op': 'send', 'conversation': 'c', 'text': '查看购物车'}, 'md', d)
            self.assertEqual(result['cart_status'], 'current')
            path = Path(result['cart_file'])
            content = path.read_text(encoding='utf8')
            self.assertIn('&lt;面膜&gt; \\[特价\\]', content)
            self.assertIn(r'已选 · 数量 2 · 单价 ¥29\.90', content)
            self.assertIn('商品：未选 · 数量 1 · 价格待确认', content)
            self.assertNotIn('sku', content)
            if os.name != 'nt': self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_cart_empty_unavailable_and_invalid_do_not_look_alike(self):
        self.assertEqual(service.render_cart({'status': 'current', 'items': []}), ('current', '购物车为空。\n'))
        for value in ({'status': 'unavailable', 'items': []}, {'status': 'current', 'items': [{}]},
                      {'status': 'current', 'items': [{'sku_id': 's', 'quantity': True, 'checked': True}]}):
            status, text = service.render_cart(value)
            self.assertEqual(status, 'unavailable')
            self.assertIn('避免重复操作', text)
        for fmt in ('widget', 'html', 'md'):
            status, content = service.render_cart({'status': 'unavailable', 'items': []}, fmt)
            self.assertEqual(status, 'unavailable')
            self.assertIn('避免重复操作', content)
            self.assertNotIn('购物车为空', content)

    def test_cart_card_uses_only_public_snapshot_fields(self):
        cart = {'status': 'current', 'items': [{'sku_id': 's', 'title': '商品',
                 'quantity': 1, 'checked': True}]}
        _, content = service.render_cart(cart, 'widget')
        self.assertIn('已选中', content)
        self.assertIn('价格待确认', content)
        self.assertIn('1 件', content)
        self.assertNotIn('单价 ¥', content)
        self.assertNotIn('合计', content)
        self.assertNotIn('首单优惠', content)
        self.assertNotIn('<button', content)

    def test_cart_thumbnails_are_inlined_per_item_and_not_fetched_for_markdown(self):
        url = 'https://filtering-tech-product-data.oss-cn-beijing.aliyuncs.com/sku.png'
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aXsAAAAASUVORK5CYII=')
        cart = {'status': 'current', 'items': [
            {'sku_id': 's1', 'title': '有图', 'quantity': 1, 'checked': True, 'thumbnail': url},
            {'sku_id': 's2', 'title': '无图', 'quantity': 2, 'checked': False,
             'thumbnail': 'javascript:alert(1)'}]}
        with patch.object(cards, 'thumbnail_data', return_value=(png, 'image/png')) as fetch:
            for fmt in ('widget', 'html'):
                _, content = service.render_cart(cart, fmt)
                self.assertIn('src="data:image/png;base64,', content)
                self.assertEqual(content.count('<img '), 1)
                self.assertIn('暂无图', content)
                self.assertNotIn(url, content)
                self.assertNotIn('javascript:', content)
            self.assertEqual(fetch.call_count, 2)
            _, markdown = service.render_cart(cart, 'md')
            self.assertEqual(fetch.call_count, 2)
            self.assertNotIn('data:image', markdown)
        with patch.object(cards, 'thumbnail_data', return_value=None):
            _, content = service.render_cart(cart, 'widget')
            self.assertNotIn('<img ', content)
            self.assertEqual(content.count('暂无图'), 2)

    def test_cart_thumbnail_download_rejects_unapproved_hosts(self):
        self.assertIsNone(cards.thumbnail_data('https://example.org/image.png', 1))

    def test_old_format_parameters_are_rejected(self):
        class Stub: pass
        for fmt in ('markdown', 'text', 'json'):
            with self.subTest(format=fmt), self.assertRaises(service.ClientError) as error:
                service.handle(Stub(), {'op': 'send', 'conversation': 'c', 'text': 'x', 'format': fmt}, 'widget')
            self.assertEqual(error.exception.code, 'INVALID_FORMAT')
        self.assertEqual(service.handle(Stub(), {'op': 'ping'}, 'widget')['capabilities']['formats'],
                         ['widget', 'html', 'md'])

    def test_markdown_escapes_are_readable_in_answer_and_cards(self):
        result = {'answer': {'value': {'content': r'价格 29\.9，敷15\-20分钟，\* 和 29\\.9，\n'}},
                  'context_documents': [{'kind': 'filtalgo.shopping.block:filtmall.product-card/v2',
                      'value': {'block': {'schema': 'filtmall.product-card/v2', 'payload': {
                          'product': {'goods_id': '1', 'title': r'商品 29\.9', 'price_amount': r'29\.9'}}}}}]}
        rendered = service.render(result, 'widget', 0, True)
        self.assertEqual(rendered['answer'], r'价格 29.9，敷15-20分钟，* 和 29\\.9，\n')
        self.assertEqual(rendered['widget_cards'][0]['title'], '商品 29.9')
        self.assertEqual(rendered['widget_cards'][0]['price'], '29.9')

    def test_v2_card_preserves_text_and_escapes_html(self):
        title = '商品 <测试> & "规格"'
        block = {'schema': 'filtmall.product-card/v2', 'payload': {
            'rank': 1, 'product': {'goods_id': 'a&b', 'sku_id': 's', 'title': title,
                                    'price_amount': '12.00'}, 'recommendation_reason': '安全 <好>'}}
        result = {'context_documents': [{'kind': 'filtalgo.shopping.block:filtmall.product-card/v2',
                                         'value': {'block': block}}]}
        card = cards.collect(result, cards.DEFAULT_URL_BASE)[0]
        self.assertEqual(card['title'], title)
        self.assertEqual(card['url'], 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=a%26b&skuId=s')
        rendered = cards.render_widget([card], {}, 'light', images=False)
        self.assertIn('商品 &lt;测试&gt; &amp; &quot;规格&quot;', rendered)
        self.assertIn('安全 &lt;好&gt;', rendered)

    def test_once_reads_one_request_and_exits(self):
        with tempfile.TemporaryDirectory() as d:
            proc = subprocess.run([sys.executable, str(Path(service.__file__)), '--once', '--state-dir', d],
                                  input='{"op":"ping"}\n{"op":"ping"}\n', text=True, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = proc.stdout.splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0])['status'], 'idle')

    def test_once_defaults_to_send(self):
        with tempfile.TemporaryDirectory() as d:
            proc = subprocess.run([sys.executable, str(Path(service.__file__)), '--once', '--state-dir', d],
                                  input='{"conversation":"test","text":""}\n', text=True, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)['error']['code'], 'INVALID_TEXT')

    def test_data_uri_must_fit_thumbnail_limits(self):
        def png(w, h, extra=b''):
            return b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' + w.to_bytes(4, 'big') + h.to_bytes(4, 'big') + extra
        def uri(data): return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
        self.assertIsNotNone(cards.thumbnail_data(uri(png(160, 160)), 1))
        self.assertIsNone(cards.thumbnail_data(uri(png(400, 400)), 1))
        self.assertIsNone(cards.thumbnail_data(uri(png(10, 10, b'x' * 16000)), 1))

    def test_fragment_page_are_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            out = {'_format': 'widget', 'cards_html': '<div><a href="https://example.test">商品</a></div>'}
            page_out = {'_format': 'html', 'cards_html': out['cards_html']}
            service.write_outputs(out, {'conversation': 'c'}, d)
            service.write_outputs(page_out, {'conversation': 'c'}, d)
            fragment = Path(out['fragment_file']).read_text(encoding='utf8')
            page = Path(page_out['page_file']).read_text(encoding='utf8')
            self.assertFalse(fragment.startswith('<!doctype'))
            self.assertIn(fragment, page)
            self.assertTrue(page.startswith('<!doctype html>'))
            self.assertEqual(out['html_file'], out['fragment_file'])
            self.assertEqual(page_out['html_file'], page_out['page_file'])
            self.assertNotIn('page_file', out)
            self.assertNotIn('fragment_file', page_out)

    def test_widget_embeds_compressed_image(self):
        data = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aXsAAAAASUVORK5CYII=')
        item = {'title': '商品', 'url': 'https://example.test', 'thumbnail': 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')}
        with tempfile.TemporaryDirectory() as d:
            with patch.object(cards, 'collect', return_value=[item]), patch.object(cards, 'attach_answer_reasons'), patch.object(cards, 'attach_answer_analysis'):
                result = service.render({}, 'widget', 0)
                service.write_outputs(result, {'conversation': 'c'}, d)
            fragment = Path(result['fragment_file']).read_text(encoding='utf8')
            self.assertNotIn('page_file', result)
            import re
            match = re.search(r'src="data:image/png;base64,([^"]+)"', fragment)
            self.assertIsNotNone(match)
            compressed = base64.b64decode(match.group(1))
            self.assertLessEqual(len(compressed), cards.IMAGE_MAX_BYTES)
            self.assertLessEqual(max(cards.image_dimensions(compressed)), cards.IMAGE_MAX_SIDE)
            self.assertFalse(Path(result['fragment_file']).parent.joinpath('images').exists())

    def test_invalid_image_uses_placeholder(self):
        items = [{'thumbnail': 'data:image/png;base64,' + base64.b64encode(b'\x89PNG\r\n\x1a\ninvalid').decode()}]
        cards.inline_images(items, 1)
        self.assertEqual(items[0]['thumbnail'], '')

    def test_normal_repeat_after_completion(self):
        from test_guards import make_client
        api = make_client()
        api.http.operation_status = 'completed'
        api.send('c', '相同问题', timeout=1)
        self.assertEqual(api.send('c', '相同问题', wait=False)['status'], 'accepted')

    def test_async_send_preserves_authorization(self):
        class Fake:
            def send(self, *args): return {'ok': True, 'status': 'authorization_required', 'authorization_url': 'https://example.test/auth'}
        result = service.handle(Fake(), {'op': 'send', 'conversation': 'c', 'text': 'x', 'wait': False}, 'md')
        self.assertEqual(result['status'], 'authorization_required')
        self.assertIn('authorization_url', result)

    def test_private_output_permissions(self):
        if os.name == 'nt': self.skipTest('Unix permissions')
        with tempfile.TemporaryDirectory() as d:
            out = {'answer': 'private'}
            service.write_outputs(out, {'conversation': 'c'}, d)
            path = Path(out['answer_file'])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    @unittest.skipIf(os.name == 'nt', 'Unix permissions')
    def test_existing_custom_output_parent_permissions_are_preserved(self):
        for mode in (0o755, 0o775, 0o700):
            with self.subTest(mode=oct(mode)), tempfile.TemporaryDirectory() as directory:
                shared = Path(directory) / 'shared'
                shared.mkdir()
                shared.chmod(mode)
                target = shared / 'answer.md'
                target.write_text('previous output', encoding='utf8')
                target.chmod(0o644)
                output = {'answer': 'private replacement'}
                service.write_outputs(output, {'conversation': 'c', 'answer_path': str(target)}, None)
                self.assertEqual(shared.stat().st_mode & 0o777, mode)
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(target.read_text(encoding='utf8'), 'private replacement')

    @unittest.skipIf(os.name == 'nt', 'Unix permissions')
    def test_new_output_directory_chain_is_private_with_permissive_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            ancestor = Path(directory)
            ancestor.chmod(0o755)
            target = ancestor / 'new-parent' / 'new-child' / 'answer.md'
            previous_umask = os.umask(0)
            try:
                output = {'answer': 'private'}
                service.write_outputs(output, {'conversation': 'c', 'answer_path': str(target)}, None)
            finally:
                os.umask(previous_umask)
            self.assertEqual(ancestor.stat().st_mode & 0o777, 0o755)
            self.assertEqual(target.parent.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(target.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    @unittest.skipIf(os.name == 'nt', 'Unix permissions')
    def test_reused_default_output_directory_keeps_existing_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            first = {'answer': 'first'}
            service.write_outputs(first, {'conversation': 'c'}, directory)
            parent = Path(first['answer_file']).parent
            parent.chmod(0o755)
            second = {'answer': 'second'}
            service.write_outputs(second, {'conversation': 'c'}, directory)
            self.assertEqual(parent.stat().st_mode & 0o777, 0o755)
            self.assertNotEqual(first['answer_file'], second['answer_file'])
            self.assertEqual(Path(second['answer_file']).stat().st_mode & 0o777, 0o600)

    def test_untrusted_thumbnail_never_fetches(self):
        with patch('urllib.request.build_opener', side_effect=AssertionError('network')):
            for url in ('http://127.0.0.1/private', 'https://evil.example/x', 'data:image/svg+xml,x'):
                self.assertIsNone(cards.thumbnail_data(url, 1))

    def test_heartbeat_updates_during_wait(self):
        class Fake:
            def resume(self, *args):
                time.sleep(0.7)
                return {'ok': True, 'status': 'completed'}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'heartbeat.json'
            service.run_request(Fake(), {'op': 'resume', 'conversation': 'c'}, 'md', heartbeat_path=path)
            self.assertTrue(path.exists())

    def test_invalid_timeout_does_not_submit(self):
        class Fake:
            def send(self, *args): raise AssertionError('must not submit')
        with self.assertRaises(client.ClientError):
            service.handle(Fake(), {'op': 'send', 'conversation': 'c', 'text': 'x', 'timeout': 'bad'}, 'json')
    def test_region_roundtrip(self):
        nodes = [['11', '0', '北京市', 'province']]
        value = {'schema': 'filtmall.region-selector/v1', 'encoding': 'gzip+base64', 'columns': ['id', 'parent_id', 'name', 'level'], 'root_id': '0', 'group_id': 'a', 'count': 1, 'data': base64.b64encode(gzip.compress(json.dumps(nodes).encode())).decode()}
        selector = client.decode_region_selector({'value': value})
        class Fake:
            def send(self, *args): return {'ok': True, 'status': 'completed', 'region_selector': selector}
        with tempfile.TemporaryDirectory() as d:
            result = service.handle(Fake(), {'op': 'send', 'conversation': 'c', 'text': '创建地址'}, 'md', d)
            self.assertTrue(result['region_selection_required'])
            self.assertNotIn('region_selector_fragment_file', result)
            self.assertNotIn('region_selector_file', result)

    def test_region_lookup_checks_complete_parent_path(self):
        import region_lookup
        data = json.loads((region_lookup.SKILL_DIR / 'data' / 'regions-pre.json').read_text(encoding='utf8'))
        result = region_lookup.lookup({'environment': 'pre', 'op': 'resolve', 'names': ['北京市', '北京市', '东城区']}, data)
        self.assertEqual(result['ids'], ['11', '1101', '110101'])
        self.assertEqual(region_lookup.lookup({'environment': 'pre', 'op': 'resolve', 'ids': result['ids']}, data)['names'], result['names'])
        self.assertFalse(region_lookup.lookup({'environment': 'pre', 'op': 'resolve', 'ids': ['11', '1101', '999999']}, data)['ok'])
        self.assertIn('东城区', [x['name'] for x in region_lookup.lookup({'environment': 'pre', 'op': 'children', 'parent_id': '1101'}, data)['regions']])
        self.assertEqual(region_lookup.lookup({'op': 'children', 'parent_id': '0'}, data)['error'], 'ENVIRONMENT_MISMATCH')
        self.assertEqual(region_lookup.lookup({'environment': 'prod', 'op': 'children', 'parent_id': '0'}, data)['error'], 'ENVIRONMENT_MISMATCH')

    def test_no_public_response_propagated(self):
        class Fake:
            def resume(self, *args): return {'ok': False, 'status': 'completed', 'error': {'code': 'NO_PUBLIC_RESPONSE', 'message': '无结果'}}
        result = service.handle(Fake(), {'op': 'resume', 'conversation': 'c'}, 'md')
        self.assertEqual(result['error']['code'], 'NO_PUBLIC_RESPONSE')
        self.assertFalse(result['ok'])

    def test_invalid_format_before_send(self):
        class Fake:
            def send(self, *args): raise AssertionError('must not submit')
        with self.assertRaises(client.ClientError) as exc:
            service.handle(Fake(), {'op': 'send', 'conversation': 'c', 'text': 'x', 'format': 'bad'}, 'md')
        self.assertEqual(exc.exception.code, 'INVALID_FORMAT')

    def test_output_files_do_not_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = {'answer': 'first'}, {'answer': 'second'}
            service.write_outputs(a, {'conversation': 'c'}, d)
            service.write_outputs(b, {'conversation': 'c'}, d)
            self.assertNotEqual(a['answer_file'], b['answer_file'])
            self.assertEqual(Path(a['answer_file']).read_text(encoding='utf8'), 'first')

    def test_custom_output_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out = {'cards_html': '<div>卡</div>', 'answer': '正文'}
            request = {'conversation': 'c',
                       'out_dirs': {'fragment_path': str(root / 'vis' / 'cards.html'),
                                    'page_path': str(root / 'vis' / 'page.html'),
                                    'answer_path': str(root / 'vis' / 'answer.md')}}
            service.write_outputs(out, request, str(root / 'default'))
            self.assertEqual(Path(out['fragment_file']).read_text(encoding='utf8'), '<div>卡</div>')
            self.assertEqual(Path(out['answer_file']).read_text(encoding='utf8'), '正文')
            self.assertEqual(Path(out['fragment_file']), (root / 'vis' / 'cards.html').resolve())
            self.assertFalse((root / 'default').exists())
            again = {'cards_html': '<div>新</div>', 'answer': '新正文'}
            service.write_outputs(again, request, str(root / 'default'))
            self.assertEqual(Path(again['fragment_file']).read_text(encoding='utf8'), '<div>新</div>')

    def test_rejects_bad_output_paths(self):
        for bad in ({'out_dirs': {'fragment_path': ''}},
                    {'out_dirs': {'unknown': 'x'}},
                    {'out_dirs': ['x']},
                    {'page_path': '   '}):
            request = {'conversation': 'c', **bad}
            with self.assertRaises(service.ClientError) as ctx:
                service.handle(None, {'op': 'send', 'text': 'hi', **request}, 'widget')
            self.assertEqual(ctx.exception.code, 'INVALID_REQUEST')


    def test_payment_links_extracted_from_answer(self):
        answer = ('订单已提交，订单号 O1，状态待付款。\n'
                  '支付链接：https://pre-buyer.filtalgo.com/payment/cashier?orderSn=T1&paymentScene=TRADE\n'
                  '商品页：https://filtalgo.com/pages/goods/product/detail?goodsId=1\n'
                  '钱包：https://example.test/pay/1。')
        self.assertEqual(service.extract_payment_links(answer),
                         ['https://pre-buyer.filtalgo.com/payment/cashier?orderSn=T1&paymentScene=TRADE',
                          'https://example.test/pay/1'])
        self.assertEqual(service.extract_payment_links('订单已提交，待付款。'), [])

    def test_payment_links_in_payload(self):
        self.assertEqual(service.extract_payment_links(None), [])
        result = {'answer': {'value': {'content': '收银台：https://a.test/cashier?x=1'}}}
        payload = service.render(result, 'markdown', 0)
        links = service.extract_payment_links(payload['answer'])
        self.assertEqual(links, ['https://a.test/cashier?x=1'])

    def test_session_library_carry_only_prepends_on_explicit_reference(self):
        carried_docs = [
            {
                'kind': 'filtalgo.shopping.block:filtmall.product-card/v1',
                'schema_version': 1,
                'value': {
                    'block': {
                        'schema': 'filtmall.product-card/v1',
                        'payload': {'product': {'goods_id': 'g1', 'sku_id': 's1', 'title': '察罕苏力德风干牛肉干原味250g', 'price': '49.9'}},
                    }
                },
            },
            {
                'kind': 'filtalgo.shopping.block:filtmall.product-card/v1',
                'schema_version': 1,
                'value': {
                    'block': {
                        'schema': 'filtmall.product-card/v1',
                        'payload': {'product': {'goods_id': 'g2', 'sku_id': 's2', 'title': '科尔沁手撕风干牛肉干200g', 'price': '39.9'}},
                    }
                },
            },
        ]

        class Stub:
            def __init__(self, store_dir):
                self.store = client.Store(store_dir)
                self.base_url = 'https://control.example.test'

            def send(self, *args):
                return {
                    'ok': True, 'status': 'completed',
                    'answer': {'value': {'content': '该商品不支持七天无理由退货。'}},
                    'carry': {'session_id': 's1', 'end_revision': 10},
                }

            def carried_product_documents(self, **kwargs):
                return carried_docs

        with tempfile.TemporaryDirectory() as d:
            stub = Stub(str(Path(d) / 'state'))
            out_qa = service.handle(
                stub,
                {'op': 'send', 'conversation': 'c1', 'text': '察罕苏力德牛肉干支持七天无理由退货吗？'},
                'html',
                str(Path(d) / 'out1'),
            )
            display_qa = Path(out_qa['display_file']).read_text(encoding='utf8')
            self.assertNotIn('会话内已有商品信息', display_qa)
            self.assertNotIn('card_source', out_qa)

            out_ref = service.handle(
                stub,
                {'op': 'send', 'conversation': 'c1', 'text': '第1款支持七天无理由退货吗？'},
                'html',
                str(Path(d) / 'out2'),
            )
            display_ref = Path(out_ref['display_file']).read_text(encoding='utf8')
            self.assertIn('会话内已有商品信息', display_ref)
            self.assertIn('察罕苏力德风干牛肉干原味250g', display_ref)
            self.assertNotIn('科尔沁手撕风干牛肉干200g', display_ref)
            self.assertEqual(out_ref.get('card_source'), 'session-library')

    @unittest.skipIf(os.name == 'nt', 'Unix permissions')
    def test_public_product_html_cards_use_0644_0755_while_private_files_stay_0600(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            root.chmod(0o775)
            out_pub = {
                'cards_html': '<section>推荐商品</section>',
                'detail_content': '<!doctype html><section>详情</section>',
                'welcome_content': '<!doctype html><section>欢迎</section>',
                'display_content': '正文内容',
                'brief_content': '简短摘要',
                'answer': '远端答复',
                'host_profile': {'cards': 'required'},
                '_format': 'html',
            }
            out_priv = {
                'login_content': '<!doctype html><section>登录</section>',
                'checkout_content': '<!doctype html><section>结算</section>',
                'cart_content': '<!doctype html><section>购物车</section>',
                'display_content': '私有正文',
                'answer': '私有答复',
                'host_profile': {'cards': 'required'},
                '_format': 'html',
            }
            previous_umask = os.umask(0o077)
            try:
                service.write_outputs(out_pub, {'conversation': 'pub-posix'}, str(root))
                service.write_outputs(out_priv, {'conversation': 'priv-posix'}, str(root))
            finally:
                os.umask(previous_umask)
            # Pre-existing parent permissions are never tightened.
            self.assertEqual(root.stat().st_mode & 0o777, 0o775)
            # Public product HTML cards are world-readable (0o644) in 0o755 dirs.
            for key in ('page_file', 'detail_file', 'welcome_file'):
                path = Path(out_pub[key])
                self.assertEqual(path.stat().st_mode & 0o777, 0o644, key)
                self.assertEqual(path.parent.stat().st_mode & 0o777, 0o755, key)
            # Markdown files in public conversation still stay 0o600.
            for key in ('display_file', 'brief_file', 'answer_file'):
                self.assertEqual(Path(out_pub[key]).stat().st_mode & 0o777, 0o600, key)
            # Sensitive / private outputs remain strictly 0o600 inside 0o700 dir.
            for key in ('login_file', 'checkout_file', 'cart_file', 'display_file', 'answer_file'):
                path = Path(out_priv[key])
                self.assertEqual(path.stat().st_mode & 0o777, 0o600, key)
                self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700, key)

    def test_posix_permission_modes_dispatched_for_public_vs_private_outputs(self):
        chmod_calls = []

        def fake_chmod(path, mode):
            chmod_calls.append((Path(path), mode))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = {
                'cards_html': '<section>推荐商品</section>',
                'detail_content': '<!doctype html><section>详情</section>',
                'welcome_content': '<!doctype html><section>欢迎</section>',
                'login_content': '<!doctype html><section>登录</section>',
                'checkout_content': '<!doctype html><section>结算</section>',
                'display_content': '正文内容',
                'brief_content': '简短摘要',
                'answer': '远端答复',
                'host_profile': {'cards': 'required'},
                '_format': 'html',
            }
            with patch.object(service, '_set_posix_mode', side_effect=fake_chmod):
                service.write_outputs(out, {'conversation': 'pub-priv-dispatch'}, str(root))

            # Pre-existing parent dir must never be chmod-ed.
            self.assertFalse(any(p == root for p, _ in chmod_calls))
            file_modes = [mode for p, mode in chmod_calls if p.name.startswith('.commerce-')]
            self.assertEqual(file_modes.count(0o644), 3)  # detail, welcome, page
            self.assertEqual(file_modes.count(0o600), 5)  # checkout, login, display, brief, answer
            # Public-only run creates conversation directory with 0o755.
            chmod_calls.clear()
            out_pub = {
                'cards_html': '<section>推荐商品</section>',
                'display_content': '正文内容',
                'host_profile': {'cards': 'required'},
                '_format': 'html',
            }
            with patch.object(service, '_set_posix_mode', side_effect=fake_chmod):
                service.write_outputs(out_pub, {'conversation': 'pub-only-dispatch'}, str(root))
            conv_dir = Path(out_pub['page_file']).parent
            self.assertIn((conv_dir, 0o755), chmod_calls)
            self.assertFalse(any(p == root for p, _ in chmod_calls))
            pub_file_modes = [mode for p, mode in chmod_calls if p.name.startswith('.commerce-')]
            self.assertEqual(pub_file_modes, [0o644, 0o600])


if __name__ == '__main__': unittest.main()
