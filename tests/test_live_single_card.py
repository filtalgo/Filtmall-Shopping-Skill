"""End-to-end multi-card per-turn isolation, shared daemon, direct MCP API, inline study_candidate, CORS, and Windows/POSIX tests."""
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import card_kit  # noqa: E402
import live  # noqa: E402
import member_auth  # noqa: E402
import service  # noqa: E402
from client import ClientError, Store  # noqa: E402


def _product_reply(title='科薇嫚保湿面膜', price=49, goods_id='1001', sku_id='2001'):
    return {
        'ok': True,
        'status': 'completed',
        'request_id': 'req-' + goods_id,
        'answer': {'value': {'content': '推荐 %s，价格 ¥%s。' % (title, price)}},
        'context_documents': [{
            'kind': 'filtalgo.shopping.block:filtmall.product-card/v1',
            'document_id': 'doc-' + goods_id,
            'request_id': 'req-' + goods_id,
            'revision': 1,
            'value': {
                'block': {
                    'schema': 'filtmall.product-card/v1',
                    'payload': {
                        'rank': 1,
                        'product': {
                            'goods_id': goods_id,
                            'sku_id': sku_id,
                            'title': title,
                            'price_amount': price,
                            'spec_summary': '28ml×5片',
                        },
                        'hit_tags': ['敏感肌友好'],
                    },
                },
            },
        }],
    }


def _analysis_reply(title='珀莱雅红宝石面霜'):
    return {
        'ok': True,
        'status': 'completed',
        'answer': {'value': {'content': '结论：成分扎实，值得买。'}},
        'context_documents': [{
            'kind': 'filtalgo.shopping.block:filtmall.product-analysis/v1',
            'revision': 2,
            'value': {
                'block': {
                    'schema': 'filtmall.product-analysis/v1',
                    'payload': {
                        'mode': 'external',
                        'title': title,
                        'summary': '配方扎实，适合干皮抗老。',
                        'pros': ['保湿好'],
                        'cons': ['质地略厚'],
                    },
                },
            },
        }],
    }


class StubClient:
    def __init__(self, state_dir, sends=(), environment='prod', buyer_origin='https://m.filtalgo.com'):
        self.store = Store(state_dir)
        self.sends = list(sends)
        self.environment = environment
        self.buyer_mobile_origin = buyer_origin
        self.user_key = 'local'
        self.said = []
        self.logged_out = 0

    def conversation(self, conv):
        return {'delegation_id': 'del_test'}

    def send(self, conv, text, *args):
        self.said.append(text)
        item = self.sends.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def logout(self, conv):
        self.logged_out += 1
        return {'ok': True, 'status': 'logged_out'}


class SingleCardIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_dir = Path(self.tmp.name) / 'state'
        self.out_dir = Path(self.tmp.name) / 'out'
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _start_daemon(self, desk, conf, conversation='conv-single'):
        ready = threading.Event()
        box = {}

        def on_ready(server, active_conf):
            box['server'] = server
            box['conf'] = active_conf
            ready.set()

        t = threading.Thread(
            target=live.serve,
            args=(desk, conf),
            kwargs={
                'directory': self.state_dir,
                'conversation': conversation,
                'idle': 30.0,
                'longest': 60.0,
                'on_ready': on_ready,
            },
            daemon=True,
        )
        t.start()
        self.assertTrue(ready.wait(5), 'daemon failed to start')
        def _stop():
            desk.close_all_sse()
            if box.get('server'):
                box['server'].shutdown()
            t.join(timeout=3)
        self.addCleanup(_stop)
        return box['server'], box['conf']

    def test_directory_isolation_and_per_turn_independent_cards_share_daemon(self):
        client = StubClient(self.state_dir, sends=[
            _product_reply('第一轮面膜', 49, '1001', '2001'),
            _product_reply('第二轮精华', 89, '1002', '2002'),
        ])
        conv = 'conv-isolation'

        # Turn 1: daemon not yet running -> writes turns/turn-<stamp>/筛电推荐-<mmdd-HHMM>.html and md/turn-<stamp>.display.md
        out1 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '推荐面膜', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        card1 = Path(out1['html_file'])
        self.assertTrue(card1.name.startswith('筛电推荐-'))
        self.assertTrue(card1.name.endswith('.html'))
        self.assertTrue(card1.parent.name.startswith('turn-'))
        self.assertEqual(card1.parent.parent.name, 'turns')
        self.assertEqual(out1['card_pushed'], False)
        self.assertEqual(out1['card_rev'], 1)
        self.assertIn('live_command', out1)
        self.assertEqual(Path(out1['display_file']).parent.name, 'md')
        self.assertEqual(list(card1.parent.iterdir()), [card1])
        shell1_bytes = card1.read_bytes()
        shell1_mtime = card1.stat().st_mtime_ns
        self.assertIn(b'id="sd-initial-state"', shell1_bytes)
        self.assertIn(b'"cardMode":"multi"', shell1_bytes)
        self.assertIn('第一轮面膜'.encode('utf-8'), shell1_bytes)

        # Start ONE shared daemon using reserved conf
        conf, running_before = live.reserve(self.state_dir, conv)
        self.assertFalse(running_before)
        desk = live.Desk(client, conv, self.state_dir)
        _srv, active_conf = self._start_daemon(desk, conf, conversation=conv)

        # Subscribe to SSE (must receive ready, and MUST NOT receive cross-card state overwrite from Turn 2)
        sse_q = desk.subscribe_sse()
        self.addCleanup(desk.unsubscribe_sse, sse_q)

        # Turn 2 while daemon is online -> emits a BRAND-NEW isolated card, omits live_command, NEVER overwrites Turn 1!
        out2 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '推荐精华', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        card2 = Path(out2['html_file'])
        self.assertNotEqual(card2, card1)
        self.assertNotEqual(card2.parent, card1.parent)
        self.assertTrue(card2.name.startswith('筛电推荐-'))
        self.assertTrue(card2.parent.name.startswith('turn-'))
        self.assertEqual(card2.parent.parent.name, 'turns')
        self.assertEqual(out2['card_pushed'], False)
        self.assertEqual(out2['card_rev'], 2)
        self.assertNotIn('live_command', out2)
        self.assertEqual(Path(out2['display_file']).parent.name, 'md')
        # Turn 1's isolated directory & bytes/mtime MUST remain completely untouched!
        self.assertEqual(list(card1.parent.iterdir()), [card1])
        self.assertEqual(card1.read_bytes(), shell1_bytes)
        self.assertEqual(card1.stat().st_mtime_ns, shell1_mtime)
        # Turn 2's isolated directory contains ONLY card2 with cardMode=='multi' and same liveBase!
        self.assertEqual(list(card2.parent.iterdir()), [card2])
        shell2_text = card2.read_text('utf-8')
        self.assertIn('"cardMode":"multi"', shell2_text)
        self.assertIn('第二轮精华', shell2_text)
        self.assertIn(live.base(active_conf), shell2_text)
        # Zero cross-card SSE state push broadcast
        self.assertTrue(sse_q.empty())

    def test_chinese_card_filenames_and_standalone_raw_data(self):
        conv = 'conv-names'
        logistics_reply = {
            'ok': True,
            'status': 'completed',
            'answer': {'value': {'content': '包裹运输中。'}},
            'logistics_snapshots': [{
                'status': 'current',
                'query': {'order_sn': 'FT20261227001', 'package_no': 'PKG1', 'include_items': False, 'include_traces': True},
                'fetched_at': 1766793600000,
                'empty_reason': None,
                'reason': None,
                'packages': [{
                    'package_no': 'PKG1',
                    'logistics_name': '顺丰速运',
                    'logistics_no': 'SF123456789',
                    'logistics_time': '2026-12-27 10:00:00',
                    'items': [],
                    'trace_status': 'available',
                    'trace_order': 'source',
                    'traces': [{'time': '2026-12-27 10:00', 'occurred_at': None, 'description': '已揽收', 'location': '北京', 'status': 'COLLECTED'}],
                }],
            }],
        }
        client = StubClient(self.state_dir, sends=[logistics_reply])

        out_w = service.handle(client, {'op': 'welcome', 'conversation': conv, 'host': 'workbuddy'}, 'md', str(self.out_dir))
        w_path = Path(out_w['html_file'])
        self.assertTrue(w_path.name.startswith('欢迎使用筛电-'))
        self.assertEqual(out_w['welcome_file'], str(w_path))
        self.assertEqual(out_w['card_pushed'], False)

        out_l = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '查物流', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        l_path = Path(out_l['html_file'])
        self.assertTrue(l_path.name.startswith('物流-'))
        self.assertEqual(out_l['logistics_file'], str(l_path))
        self.assertNotEqual(l_path.parent, w_path.parent)
        state_l = live.read_state(self.state_dir, conv)
        self.assertEqual(state_l['cardMode'], 'multi')
        self.assertEqual(state_l['view'], 'standalone_commerce')
        self.assertEqual(state_l['payload']['kind'], 'logistics')
        self.assertEqual(state_l['payload']['raw_data']['order_sn'], 'FT20261227001')
        self.assertEqual(state_l['payload']['raw_data']['order_id'], 'FT20261227001')

        # Verify all mapping names match Branch B contract
        for view_name, expected_cn in (
            ('recommendations', '筛电推荐'),
            ('detail', '商品详情'),
            ('compare', '筛电对比'),
            ('analysis', '选购分析'),
            ('candidates', '确认商品'),
            ('welcome', '欢迎使用筛电'),
        ):
            self.assertEqual(service._multi_card_name({'view': view_name}), expected_cn)
        for kind_name, expected_cn in (
            ('cart', '购物车'),
            ('orders', '我的订单'),
            ('address', '收货地址'),
            ('checkout', '确认订单'),
            ('logistics', '物流'),
            ('after_sale', '售后'),
            ('customer_service', '联系客服'),
            ('auth', '登录筛电'),
        ):
            self.assertEqual(service._multi_card_name({'view': 'standalone_commerce', 'payload': {'kind': kind_name}}), expected_cn)

    def test_strict_cors_options_403_and_413_body_limit(self):
        conf, _ = live.reserve(self.state_dir, 'conv-sec')
        shop = MagicMock()
        shop.auth.status.return_value = {'signed': False, 'status': 'signed_out', 'member_tail': ''}
        shop.dispatch.return_value = {'ok': True, 'action': 'spu_detail', 'data': {'goods_id': '1'}, 'mcp_signed': False}
        desk = live.Desk(StubClient(self.state_dir), 'conv-sec', self.state_dir, shop=shop)
        _srv, active_conf = self._start_daemon(desk, conf, conversation='conv-sec')
        port, key = active_conf['port'], active_conf['key']

        # Allowed Origins: None (WorkBuddy stripped -> 'null'), 'null', 'file://', 'http://127.0.0.1:<port>'
        for origin in (None, 'null', 'file://', 'http://127.0.0.1:%d' % port):
            headers = {'Origin': origin} if origin is not None else {}
            req = urllib.request.Request('http://127.0.0.1:%d/%s/ping' % (port, key), headers=headers)
            with self.opener.open(req, timeout=2) as resp:
                self.assertEqual(resp.status, 200)
                acao = resp.headers.get('Access-Control-Allow-Origin')
                self.assertNotEqual(acao, '*')
                self.assertEqual(acao, 'null' if origin is None else origin)
                self.assertEqual(resp.headers.get('Vary'), 'Origin')

        # OPTIONS preflight allowed vs disallowed
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
        try:
            conn.request('OPTIONS', '/%s/api/spu_detail' % key, headers={'Origin': 'file://'})
            r_ok = conn.getresponse()
            r_ok.read()
            self.assertEqual(r_ok.status, 204)
            self.assertEqual(r_ok.getheader('Access-Control-Allow-Origin'), 'file://')
            self.assertEqual(r_ok.getheader('Vary'), 'Origin')

            conn.request('OPTIONS', '/%s/api/spu_detail' % key, headers={'Origin': 'https://evil.example'})
            r_bad = conn.getresponse()
            r_bad.read()
            self.assertEqual(r_bad.status, 403)
            self.assertIsNone(r_bad.getheader('Access-Control-Allow-Origin'))
        finally:
            conn.close()

        # Direct API dispatch works
        req = urllib.request.Request(
            'http://127.0.0.1:%d/%s/api/spu_detail' % (port, key),
            data=json.dumps({'goods_id': '1'}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'Origin': 'null'},
            method='POST',
        )
        with self.opener.open(req, timeout=2) as resp:
            out = json.load(resp)
            self.assertTrue(out['ok'])
            self.assertEqual(out['data'], {'goods_id': '1'})
        shop.dispatch.assert_called_once_with('spu_detail', {'goods_id': '1'}, 'conv-sec')

        # > 64KB body rejected with 413
        oversized = b'{"x":"' + (b'a' * (live.MAX_BODY + 10)) + b'"}'
        req_big = urllib.request.Request(
            'http://127.0.0.1:%d/%s/api/spu_detail' % (port, key),
            data=oversized,
            headers={'Content-Type': 'application/json', 'Origin': 'null'},
            method='POST',
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.opener.open(req_big, timeout=2)
        self.assertEqual(caught.exception.code, 413)

    def test_inline_study_candidate_returns_state_directly_without_sse_overwrite(self):
        client = StubClient(self.state_dir, sends=[_analysis_reply('珀莱雅红宝石面霜')])
        conv = 'conv-study'
        conf, _ = live.reserve(self.state_dir, conv)
        live.write_state(self.state_dir, conv, card_kit.build_single_card_state('candidates', {'items': []}, rev=1, live_base=live.base(conf)))
        desk = live.Desk(client, conv, self.state_dir)
        _srv, active_conf = self._start_daemon(desk, conf, conversation=conv)
        sse_q = desk.subscribe_sse()
        self.addCleanup(desk.unsubscribe_sse, sse_q)

        req = urllib.request.Request(
            live.base(active_conf) + 'api/study_candidate',
            data=json.dumps({'no': 1, 'title': '珀莱雅红宝石面霜'}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'Origin': 'null'},
            method='POST',
        )
        with self.opener.open(req, timeout=5) as resp:
            res = json.load(resp)
            self.assertTrue(res['ok'])
            self.assertTrue(res['data']['accepted'])
            state_out = res['data']['state']
            self.assertEqual(state_out['view'], 'analysis')
            self.assertEqual(state_out['cardMode'], 'multi')
            self.assertEqual(state_out['payload']['title'], '珀莱雅红宝石面霜')

        # Must NOT broadcast cross-card SSE state or overwrite unrelated stored state
        self.assertTrue(sse_q.empty())
        disk_state = live.read_state(self.state_dir, conv)
        self.assertEqual(disk_state['rev'], 1)
        self.assertEqual(disk_state['view'], 'candidates')

    def test_sse_cap_evicts_oldest_client(self):
        desk = live.Desk(StubClient(self.state_dir), 'conv-cap', self.state_dir)
        queues = [desk.subscribe_sse() for _ in range(live.MAX_SSE_CLIENTS + 1)]
        self.assertEqual(len(desk._sse_clients), live.MAX_SSE_CLIENTS)
        self.assertIsNone(queues[0].get_nowait())
        self.assertNotIn(queues[0], desk._sse_clients)

    def test_eaddrinuse_rebinds_ephemeral_port_and_updates_conf(self):
        conv = 'conv-eaddr'
        conf, _ = live.reserve(self.state_dir, conv)
        # Occupy the reserved port with a foreign non-HTTP socket
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            blocker.bind(('127.0.0.1', conf['port']))
            blocker.listen(1)
            desk = live.Desk(StubClient(self.state_dir), conv, self.state_dir)
            server, active_conf = live.bind_server(desk, conf, directory=self.state_dir, conversation=conv)
            self.assertIsNotNone(server)
            try:
                self.assertNotEqual(active_conf['port'], conf['port'])
                persisted = json.loads(live.conf_file(self.state_dir, conv).read_text('utf-8'))
                self.assertEqual(persisted['port'], active_conf['port'])
            finally:
                server.server_close()
        finally:
            blocker.close()

    def test_allow_reuse_address_windows_policy_and_sweep_stale(self):
        self.assertEqual(live.LocalHTTPServer.allow_reuse_address, os.name != 'nt')
        # Create an orphan stale live/*.json older than 3 hours
        stale = self.state_dir / 'live' / 'deadbeef000011112222333344445555.json'
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text(json.dumps({'port': 59999, 'key': 'a' * 24, 'started_at': time.time() - live.LONGEST - 60}), encoding='utf-8')
        removed = live.sweep_stale(self.state_dir)
        self.assertEqual(removed, 1)
        self.assertFalse(stale.exists())

    def test_live_contextvar_always_reset_even_on_error(self):
        self.assertIsNone(card_kit.LIVE.get())
        failing = StubClient(self.state_dir, sends=[ClientError('UPSTREAM_ERROR', 'boom')])
        with self.assertRaises(ClientError):
            service.handle(failing, {'op': 'send', 'conversation': 'conv-err', 'text': '面膜', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        self.assertIsNone(card_kit.LIVE.get())

    def test_live_hosts_vs_static_hosts_and_qoder_fragment_path(self):
        # All 4 live hosts activate interactive multi-card HTML + direct-MCP live_command
        for host in ('workbuddy', 'doubao', 'qianwen', 'qoder'):
            with self.subTest(live_host=host):
                client = StubClient(self.state_dir, sends=[_product_reply()])
                req = {'op': 'send', 'conversation': 'c-live-' + host, 'text': '推荐面膜', 'host': host}
                if host == 'qoder':
                    qoder_target = str(self.out_dir / 'visualizations' / 'products.html')
                    req['out_dirs'] = {'fragment_path': qoder_target}
                out = service.handle(client, req, 'md', str(self.out_dir))
                self.assertIn('live_command', out)
                self.assertEqual(out['card_pushed'], False)
                html_text = Path(out['html_file']).read_text('utf-8')
                self.assertIn('<script', html_text.lower())
                self.assertIn('"cardMode":"multi"', html_text)
                if host == 'qoder':
                    self.assertEqual(Path(out['html_file']).resolve(), Path(qoder_target).resolve())
                    self.assertEqual(out['fragment_file'], out['html_file'])

        # FILTALGO_NO_LIVE=1 falls back to zero-JS static on live hosts (incl. qoder fragment_path)
        with patch.dict(os.environ, {'FILTALGO_NO_LIVE': '1'}):
            qoder_static = str(self.out_dir / 'visualizations' / 'static.html')
            out_no_live = service.handle(
                StubClient(self.state_dir, sends=[_product_reply()]),
                {'op': 'send', 'conversation': 'c-nolive-qoder', 'text': '推荐面膜', 'host': 'qoder', 'out_dirs': {'fragment_path': qoder_static}},
                'md',
                str(self.out_dir),
            )
            self.assertNotIn('live_command', out_no_live)
            self.assertNotIn('card_pushed', out_no_live)
            self.assertNotIn('<script', Path(out_no_live['fragment_file']).read_text('utf-8').lower())

        # Non-live hosts remain strictly zero-JS static/Markdown with NO live_command
        for host in ('lingguang', 'today', 'default'):
            with self.subTest(static_host=host):
                client = StubClient(self.state_dir, sends=[_product_reply()])
                out = service.handle(client, {'op': 'send', 'conversation': 'c-' + host, 'text': '推荐面膜', 'host': host}, 'html', str(self.out_dir))
                self.assertNotIn('live_command', out)
                self.assertNotIn('card_pushed', out)
                if out.get('html_file') and str(out['html_file']).endswith('.html'):
                    self.assertNotIn('<script', Path(out['html_file']).read_text('utf-8').lower())

    def test_pre_normalizes_buyer_cashier_and_mobile_paths(self):
        client = StubClient(
            self.state_dir,
            sends=[{
                'ok': True,
                'status': 'completed',
                'answer': {
                    'value': {
                        'content': (
                            '[去付款](https://buyer.filtalgo.com/payment/cashier?paymentScene=TRADE&orderSn=T2026122701)\n'
                            '[购物车](https://buyer.filtalgo.com/cart)\n'
                            '[我的地址](https://buyer.filtalgo.com/user/home/orderCenter/myAddress)'
                        )
                    }
                },
            }],
            environment='pre',
            buyer_origin='https://pre-m.filtalgo.com',
        )
        out = service.handle(client, {'op': 'send', 'conversation': 'c-pre-norm', 'text': '看结算', 'host': 'doubao'}, 'md', str(self.out_dir))
        display = Path(out['display_file']).read_text('utf-8')
        self.assertIn('https://pre-m.filtalgo.com/pages/mine/payment/payOrder?trade_sn=T2026122701', display)
        self.assertIn('https://pre-m.filtalgo.com/pages/tabbar/cart', display)
        self.assertIn('https://pre-m.filtalgo.com/pages/mine/address/manager', display)
        self.assertNotIn('https://buyer.filtalgo.com/', display)

    def test_logout_clears_mcp_member_auth_files(self):
        auth = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin='https://service.filtalgo.com',
            gateway_origin='https://filtalgo.com',
            client_id='cli_45967998b39d33fef027f496f95fe021',
            transport=lambda *args: (200, b'{}'),
        )
        auth.member_store.write({
            'auth_origin': 'https://service.filtalgo.com',
            'gateway_origin': 'https://filtalgo.com',
            'client_id': 'cli_45967998b39d33fef027f496f95fe021',
            'access_token': 'at_123',
            'refresh_token': 'rt_123',
            'expires_at': time.time() + 600,
        })
        self.assertTrue((self.state_dir / 'member-auth.json').is_file())
        client = StubClient(self.state_dir)
        # Prevent network call during logout revoke by overriding transport via env-free local file removal check
        with patch.object(member_auth.MemberAuth, '_post_json', return_value={}):
            out = service.handle(client, {'op': 'logout', 'conversation': 'c-logout', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        self.assertTrue(out['ok'])
        self.assertEqual(client.logged_out, 1)
        self.assertFalse((self.state_dir / 'member-auth.json').exists())

    def test_daemon_stopped_between_turns_reemits_live_command(self):
        conv = 'conv-daemon-drop'
        client = StubClient(self.state_dir, sends=[
            _product_reply('首轮面膜', 49, '1001', '2001'),
            _product_reply('次轮精华', 89, '1002', '2002'),
        ])
        out1 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '推荐面膜', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        card1 = Path(out1['html_file'])
        self.assertTrue(card1.is_file())

        conf, _ = live.reserve(self.state_dir, conv)
        # Simulate daemon alive during _go_live() then crashing before write_outputs() checks live.running(conf)
        with patch.object(live, 'reserve', return_value=(conf, True)), \
                patch.object(live, 'running', return_value=False):
            out2 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '推荐精华', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        card2 = Path(out2['html_file'])
        self.assertNotEqual(card2, card1)
        self.assertEqual(out2['card_pushed'], False)
        self.assertEqual(out2['card_rev'], 2)
        self.assertIn('live_command', out2)
        self.assertIn('次轮精华', card2.read_text('utf-8'))
        self.assertIn('首轮面膜', card1.read_text('utf-8'))

    def test_turn2_a2a_auth_emits_independent_login_card_and_detail_state_skus(self):
        import p3_cards
        conv = 'conv-a2a-independent'
        auth_url = 'https://buyer.filtalgo.com/oauth/device?user_code=A2A9'
        expected_auth_url = 'https://m.filtalgo.com/pages/oauth/device?user_code=A2A9'
        client = StubClient(self.state_dir, sends=[
            _product_reply('保留的商品卡', 59, '1009', '2009'),
            {'ok': True, 'status': 'authorization_required', 'authorization_url': auth_url, 'message': '请完成授权'},
        ])
        out1 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '推荐面膜', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        card1 = Path(out1['html_file'])
        self.assertEqual(out1['card_rev'], 1)
        self.assertTrue(card1.name.startswith('筛电推荐-'))
        out2 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '看看购物车', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        card2 = Path(out2['html_file'])
        self.assertEqual(out2['card_rev'], 2)
        self.assertEqual(out2['card_pushed'], False)
        self.assertNotEqual(card2, card1)
        self.assertNotEqual(card2.parent, card1.parent)
        self.assertTrue(card2.name.startswith('登录筛电-'))
        self.assertEqual(out2['login_file'], str(card2))
        state2 = live.read_state(self.state_dir, conv)
        self.assertEqual(state2['cardMode'], 'multi')
        self.assertEqual(state2['view'], 'standalone_commerce')
        self.assertEqual(state2['payload']['kind'], 'auth')
        self.assertEqual(state2['a2aAuthUrl'], expected_auth_url)
        self.assertEqual(state2['payload']['url'], expected_auth_url)
        self.assertEqual(state2['payload']['raw_data']['a2a_auth_url'], expected_auth_url)
        # Turn 1 card remains untouched
        self.assertIn('保留的商品卡', card1.read_text('utf-8'))

        # Verify A2A authorization_required still emits dedicated 登录筛电 card with a2a_auth_url even when MCP is already signed in!
        auth_store = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin='https://service.filtalgo.com',
            gateway_origin='https://filtalgo.com',
            client_id='cli_45967998b39d33fef027f496f95fe021',
            transport=lambda *args: (200, b'{}'),
        )
        auth_store.member_store.write({
            'auth_origin': 'https://service.filtalgo.com',
            'gateway_origin': 'https://filtalgo.com',
            'client_id': 'cli_45967998b39d33fef027f496f95fe021',
            'access_token': 'at_signed',
            'refresh_token': 'rt_signed',
            'expires_at': time.time() + 600,
            'member_id': 'mem_9999',
        })
        conv_signed = 'conv-a2a-when-mcp-signed'
        client_signed = StubClient(self.state_dir, sends=[
            {'ok': True, 'status': 'authorization_required', 'authorization_url': auth_url, 'message': '请前往筛电完成授权'},
        ])
        out_s = service.handle(client_signed, {'op': 'send', 'conversation': conv_signed, 'text': '查看我的购物车', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        card_s = Path(out_s['html_file'])
        self.assertTrue(card_s.name.startswith('登录筛电-'))
        self.assertEqual(out_s['login_file'], str(card_s))
        state_s = live.read_state(self.state_dir, conv_signed)
        self.assertEqual(state_s['view'], 'standalone_commerce')
        self.assertEqual(state_s['payload']['kind'], 'auth')
        self.assertTrue(state_s['mcpSigned'])
        self.assertEqual(state_s['a2aAuthUrl'], expected_auth_url)
        self.assertEqual(state_s['payload']['url'], expected_auth_url)
        self.assertEqual(state_s['payload']['raw_data']['a2a_auth_url'], expected_auth_url)

        # Verify build_card_state('detail') preserves sku_id/spec/price/quantity and exposes specs
        det = p3_cards.build_card_state('detail', {
            'title': '测试精华',
            'goods_id': 'G1',
            'sku_id': 'S1',
            'price': '99',
            'skus': [
                {'sku_id': 'S1', 'spec': '30ml', 'price': '99', 'quantity': 12, 'current': True},
                {'sku_id': 'S2', 'spec': '50ml', 'price': '149', 'availability': 'out_of_stock'},
            ],
        })
        self.assertEqual(det['skus'], det['specs'])
        self.assertEqual(det['specs'][0]['sku_id'], 'S1')
        self.assertEqual(det['specs'][0]['spec'], '30ml')
        self.assertEqual(det['specs'][0]['price'], '99')
        self.assertEqual(det['specs'][0]['quantity'], 12)
        self.assertEqual(det['specs'][1]['sku_id'], 'S2')
        self.assertEqual(det['specs'][1]['quantity'], 0)
        self.assertTrue(det['specs'][1]['out'])

    def test_sse_emits_ready_event_on_rev_le_since_and_loopback_origins(self):
        conv = 'conv-ready-loopback'
        conf, _ = live.reserve(self.state_dir, conv)
        live.write_state(
            self.state_dir,
            conv,
            card_kit.build_single_card_state('welcome', {'title': 'hi'}, rev=1, live_base=live.base(conf)),
        )
        desk = live.Desk(StubClient(self.state_dir), conv, self.state_dir)
        _srv, active_conf = self._start_daemon(desk, conf, conversation=conv)
        port, key = active_conf['port'], active_conf['key']

        # (a) SSE on rev <= since MUST immediately emit named `event: ready`
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        try:
            conn.request('GET', '/%s/events?since=1' % key, headers={'Origin': 'http://127.0.0.1:39150'})
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.getheader('Access-Control-Allow-Origin'), 'http://127.0.0.1:39150')
            self.assertEqual(resp.getheader('Vary'), 'Origin')
            first_line = resp.fp.readline().decode('utf-8')
            second_line = resp.fp.readline().decode('utf-8')
            self.assertEqual(first_line.strip(), 'event: ready')
            self.assertTrue(second_line.startswith('data: '))
            ready_data = json.loads(second_line[6:])
            self.assertTrue(ready_data['ok'])
            self.assertEqual(ready_data['rev'], 1)
            self.assertIn('mcp_signed', ready_data)
            self.assertIn('a2a_signed', ready_data)
        finally:
            conn.close()

        # (b) Loopback origins on other ports / localhost allowed; external rejected with 403 and no CORS
        for ok_origin in ('http://127.0.0.1:39150', 'http://localhost:39150', 'http://localhost:%d' % port):
            req = urllib.request.Request('http://127.0.0.1:%d/%s/ping' % (port, key), headers={'Origin': ok_origin})
            with self.opener.open(req, timeout=2) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get('Access-Control-Allow-Origin'), ok_origin)
                self.assertNotEqual(r.headers.get('Access-Control-Allow-Origin'), '*')

        for bad_origin in ('https://evil.example', 'http://127.0.0.1.evil.example:8080', 'https://localhost:443'):
            req = urllib.request.Request('http://127.0.0.1:%d/%s/ping' % (port, key), headers={'Origin': bad_origin})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.opener.open(req, timeout=2)
            self.assertEqual(caught.exception.code, 403)
            self.assertIsNone(caught.exception.headers.get('Access-Control-Allow-Origin'))

    def test_turn2_cart_populates_chat_summary_and_standalone_commerce_items(self):
        conv = 'conv-cart-state'
        cart_reply = {
            'ok': True,
            'status': 'completed',
            'answer': {'value': {'content': '购物车里目前有 1 款商品。'}},
            'cart': {
                'status': 'current',
                'cart_url': 'https://m.filtalgo.com/pages/tabbar/cart',
                'items': [{
                    'sku_id': 'SKU-1',
                    'goods_id': 'G-1',
                    'title': '科薇嫚安肌舒润精华面膜',
                    'spec': '一盒装',
                    'price': 19.9,
                    'quantity': 2,
                    'checked': True,
                    'thumbnail': 'https://filtering-tech-product-data.oss-cn-beijing.aliyuncs.com/a.jpg',
                }],
            },
        }
        client = StubClient(
            self.state_dir,
            sends=[_product_reply('首轮商品', 29, '1001', '2001'), cart_reply],
            environment='pre',
            buyer_origin='https://pre-m.filtalgo.com',
        )
        out1 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '推荐面膜', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        out2 = service.handle(client, {'op': 'send', 'conversation': conv, 'text': '查看我的筛电购物车', 'host': 'workbuddy'}, 'md', str(self.out_dir))
        self.assertEqual(out2['card_rev'], 2)
        self.assertEqual(out2['card_pushed'], False)
        self.assertNotEqual(out2['html_file'], out1['html_file'])
        self.assertTrue(Path(out2['html_file']).name.startswith('购物车-'))
        state2 = live.read_state(self.state_dir, conv)
        self.assertEqual(state2['cardMode'], 'multi')
        self.assertEqual(state2['view'], 'standalone_commerce')
        self.assertTrue(state2['chatSummary'])
        self.assertIn('购物车', state2['chatSummary'])
        payload = state2['payload']
        self.assertEqual(payload['kind'], 'cart')
        self.assertIn('已选 1 款 / 2 件', payload['summary'])
        self.assertEqual(len(payload['items']), 1)
        self.assertEqual(payload['items'][0]['sku_id'], 'SKU-1')
        self.assertEqual(payload['items'][0]['quantity'], 2)
        self.assertEqual(payload['url'], 'https://pre-m.filtalgo.com/pages/tabbar/cart')
        self.assertEqual(payload['raw_data']['checked_qty'], 2)

    def test_sku_detail_deduplicates_matching_record_param(self):
        import shop_actions
        gw = MagicMock()

        def fake_call(tool, args, **kw):
            if tool == 'get_product_details':
                return {
                    'products': [{
                        'sku_id': 'S1',
                        'spu_id': 'G1',
                        'title': '科薇嫚面膜',
                        'price': 19.9,
                        'stock': 10,
                        'params': [
                            {'key': '功效', 'value': '保湿、舒缓'},
                            {'key': '备案/批准文号/注册证号', 'value': '粤G妆网备字2024188266'},
                        ],
                    }]
                }
            if tool == 'get_product_evidence':
                return {
                    'record_no': '粤G妆网备字2024188266',
                    'record_no_origin': 'EVIDENCE',
                    'items': [{'publisher': 'NMPA', 'summary': 'ok', 'public_url': 'https://hzpba.nmpa.gov.cn/x'}],
                }
            return {}

        gw.call_tool.side_effect = fake_call
        target = live._fallback_target(StubClient(self.state_dir))
        actions = shop_actions.ShopActions(target, self.state_dir, gateway=gw)
        res = actions.dispatch('sku_detail', {'sku_id': 'S1', 'goods_id': 'G1'}, 'conv-rec')
        self.assertTrue(res['ok'])
        data = res['data']
        self.assertEqual(data['record']['number'], '粤G妆网备字2024188266')
        keys = [p['name'] for p in data['params']]
        self.assertIn('功效', keys)
        self.assertNotIn('备案/批准文号/注册证号', keys)

    def test_live_multi_card_public_vs_private_posix_permissions(self):
        # Verify live single_mode writes public product cards (recommendations/welcome/etc.) as 0o644/0o755
        # while standalone_commerce (login/cart/checkout) and md/ files remain strictly 0o600/0o700.
        chmod_calls = []
        real_set_posix_mode = service._set_posix_mode

        def fake_chmod(path, mode):
            chmod_calls.append((Path(path), mode))
            real_set_posix_mode(path, mode)

        client_pub = StubClient(self.state_dir, sends=[_product_reply()])
        with patch.object(service, '_set_posix_mode', side_effect=fake_chmod):
            res_pub = service.handle(
                client_pub,
                {'op': 'send', 'conversation': 'conv-perm-pub', 'text': '推荐一款保湿面膜', 'host': 'workbuddy'},
                'md',
                str(self.out_dir),
            )
        card_path = Path(res_pub['html_file'])
        md_dir = Path(res_pub['display_file']).parent
        self.assertIn((card_path.parent, 0o755), chmod_calls)
        self.assertIn((md_dir, 0o700), chmod_calls)
        self.assertFalse(any(p == self.out_dir for p, _ in chmod_calls))
        pub_file_modes = [mode for p, mode in chmod_calls if p.name.startswith('.commerce-')]
        self.assertEqual(pub_file_modes[0], 0o644)  # public recommendations HTML card
        self.assertTrue(all(m == 0o600 for m in pub_file_modes[1:]))  # display/brief/answer

        # Private standalone_commerce auth card (login_file) stays 0o600 / 0o700.
        chmod_calls.clear()
        client_login = StubClient(self.state_dir, sends=[{
            'ok': True,
            'status': 'authorization_required',
            'authorization_url': 'https://pre-v3-gateway.filtalgo.com/oauth/authorize?grant=perm1',
            'message': '请前往筛电完成授权',
        }])
        with patch.object(service, '_set_posix_mode', side_effect=fake_chmod):
            res_login = service.handle(
                client_login,
                {'op': 'send', 'conversation': 'conv-perm-login', 'text': '看看购物车', 'host': 'workbuddy'},
                'md',
                str(self.out_dir),
            )
        login_path = Path(res_login['login_file'])
        self.assertIn((login_path.parent, 0o700), chmod_calls)
        login_file_modes = [mode for p, mode in chmod_calls if p.name.startswith('.commerce-')]
        self.assertTrue(login_file_modes and all(m == 0o600 for m in login_file_modes))

        # On real POSIX (Linux CI), assert actual filesystem stat bits too.
        if os.name != 'nt':
            client_real = StubClient(self.state_dir, sends=[_product_reply()])
            res_real = service.handle(
                client_real,
                {'op': 'send', 'conversation': 'conv-perm-real', 'text': '推荐一款保湿面膜', 'host': 'workbuddy'},
                'md',
                str(self.out_dir),
            )
            self.assertEqual(Path(res_real['html_file']).stat().st_mode & 0o777, 0o644)
            self.assertEqual(Path(res_real['html_file']).parent.stat().st_mode & 0o777, 0o755)
            self.assertEqual(Path(res_real['display_file']).stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(res_real['display_file']).parent.stat().st_mode & 0o777, 0o700)

    def test_workspace_out_dir_contains_only_html_while_md_routes_to_state_dir(self):
        import hashlib
        conv = 'conv-ws-out-dir'
        conv_hash = hashlib.sha256(conv.encode()).hexdigest()[:16]
        ws_cards = self.out_dir.parent / 'workspace' / 'filtmall-cards'
        ws_cards.mkdir(parents=True, exist_ok=True)
        chmod_calls = []
        real_set_posix_mode = service._set_posix_mode

        def fake_chmod(path, mode):
            chmod_calls.append((Path(path), mode))
            real_set_posix_mode(path, mode)

        client = StubClient(self.state_dir, sends=[_product_reply()])
        with patch.object(service, '_set_posix_mode', side_effect=fake_chmod):
            res = service.handle(
                client,
                {
                    'op': 'send',
                    'conversation': conv,
                    'text': '推荐一款保湿面膜',
                    'host': 'workbuddy',
                    'out_dir': str(ws_cards),
                },
                'md',
                str(self.out_dir),
            )

        # Workspace out_dir must contain ONLY .html card(s), zero .md helper artifacts.
        self.assertEqual(list(ws_cards.rglob('*.md')), [])
        html_files = list(ws_cards.rglob('*.html'))
        self.assertEqual(len(html_files), 1)
        self.assertEqual(Path(res['html_file']).resolve(), html_files[0].resolve())

        # display_file / brief_file / answer_file are routed privately inside state_dir/output/<conv_hash>/md.
        expected_md_dir = (self.state_dir / 'output' / conv_hash / 'md').resolve()
        for key in ('display_file', 'brief_file', 'answer_file'):
            p = Path(res[key])
            self.assertTrue(p.is_file(), key)
            self.assertEqual(p.parent.resolve(), expected_md_dir, key)
        self.assertIn((expected_md_dir, 0o700), [(p.resolve(), m) for p, m in chmod_calls])
        file_modes = [m for p, m in chmod_calls if p.name.startswith('.commerce-')]
        self.assertEqual(file_modes[0], 0o644)  # public HTML card in workspace
        self.assertEqual(file_modes[1:], [0o600, 0o600, 0o600])  # display, brief, answer
        if os.name != 'nt':
            self.assertEqual(html_files[0].stat().st_mode & 0o777, 0o644)
            self.assertEqual(expected_md_dir.stat().st_mode & 0o777, 0o700)
            for key in ('display_file', 'brief_file', 'answer_file'):
                self.assertEqual(Path(res[key]).stat().st_mode & 0o777, 0o600, key)

    def test_orders_snapshot_payload_is_clean_and_rich(self):
        conv = 'conv-orders-rich'
        orders_reply = {
            'ok': True,
            'status': 'completed',
            'answer': {'value': {'content': '已为你查到最近的订单记录。'}},
            'orders': [{
                'value': {
                    'orders': [
                        {
                            'order_sn': 'O2026122800001',
                            'status': 'CANCELLED',
                            'payable_amount': 39.9,
                            'created_at': '2026-12-27 09:15:22',
                            'store_name': '筛电自营',
                            'items': [{
                                'title': '已取消旧订单商品',
                                'quantity': 1,
                                'spec': '{"默认":"默认"}',
                                'thumbnail': 'https://img.alicdn.com/old.jpg',
                            }],
                        },
                        {
                            'order_sn': 'O2026122800002',
                            'status': 'UNPAID',
                            'payable_amount': 68.0,
                            'created_at': '2026-12-28 11:20:05',
                            'store_name': '科薇嫚官方旗舰店',
                            'payment_url': 'https://m.filtalgo.com/pages/mine/payment/payOrder?order_sn=O2026122800002',
                            'items': [
                                {
                                    'title': '科薇嫚玻尿酸保湿面膜',
                                    'quantity': 2,
                                    'spec': '{&quot;默认&quot;:&quot;默认&quot;}',
                                    'thumbnail': 'https://img.alicdn.com/mask.jpg',
                                },
                                {
                                    'title': '赠品小样',
                                    'quantity': 1,
                                    'spec': '{"规格":"15ml"}',
                                },
                            ],
                        },
                        {
                            'order_sn': 'O2026122800003',
                            'status': 'UNDELIVERED',
                            'payable_amount': 129.5,
                            'created_at': '2026-12-28 12:00:00',
                            'items': [{
                                'title': '三合一冲锋衣',
                                'quantity': 1,
                                'spec': '{"颜色":"曜石黑","尺码":"L"}',
                                'image': 'https://img.alicdn.com/jacket.jpg',
                            }],
                        },
                        {
                            'order_sn': 'O2026122800004',
                            'status': 'CANCELLED',
                            'payable_amount': 19.9,
                            'created_at': '2026-12-26 08:00:00',
                            'items': [{'title': '第四笔已取消', 'quantity': 1}],
                        },
                    ]
                }
            }],
        }
        client = StubClient(self.state_dir, sends=[orders_reply])
        res = service.handle(
            client,
            {'op': 'send', 'conversation': conv, 'text': '查看我的订单', 'host': 'workbuddy'},
            'md',
            str(self.out_dir),
        )
        self.assertTrue(res['ok'])
        state = live.read_state(self.state_dir, conv)
        self.assertEqual(state['view'], 'standalone_commerce')
        p = state['payload']
        self.assertEqual(p['kind'], 'orders')
        # Clean summary: never dumps raw truncated markdown or HTML-escaped JSON specs
        self.assertEqual(p['summary'], '共 4 笔订单 · 当前展示 3 笔')
        self.assertNotIn('&quot;', p['summary'])
        self.assertNotIn('##', p['summary'])
        # Active orders sorted before cancelled, capped to default limit 3
        items = p['items']
        self.assertEqual(len(items), 3)
        self.assertEqual([it['order_sn'] for it in items], ['O2026122800002', 'O2026122800003', 'O2026122800001'])
        first = items[0]
        self.assertEqual(first['raw_status'], 'UNPAID')
        self.assertEqual(first['status'], '待付款')
        self.assertEqual(first['amount'], '¥68.00')
        self.assertEqual(first['title'], '科薇嫚玻尿酸保湿面膜')
        self.assertEqual(first['item_count'], 2)
        self.assertEqual(first['quantity'], 3)
        self.assertEqual(first['image'], 'https://img.alicdn.com/mask.jpg')
        self.assertEqual(first['spec'], '')  # stripped {&quot;默认&quot;:&quot;默认&quot;}
        self.assertIn('order/detail?sn=O2026122800002', first['url'])
        self.assertIn('payOrder?order_sn=O2026122800002', first['payment_url'])
        second = items[1]
        self.assertEqual(second['status'], '待发货')
        self.assertEqual(second['spec'], '曜石黑 / L')
        self.assertEqual(second['payment_url'], '')
        third = items[2]
        self.assertEqual(third['raw_status'], 'CANCELLED')
        self.assertEqual(third['spec'], '')

    def test_a2a_buyer_device_url_rewritten_to_m_site_in_service_and_card_state(self):
        conv = 'conv-a2a-msite'
        raw_url = 'https://buyer.filtalgo.com/oauth/device?user_code=LIVE-8888'
        expected = 'https://m.filtalgo.com/pages/oauth/device?user_code=LIVE-8888'
        client = StubClient(self.state_dir, sends=[{
            'ok': True,
            'status': 'authorization_required',
            'authorization_url': raw_url,
            'message': '请前往筛电完成授权',
        }])
        res = service.handle(
            client,
            {'op': 'send', 'conversation': conv, 'text': '查看购物车', 'host': 'workbuddy'},
            'md',
            str(self.out_dir),
        )
        self.assertEqual(res['authorization_url'], expected)
        state = live.read_state(self.state_dir, conv)
        self.assertEqual(state['a2aAuthUrl'], expected)
        self.assertEqual(state['payload']['url'], expected)
        self.assertEqual(state['payload']['raw_data']['a2a_auth_url'], expected)

    def test_a2a_customer_service_snapshot_unifies_to_msite_and_writes_through_to_service_cache(self):
        import shop_actions
        conv = 'conv-cs-writethrough'
        cs_reply = {
            'ok': True,
            'status': 'completed',
            'answer': {'value': {'content': '已为你获取商家客服入口。'}},
            'customer_service_snapshots': [{
                'status': 'current',
                'query': {'scene': 'product', 'goods_id': 'G_CS1', 'sku_id': 'S_CS1', 'order_sn': 'O_CS1'},
                'entry': {
                    'scene': 'product',
                    'store_id': 'ST_CS1',
                    'store_name': '筛电自营旗舰店',
                    'default_channel': 'pc_web',
                    'channels': {
                        'pc_web': {'url': 'https://buyer.filtalgo.com/customer-service?userId=99&goodsId=G_CS1'},
                        'mobile_h5': {'url': 'https://m.filtalgo.com/pages/im/index?userId=99&goodsId=G_CS1'},
                    },
                },
            }],
        }
        client = StubClient(self.state_dir, sends=[cs_reply])
        res = service.handle(
            client,
            {'op': 'send', 'conversation': conv, 'text': '帮我联系商家客服', 'host': 'workbuddy'},
            'md',
            str(self.out_dir),
        )
        self.assertTrue(res['ok'])
        expected_h5 = 'https://m.filtalgo.com/pages/im/index?userId=99&goodsId=G_CS1'
        state = live.read_state(self.state_dir, conv)
        self.assertEqual(state['view'], 'standalone_commerce')
        self.assertEqual(state['payload']['kind'], 'customer_service')
        self.assertEqual(state['payload']['url'], expected_h5)

        # Verify A2A write-through populated ServiceCache so ShopActions hits 0ms cache on every entity key
        cache = shop_actions.ServiceCache(self.state_dir, 'https://filtalgo.com')
        for key in ('order|O_CS1', 'product|G_CS1|S_CS1', 'product|G_CS1', 'product|S_CS1', 'general|ST_CS1'):
            hit = cache.get(key)
            self.assertIsNotNone(hit, key)
            self.assertEqual(hit['url'], expected_h5, key)
            self.assertEqual(hit['source'], 'a2a', key)

        # Also verify pc_web-only buyer.filtalgo.com/customer-service gets normalized to m.filtalgo.com/pages/im/index
        conv2 = 'conv-cs-pc-only'
        cs_pc_only = {
            'ok': True,
            'status': 'completed',
            'answer': {'value': {'content': '客服入口'}},
            'customer_service_snapshots': [{
                'status': 'current',
                'query': {'scene': 'order', 'order_sn': 'O_CS2'},
                'entry': {
                    'scene': 'order',
                    'default_channel': 'pc_web',
                    'channels': {
                        'pc_web': {'url': 'https://buyer.filtalgo.com/customer-service?userId=77&orderSn=O_CS2'},
                    },
                },
            }],
        }
        client2 = StubClient(self.state_dir, sends=[cs_pc_only])
        service.handle(
            client2,
            {'op': 'send', 'conversation': conv2, 'text': '联系订单客服', 'host': 'workbuddy'},
            'md',
            str(self.out_dir),
        )
        expected_pc_rewritten = 'https://m.filtalgo.com/pages/im/index?userId=77&orderSn=O_CS2'
        state2 = live.read_state(self.state_dir, conv2)
        self.assertEqual(state2['payload']['url'], expected_pc_rewritten)
        self.assertEqual(cache.get('order|O_CS2')['url'], expected_pc_rewritten)


if __name__ == '__main__':
    unittest.main()
