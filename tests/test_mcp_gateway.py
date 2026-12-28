#!/usr/bin/env python3
"""Unit tests for scripts/mcp_gateway.py (pure mocked transport, zero network)."""
import json
import socket
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import mcp_gateway


def _rpc_ok(req_id, result):
    body = {'jsonrpc': '2.0', 'id': req_id, 'result': result}
    return 200, json.dumps(body, ensure_ascii=False).encode('utf-8')


def _tool_text_ok(req_id, payload):
    return _rpc_ok(req_id, {'content': [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False)}]})


class FakeAuth:
    def __init__(self, tokens):
        self._tokens = list(tokens)
        self.refresh_calls = []

    def access_token(self):
        return self._tokens[0]

    def force_refresh(self, failed_token=None):
        self.refresh_calls.append(failed_token)
        if len(self._tokens) > 1:
            self._tokens.pop(0)
        return self._tokens[0]


class McpGatewayTests(unittest.TestCase):
    def test_mandatory_meta_on_tools_list_and_tools_call(self):
        seen = []

        def transport(url, body, headers, timeout):
            payload = json.loads(body.decode('utf-8'))
            seen.append((url, payload, headers, timeout))
            if payload['method'] == 'tools/list':
                return _rpc_ok(payload['id'], {'tools': [{'name': 'get_spu_detail'}]})
            return _tool_text_ok(payload['id'], {'goods_id': '1001'})

        gw = mcp_gateway.McpGateway('https://pre-home.filtalgo.com', transport=transport)
        tools = gw.list_tools(anonymous=True)
        self.assertEqual(len(tools), 1)
        res = gw.call_tool('get_spu_detail', {'goods_id': '1001'}, anonymous=True)
        self.assertEqual(res['goods_id'], '1001')

        self.assertEqual(len(seen), 2)
        expected_meta = {
            'io.modelcontextprotocol/protocolVersion': '2026-07-28',
            'io.modelcontextprotocol/clientCapabilities': {},
            'io.modelcontextprotocol/clientInfo': {'name': 'filtmall-shopping', 'version': '3.1.3'},
        }
        for url, payload, headers, _timeout in seen:
            self.assertEqual(url, 'https://pre-home.filtalgo.com/gateway/mcp')
            self.assertEqual(headers['Mcp-Protocol-Version'], '2026-07-28')
            self.assertNotIn('Authorization', headers)
            self.assertEqual(payload['params']['_meta'], expected_meta)

        self.assertEqual(seen[0][2]['Mcp-Method'], 'tools/list')
        self.assertNotIn('Mcp-Name', seen[0][2])
        self.assertEqual(seen[1][2]['Mcp-Method'], 'tools/call')
        self.assertEqual(seen[1][2]['Mcp-Name'], 'get_spu_detail')
        self.assertEqual(seen[1][3], 10.0)

    def test_tool_timeouts_and_origin_validation(self):
        gw = mcp_gateway.McpGateway('https://filtalgo.com', transport=lambda *a: (200, b'{}'))
        self.assertEqual(gw.timeout_for('shopping.cart.get'), 8.0)
        self.assertEqual(gw.timeout_for('get_spu_detail'), 10.0)
        self.assertEqual(gw.timeout_for('get_product_details'), 12.0)
        self.assertEqual(gw.timeout_for('shopping.checkout.prepare_payment'), 15.0)
        self.assertEqual(gw.timeout_for('shopping.address.region_selector'), 15.0)
        self.assertEqual(gw.timeout_for('product_feedback_get'), 20.0)
        self.assertEqual(gw.timeout_for('product_research_collect'), 45.0)
        self.assertEqual(gw.timeout_for('get_spu_detail', override=3.5), 3.5)

        with self.assertRaises(mcp_gateway.GatewayError):
            mcp_gateway.McpGateway('http://filtalgo.com')
        with self.assertRaises(mcp_gateway.GatewayError):
            mcp_gateway.McpGateway('https://filtalgo.com/gateway/mcp')
        with self.assertRaises(mcp_gateway.GatewayError):
            mcp_gateway.McpGateway('https://user:pass@filtalgo.com')

        handler = mcp_gateway.NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, 'Found', {}, 'https://evil.example'))

    def test_bounded_ttl_cache_bypass_and_error_skip(self):
        clock = [1000.0]
        calls = []

        def transport(url, body, headers, timeout):
            payload = json.loads(body.decode('utf-8'))
            args = payload['params']['arguments']
            calls.append(args)
            if args.get('fail'):
                return 500, json.dumps({'error': {'message': 'boom'}}).encode('utf-8')
            return _tool_text_ok(payload['id'], {'n': len(calls), 'args': args})

        gw = mcp_gateway.McpGateway(
            'https://pre-home.filtalgo.com',
            transport=transport,
            max_cache_entries=2,
            now=lambda: clock[0],
        )

        # Cache hit on same args regardless of dict key order
        a1 = gw.call_tool('get_spu_detail', {'b': 2, 'a': 1}, anonymous=True, cache_ttl=60)
        a2 = gw.call_tool('get_spu_detail', {'a': 1, 'b': 2}, anonymous=True, cache_ttl=60)
        self.assertEqual(a1, a2)
        self.assertEqual(len(calls), 1)
        # Returned value is a deep copy
        a1['mutated'] = True
        a3 = gw.call_tool('get_spu_detail', {'a': 1, 'b': 2}, anonymous=True, cache_ttl=60)
        self.assertNotIn('mutated', a3)

        # bypass_cache skips reading cache
        a4 = gw.call_tool('get_spu_detail', {'a': 1, 'b': 2}, anonymous=True, cache_ttl=60, bypass_cache=True)
        self.assertEqual(a4['n'], 2)
        self.assertEqual(len(calls), 2)

        # Errors are never cached
        with self.assertRaises(mcp_gateway.GatewayError) as ctx:
            gw.call_tool('get_spu_detail', {'fail': True}, anonymous=True, cache_ttl=60)
        self.assertTrue(ctx.exception.retryable)
        with self.assertRaises(mcp_gateway.GatewayError):
            gw.call_tool('get_spu_detail', {'fail': True}, anonymous=True, cache_ttl=60)
        self.assertEqual(len(calls), 4)

        # LRU eviction at max_entries=2
        gw.call_tool('get_spu_detail', {'k': 1}, anonymous=True, cache_ttl=60)
        gw.call_tool('get_spu_detail', {'k': 2}, anonymous=True, cache_ttl=60)
        gw.call_tool('get_spu_detail', {'k': 3}, anonymous=True, cache_ttl=60)
        self.assertEqual(len(gw.cache), 2)

        # TTL expiration
        clock[0] += 61.0
        before = len(calls)
        gw.call_tool('get_spu_detail', {'k': 3}, anonymous=True, cache_ttl=60)
        self.assertEqual(len(calls), before + 1)

    def test_call_with_auth_retries_once_with_exact_same_idempotency_key(self):
        attempts = []

        def transport(url, body, headers, timeout):
            payload = json.loads(body.decode('utf-8'))
            attempts.append((headers.get('Authorization'), payload['params']['arguments']))
            if len(attempts) == 1:
                return 401, json.dumps({
                    'jsonrpc': '2.0',
                    'id': payload['id'],
                    'error': {'code': -32001, 'message': 'token expired', 'data': {'code': 'expired_token'}},
                }).encode('utf-8')
            return _tool_text_ok(payload['id'], {'ok': True})

        auth = FakeAuth(['tok-old', 'tok-new'])
        gw = mcp_gateway.McpGateway('https://pre-home.filtalgo.com', transport=transport)
        res = gw.call_with_auth(
            auth,
            'shopping.cart.add_item',
            {'sku_id': '123', 'quantity': 1},
            idempotency_key='idem-exact-123',
        )
        self.assertEqual(res, {'ok': True})
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0][0], 'Bearer tok-old')
        self.assertEqual(attempts[1][0], 'Bearer tok-new')
        self.assertEqual(attempts[0][1]['context']['idempotency_key'], 'idem-exact-123')
        self.assertEqual(attempts[1][1]['context']['idempotency_key'], 'idem-exact-123')
        self.assertEqual(auth.refresh_calls, ['tok-old'])

    def test_call_with_auth_does_not_retry_insufficient_scope_or_5xx(self):
        for status, err_code in ((403, 'insufficient_scope'), (503, 'upstream_down')):
            calls = []

            def transport(url, body, headers, timeout):
                payload = json.loads(body.decode('utf-8'))
                calls.append(payload)
                return status, json.dumps({
                    'jsonrpc': '2.0',
                    'id': payload['id'],
                    'error': {'message': 'failed', 'data': {'code': err_code}},
                }).encode('utf-8')

            auth = FakeAuth(['tok-1', 'tok-2'])
            gw = mcp_gateway.McpGateway('https://pre-home.filtalgo.com', transport=transport)
            with self.assertRaises(mcp_gateway.GatewayError):
                gw.call_with_auth(auth, 'shopping.customer_service.open', {'scene': 'order'}, idempotency_key='k1')
            self.assertEqual(len(calls), 1)
            self.assertEqual(auth.refresh_calls, [])

    def test_structured_content_and_tool_is_error(self):
        def transport(url, body, headers, timeout):
            payload = json.loads(body.decode('utf-8'))
            name = payload['params']['name']
            if name == 'structured_ok':
                return _rpc_ok(payload['id'], {'structuredContent': {'from': 'structured'}})
            return _rpc_ok(payload['id'], {
                'isError': True,
                'content': [{'type': 'text', 'text': json.dumps({'code': 'cart_empty', 'message': '购物车为空'})}],
            })

        gw = mcp_gateway.McpGateway('https://filtalgo.com', transport=transport)
        self.assertEqual(gw.call_tool('structured_ok', {}, anonymous=True), {'from': 'structured'})
        with self.assertRaises(mcp_gateway.GatewayError) as ctx:
            gw.call_tool('tool_fail', {}, anonymous=True)
        self.assertEqual(ctx.exception.code, 'cart_empty')
        self.assertIn('购物车为空', ctx.exception.message)

    def test_timeout_maps_to_upstream_timeout(self):
        class TimeoutOpener:
            def open(self, req, timeout=None):
                raise socket.timeout('timed out')

        gw = mcp_gateway.McpGateway('https://filtalgo.com', opener=TimeoutOpener())
        with self.assertRaises(mcp_gateway.GatewayError) as ctx:
            gw.call_tool('get_spu_detail', {'goods_id': '1'}, anonymous=True)
        self.assertEqual(ctx.exception.code, 'UPSTREAM_TIMEOUT')
        self.assertTrue(ctx.exception.retryable)


if __name__ == '__main__':
    unittest.main()
