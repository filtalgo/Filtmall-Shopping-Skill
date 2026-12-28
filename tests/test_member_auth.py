#!/usr/bin/env python3
"""Unit tests for scripts/member_auth.py (pure mocked transport, temp state_dir)."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import member_auth


FORBIDDEN_PUBLIC_KEYS = {'access_token', 'refresh_token', 'device_code', 'delegation_id'}


class MemberAuthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _assert_sanitized_dto(self, dto):
        self.assertIsInstance(dto, dict)
        self.assertFalse(FORBIDDEN_PUBLIC_KEYS & set(dto.keys()))
        serialized = json.dumps(dto, ensure_ascii=False)
        for secret in ('dev-secret-', 'atk-secret-', 'rtk-secret-'):
            self.assertNotIn(secret, serialized)

    def test_device_flow_start_poll_and_logout_direct_oauth2_paths(self):
        clock = [1000.0]
        requests = []
        poll_count = [0]

        def transport(url, body, headers, timeout):
            payload = json.loads(body.decode('utf-8'))
            requests.append((url, payload))
            if url.endswith('/oauth2/device_authorization'):
                return 200, json.dumps({
                    'device_code': 'dev-secret-001',
                    'user_code': 'ABCD-1234',
                    'expires_in': 300,
                    'interval': 5,
                }).encode('utf-8')
            if url.endswith('/oauth2/device/status'):
                poll_count[0] += 1
                if poll_count[0] == 1:
                    return 200, json.dumps({'status': 'PENDING', 'interval': 6}).encode('utf-8')
                return 200, json.dumps({'status': 'AUTHORIZED'}).encode('utf-8')
            if url.endswith('/oauth2/token'):
                return 200, json.dumps({
                    'access_token': 'atk-secret-1',
                    'refresh_token': 'rtk-secret-1',
                    'expires_in': 600,
                    'member_id': 'mem_99887766',
                    'scope': 'openid profile cart:read cart:write',
                }).encode('utf-8')
            if url.endswith('/oauth2/revoke'):
                return 200, json.dumps({'ok': True}).encode('utf-8')
            raise AssertionError('Unexpected URL: ' + url)

        auth = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin='https://pre-service.filtalgo.com',
            gateway_origin='https://pre-home.filtalgo.com',
            client_id='cli_test_1',
            buyer_mobile_origin='https://pre-m.filtalgo.com',
            buyer_pc_origin='https://pre-buyer.filtalgo.com',
            transport=transport,
            now=lambda: clock[0],
        )

        # Initial status: signed out
        st0 = auth.status()
        self._assert_sanitized_dto(st0)
        self.assertFalse(st0['signed'])
        self.assertEqual(st0['status'], 'signed_out')

        # Start device flow
        started = auth.start()
        self._assert_sanitized_dto(started)
        self.assertEqual(started['status'], 'pending')
        self.assertEqual(started['user_code'], 'ABCD-1234')
        self.assertEqual(started['verification_url'], 'https://pre-m.filtalgo.com/pages/oauth/device?user_code=ABCD-1234')
        self.assertEqual(started['pc_url'], 'https://pre-m.filtalgo.com/pages/oauth/device?user_code=ABCD-1234')
        self.assertEqual(requests[0][0], 'https://pre-service.filtalgo.com/oauth2/device_authorization')
        self.assertNotIn('/agent-auth/', requests[0][0])
        self.assertEqual(requests[0][1]['scope'], ' '.join(member_auth.DEFAULT_SCOPES))
        self.assertEqual(requests[0][1]['resource'], 'https://pre-home.filtalgo.com/gateway/mcp')

        # Poll 1: pending
        p1 = auth.poll()
        self._assert_sanitized_dto(p1)
        self.assertEqual(p1['status'], 'pending')
        self.assertEqual(p1['interval'], 6)

        # Poll 2: authorized -> token exchange
        p2 = auth.poll()
        self._assert_sanitized_dto(p2)
        self.assertTrue(p2['signed'])
        self.assertEqual(p2['status'], 'authorized')
        self.assertEqual(p2['member_tail'], '7766')
        self.assertTrue((self.state_dir / 'member-auth.json').is_file())
        self.assertFalse((self.state_dir / 'device-auth.json').exists())

        # Token & scopes available internally
        self.assertEqual(auth.access_token(), 'atk-secret-1')
        self.assertEqual(auth.granted_scopes(), {'openid', 'profile', 'cart:read', 'cart:write'})

        # Logout revokes and deletes files
        out = auth.logout()
        self._assert_sanitized_dto(out)
        self.assertFalse(out['signed'])
        self.assertEqual(out['status'], 'signed_out')
        self.assertFalse((self.state_dir / 'member-auth.json').exists())
        self.assertEqual(requests[-1][0], 'https://pre-service.filtalgo.com/oauth2/revoke')
        self.assertEqual(requests[-1][1]['token'], 'rtk-secret-1')

    def test_strict_triple_isolation(self):
        record = {
            'auth_origin': 'https://pre-service.filtalgo.com',
            'gateway_origin': 'https://pre-home.filtalgo.com',
            'client_id': 'cli_pre',
            'access_token': 'atk-pre',
            'refresh_token': 'rtk-pre',
            'expires_at': time.time() + 600,
            'member_id': 'mem_1234',
            'scope': 'openid cart:read',
        }
        (self.state_dir / 'member-auth.json').write_text(json.dumps(record), encoding='utf-8')

        # Exact match is signed in
        same = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin='https://pre-service.filtalgo.com',
            gateway_origin='https://pre-home.filtalgo.com',
            client_id='cli_pre',
        )
        self.assertTrue(same.status()['signed'])

        # Differing auth_origin, gateway_origin, or client_id -> all treated as signed out!
        for kwargs in (
            {'auth_origin': 'https://service.filtalgo.com', 'gateway_origin': 'https://pre-home.filtalgo.com', 'client_id': 'cli_pre'},
            {'auth_origin': 'https://pre-service.filtalgo.com', 'gateway_origin': 'https://filtalgo.com', 'client_id': 'cli_pre'},
            {'auth_origin': 'https://pre-service.filtalgo.com', 'gateway_origin': 'https://pre-home.filtalgo.com', 'client_id': 'cli_other'},
        ):
            isolated = member_auth.MemberAuth(state_dir=self.state_dir, **kwargs)
            self.assertFalse(isolated.status()['signed'])
            self.assertEqual(isolated.granted_scopes(), set())
            with self.assertRaises(member_auth.AuthError) as ctx:
                isolated.access_token()
            self.assertEqual(ctx.exception.code, 'AUTH_REQUIRED')

    def test_single_flight_refresh_on_concurrent_access(self):
        clock = [1000.0]
        refresh_calls = []

        def transport(url, body, headers, timeout):
            payload = json.loads(body.decode('utf-8'))
            refresh_calls.append(payload)
            time.sleep(0.05)
            return 200, json.dumps({
                'access_token': 'atk-rotated-2',
                'refresh_token': 'rtk-rotated-2',
                'expires_in': 600,
            }).encode('utf-8')

        auth = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin='https://pre-service.filtalgo.com',
            gateway_origin='https://pre-home.filtalgo.com',
            client_id='cli_pre',
            transport=transport,
            now=lambda: clock[0],
        )
        # Seed member within 60s expiry skew (expires_at = 1030 <= 1000 + 60)
        auth.member_store.write({
            'auth_origin': 'https://pre-service.filtalgo.com',
            'gateway_origin': 'https://pre-home.filtalgo.com',
            'client_id': 'cli_pre',
            'access_token': 'atk-stale-1',
            'refresh_token': 'rtk-stale-1',
            'expires_at': 1030.0,
            'member_id': 'mem_5555',
            'scope': 'openid cart:read',
        })

        results = []
        errors = []

        def worker():
            try:
                results.append(auth.access_token())
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(results, ['atk-rotated-2'] * 5)
        self.assertEqual(len(refresh_calls), 1)
        self.assertEqual(refresh_calls[0]['grant_type'], 'refresh_token')
        self.assertEqual(refresh_calls[0]['refresh_token'], 'rtk-stale-1')

        persisted = json.loads((self.state_dir / 'member-auth.json').read_text(encoding='utf-8'))
        self.assertEqual(persisted['refresh_token'], 'rtk-rotated-2')
        self.assertEqual(persisted['member_id'], 'mem_5555')
        self.assertEqual(persisted['scope'], 'openid cart:read')

    def test_any_4xx_on_refresh_clears_member_file_and_raises_auth_required(self):
        # Including AS custom {"code": 402, "message": "参数异常-refresh token 不存在"}
        for http_status, body_obj in (
            (400, {'code': 402, 'message': '参数异常-refresh token 不存在'}),
            (401, {'error': 'invalid_grant'}),
            (422, {'error': 'bad_refresh'}),
        ):
            def transport(url, body, headers, timeout):
                return http_status, json.dumps(body_obj, ensure_ascii=False).encode('utf-8')

            auth = member_auth.MemberAuth(
                state_dir=self.state_dir,
                auth_origin='https://pre-service.filtalgo.com',
                gateway_origin='https://pre-home.filtalgo.com',
                client_id='cli_pre',
                transport=transport,
                now=lambda: 2000.0,
            )
            auth.member_store.write({
                'auth_origin': 'https://pre-service.filtalgo.com',
                'gateway_origin': 'https://pre-home.filtalgo.com',
                'client_id': 'cli_pre',
                'access_token': 'atk-old',
                'refresh_token': 'rtk-rotated-elsewhere',
                'expires_at': 1999.0,
                'member_id': 'mem_1',
                'scope': 'openid',
            })
            with self.assertRaises(member_auth.AuthError) as ctx:
                auth.access_token()
            self.assertEqual(ctx.exception.code, 'AUTH_REQUIRED')
            self.assertFalse((self.state_dir / 'member-auth.json').exists())

    def test_5xx_on_refresh_keeps_member_file(self):
        auth = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin='https://pre-service.filtalgo.com',
            gateway_origin='https://pre-home.filtalgo.com',
            client_id='cli_pre',
            transport=lambda *a: (503, json.dumps({'error': 'server_error'}).encode('utf-8')),
            now=lambda: 2000.0,
        )
        auth.member_store.write({
            'auth_origin': 'https://pre-service.filtalgo.com',
            'gateway_origin': 'https://pre-home.filtalgo.com',
            'client_id': 'cli_pre',
            'access_token': 'atk-old',
            'refresh_token': 'rtk-valid',
            'expires_at': 1999.0,
            'member_id': 'mem_1',
            'scope': 'openid',
        })
        with self.assertRaises(member_auth.AuthError) as ctx:
            auth.access_token()
        self.assertEqual(ctx.exception.code, 'AUTH_UNAVAILABLE')
        self.assertTrue((self.state_dir / 'member-auth.json').exists())

    def test_cancel_clears_pending_device(self):
        auth = member_auth.MemberAuth(
            state_dir=self.state_dir,
            auth_origin='https://pre-service.filtalgo.com',
            gateway_origin='https://pre-home.filtalgo.com',
            client_id='cli_pre',
            transport=lambda *a: (200, json.dumps({
                'device_code': 'dev-secret-999',
                'user_code': 'ZXCV-5678',
                'expires_in': 300,
                'interval': 5,
            }).encode('utf-8')),
        )
        auth.start()
        self.assertTrue((self.state_dir / 'device-auth.json').exists())
        res = auth.cancel()
        self._assert_sanitized_dto(res)
        self.assertEqual(res['status'], 'cancelled')
        self.assertFalse((self.state_dir / 'device-auth.json').exists())


if __name__ == '__main__':
    unittest.main()
