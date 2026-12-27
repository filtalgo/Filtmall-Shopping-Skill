"""WorkBuddy single-card local daemon tests (direct MCP dispatch, Origin/Host/key security, command formatting)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_kit
import cards
import live
import service
from client import Store

URL = 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=2109570311758385153&skuId=2109570312014237698'
LINK = 'https://m.filtalgo.com/pages/oauth/device?user_code=X'
NEED = {'ok': True, 'status': 'authorization_required', 'authorization_url': LINK}


def cart(sku='2109570312014237698'):
    return {
        'ok': True,
        'status': 'completed',
        'cart': {
            'status': 'current',
            'items': [{'sku_id': sku, 'title': '通勤包', 'price': 228.0, 'quantity': 1, 'checked': True}],
        },
    }


class Fake:
    """Test double implementing minimal Client interface (also imported by test_card_voices)."""

    def __init__(self, folder, sends=(), resumes=(), value=None):
        self.store = Store(folder)
        self.sends = list(sends)
        self.resumes = list(resumes)
        self.value = value or {}
        self.said = []
        self.cleared = 0

    def _next(self, queue):
        got = queue.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    def conversation(self, key):
        return dict(self.value)

    def send(self, key, text, *rest):
        self.said.append(text)
        return self._next(self.sends)

    def resume(self, key, timeout=0):
        return self._next(self.resumes) if self.resumes else dict(NEED)

    def complete_authorization(self, key, deadline=None):
        if not self.resumes:
            return NEED
        return self.resumes.pop(0) if self.resumes[0] is NEED else None

    def reset_authorization(self, key):
        self.cleared += 1
        return {'ok': True, 'status': 'authorization_reset'}

    def logout(self, key):
        return {'ok': True, 'status': 'logged_out'}


class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(card_kit.LIVE.set, None)
        self.folder = tmp.name

    def _start_server(self, desk, conf):
        ready = threading.Event()
        holder = {}

        def on_ready(server, active_conf):
            holder['server'] = server
            holder['conf'] = active_conf
            ready.set()

        t = threading.Thread(
            target=live.serve,
            args=(desk, conf),
            kwargs={'directory': Path(self.folder), 'conversation': 'c', 'idle': 30.0, 'longest': 60.0, 'on_ready': on_ready},
            daemon=True,
        )
        t.start()
        self.assertTrue(ready.wait(5), 'live daemon failed to bind')
        def _stop():
            desk.close_all_sse()
            if holder.get('server'):
                holder['server'].shutdown()
            t.join(timeout=3)
        self.addCleanup(_stop)
        return holder['server'], holder['conf']

    def test_only_this_page_gets_in_and_no_wildcard_cors(self):
        conf, on = live.reserve(Path(self.folder), 'c')
        self.assertFalse(on)
        desk = live.Desk(Fake(self.folder), 'c', self.folder)
        _srv, active_conf = self._start_server(desk, conf)
        self.assertEqual(live.reserve(Path(self.folder), 'c')[1], True)

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def ask(path, method='GET', body=None, **head):
            req = urllib.request.Request(
                'http://127.0.0.1:%d/%s' % (active_conf['port'], path),
                data=body,
                headers=head,
                method=method,
            )
            return opener.open(req, timeout=2)

        with ask(active_conf['key'] + '/ping', Origin='null') as resp:
            self.assertEqual(resp.headers.get('Access-Control-Allow-Origin'), 'null')
            self.assertEqual(resp.headers.get('Vary'), 'Origin')
            self.assertNotEqual(resp.headers.get('Access-Control-Allow-Origin'), '*')
            self.assertTrue(json.load(resp)['ok'])

        for path, head in (
            (active_conf['key'] + '/ping', {'Origin': 'https://evil.test'}),
            (active_conf['key'] + '/ping', {'Host': 'evil.test'}),
            ('x' * 32 + '/ping', {'Origin': 'null'}),
        ):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                ask(path, **head)
            self.assertEqual(caught.exception.code, 403)
            self.assertIsNone(caught.exception.headers.get('Access-Control-Allow-Origin'))

    def test_stripped_origin_cors_fallback_for_workbuddy(self):
        import http.client
        conf, _ = live.reserve(Path(self.folder), 'c-wb-cors')
        desk = live.Desk(Fake(self.folder), 'c-wb-cors', self.folder)
        _srv, active_conf = self._start_server(desk, conf)
        port, key = active_conf['port'], active_conf['key']

        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        try:
            # (a) Stripped Origin + no Referer -> Access-Control-Allow-Origin: null on GET/POST/OPTIONS/SSE
            for method, path, body in (
                ('GET', '/%s/ping' % key, None),
                ('POST', '/%s/api/auth_status' % key, b'{}'),
                ('OPTIONS', '/%s/api/auth_status' % key, None),
            ):
                headers = {'Content-Type': 'application/json'} if body is not None else {}
                conn.request(method, path, body=body, headers=headers)
                resp = conn.getresponse()
                resp.read()
                self.assertIn(resp.status, (200, 204))
                self.assertEqual(resp.getheader('Access-Control-Allow-Origin'), 'null')
                self.assertEqual(resp.getheader('Vary'), 'Origin')
                self.assertNotEqual(resp.getheader('Access-Control-Allow-Origin'), '*')

            # SSE /events with stripped Origin + no Referer -> Access-Control-Allow-Origin: null
            sse_conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
            try:
                sse_conn.request('GET', '/%s/events?since=0' % key)
                sse_resp = sse_conn.getresponse()
                self.assertEqual(sse_resp.status, 200)
                self.assertEqual(sse_resp.getheader('Access-Control-Allow-Origin'), 'null')
                self.assertEqual(sse_resp.getheader('Vary'), 'Origin')
                first = sse_resp.fp.readline().decode('utf-8')
                self.assertEqual(first.strip(), 'event: ready')
            finally:
                sse_conn.close()

            # (b) Stripped Origin + loopback Referer -> echoes loopback origin
            for method, path, body in (
                ('GET', '/%s/ping' % key, None),
                ('OPTIONS', '/%s/api/auth_status' % key, None),
            ):
                conn.request(method, path, body=body, headers={'Referer': 'http://127.0.0.1:51280/static-html/x.html'})
                resp = conn.getresponse()
                resp.read()
                self.assertIn(resp.status, (200, 204))
                self.assertEqual(resp.getheader('Access-Control-Allow-Origin'), 'http://127.0.0.1:51280')
                self.assertEqual(resp.getheader('Vary'), 'Origin')

            # External Referer with stripped Origin NEVER echoed -> falls back to 'null'
            conn.request('GET', '/%s/ping' % key, headers={'Referer': 'https://evil.example/page'})
            resp_ext_ref = conn.getresponse()
            resp_ext_ref.read()
            self.assertEqual(resp_ext_ref.status, 200)
            self.assertEqual(resp_ext_ref.getheader('Access-Control-Allow-Origin'), 'null')

            # (c) Explicit external Origin -> 403 with ZERO Access-Control-Allow-Origin
            conn.request('GET', '/%s/ping' % key, headers={'Origin': 'https://evil.example'})
            resp_evil = conn.getresponse()
            resp_evil.read()
            self.assertEqual(resp_evil.status, 403)
            self.assertIsNone(resp_evil.getheader('Access-Control-Allow-Origin'))
        finally:
            conn.close()

    def test_buttons_and_script_only_where_they_work(self):
        card = [{'title': '通勤包', 'price': '228', 'rank': 1, 'url': URL, 'reason': '能放电脑'}]
        self.assertNotIn('data-act', cards.render_widget(card, {}, 'auto'))
        token = card_kit.LIVE.set({'signed': False})
        try:
            page = cards.render_widget(card, {}, 'auto')
            for word in ('data-act="add"', 'data-act="login"', 'data-act="cart"', '查看商品'):
                self.assertIn(word, page)
        finally:
            card_kit.LIVE.reset(token)

    def test_command_only_for_live_hosts_and_platform_quoting(self):
        for host, fmt, expected in (
            ('workbuddy', 'html', True),
            ('doubao', 'html', True),
            ('qianwen', 'html', True),
            ('qoder', 'widget', True),
            ('lingguang', 'md', False),
            ('today', 'md', False),
            ('default', 'html', False),
        ):
            with self.subTest(host=host):
                out = service.handle(
                    Fake(self.folder, sends=[cart()]),
                    {'op': 'send', 'conversation': 'talk ' + host, 'text': '购物车', 'host': host},
                    fmt,
                    self.folder,
                )
                self.assertEqual('live_command' in out, expected)
                html_text = Path(out['cart_file']).read_text('utf8')
                self.assertEqual('<script' in html_text, expected)
                if expected:
                    card_p = Path(out['html_file'])
                    self.assertTrue(card_p.name.startswith('购物车-'))
                    self.assertTrue(card_p.name.endswith('.html'))
                    self.assertEqual(card_p.parent.parent.name, 'turns')
                    self.assertEqual(out['card_pushed'], False)
                    self.assertEqual(out['card_rev'], 1)
                    if host == 'qoder':
                        self.assertEqual(out.get('fragment_file'), out['html_file'])
                else:
                    self.assertNotIn('card_pushed', out)
        cmd = live.command('talk workbuddy')
        if os.name == 'nt':
            self.assertIn('"talk workbuddy"', cmd)
        else:
            self.assertIn("'talk workbuddy'", cmd)
        self.assertIn('live.py', cmd)


if __name__ == '__main__':
    unittest.main()
