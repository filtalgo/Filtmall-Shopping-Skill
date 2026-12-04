"""环境解析契约：默认生产，非生产目标只能由宿主成对注入。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SKILL = Path(__file__).resolve().parents[1]
SERVICE = SKILL / 'scripts'
sys.path.insert(0, str(SERVICE))
import service  # noqa: E402


PRE_ENV = {
    'FILTALGO_ENVIRONMENT': 'pre',
    'FILTALGO_CONTROL_URL': 'https://control.example',
    'FILTALGO_AGENT_ID': 'pre-agent',
}


def clean_env(**overrides):
    env = {key: value for key, value in os.environ.items() if not key.startswith('FILTALGO_')}
    env.update(overrides)
    return env


def run_service(payload, extra=(), **overrides):
    with tempfile.TemporaryDirectory() as state:
        return subprocess.run(
            [sys.executable, '-X', 'utf8', '-B', str(SKILL / 'scripts/service.py'),
             '--once', '--state-dir', state, '--heartbeat', str(Path(state) / 'heartbeat.json'), *extra],
            input=json.dumps(payload) + '\n', text=True, capture_output=True, encoding='utf8',
            cwd=str(SKILL), env=clean_env(**overrides), timeout=20,
        )


class EnvironmentProcessTests(unittest.TestCase):
    def error(self, process):
        lines = [line for line in process.stderr.splitlines() if line.strip()]
        self.assertTrue(lines, process.stderr)
        return json.loads(lines[-1])['error']

    def test_default_environment_is_production(self):
        process = run_service({'op': 'ping'})
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout)['environment'], 'prod')

    def test_pre_environment_requires_both_target_variables(self):
        process = run_service({'op': 'ping'}, FILTALGO_ENVIRONMENT='pre')
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(process.stdout, '')
        self.assertEqual(self.error(process)['code'], 'TARGET_REQUIRED')

    def test_pre_environment_uses_injected_target(self):
        process = run_service({'op': 'ping'}, **PRE_ENV)
        self.assertEqual(process.returncode, 0, process.stderr)
        payload = json.loads(process.stdout)
        self.assertEqual(payload['environment'], 'pre')

    def test_unknown_environment_is_rejected_instead_of_falling_back(self):
        process = run_service({'op': 'ping'}, FILTALGO_ENVIRONMENT='staging',
                              FILTALGO_CONTROL_URL='https://control.example', FILTALGO_AGENT_ID='pre-agent')
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.error(process)['code'], 'ENVIRONMENT_INVALID')

    def test_production_rejects_target_overrides(self):
        process = run_service({'op': 'ping'}, FILTALGO_CONTROL_URL='https://control.example',
                              FILTALGO_AGENT_ID='pre-agent')
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.error(process)['code'], 'ENVIRONMENT_CONFLICT')

    def test_pre_environment_rejects_production_target(self):
        process = run_service({'op': 'ping'}, FILTALGO_ENVIRONMENT='pre',
                              FILTALGO_CONTROL_URL='https://platform.filtalgo.com',
                              FILTALGO_AGENT_ID='filtmall-shopping-skill')
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.error(process)['code'], 'ENVIRONMENT_CONFLICT')

    def test_pre_environment_rejects_invalid_target_values(self):
        for control_url, agent_id in (
                ('http://control.example', 'pre-agent'),
                ('https://control.example/path', 'pre-agent'),
                ('https://user@control.example', 'pre-agent'),
                ('https://control.example?x=1', 'pre-agent'),
                ('https://control.example', 'pre agent')):
            with self.subTest(control_url=control_url, agent_id=agent_id):
                process = run_service({'op': 'ping'}, FILTALGO_ENVIRONMENT='pre',
                                      FILTALGO_CONTROL_URL=control_url, FILTALGO_AGENT_ID=agent_id)
                self.assertNotEqual(process.returncode, 0)
                self.assertEqual(self.error(process)['code'], 'TARGET_INVALID')

    def test_invalid_buyer_origin_is_rejected_without_falling_back(self):
        process = run_service({'op': 'ping'}, FILTALGO_ENVIRONMENT='pre',
                              FILTALGO_CONTROL_URL='https://control.example',
                              FILTALGO_AGENT_ID='pre-agent',
                              FILTALGO_BUYER_MOBILE_ORIGIN='https://m.filtalgo.com.evil.example')
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.error(process)['code'], 'BUYER_ORIGIN_INVALID')

    def test_buyer_origin_must_match_active_environment(self):
        process = run_service({'op': 'ping'}, FILTALGO_BUYER_MOBILE_ORIGIN='https://m.filtalgo.com', **PRE_ENV)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.error(process)['code'], 'ENVIRONMENT_CONFLICT')

    def test_command_line_target_must_match_active_environment(self):
        process = run_service({'op': 'ping'}, extra=('--control-url', 'https://other.example',
                                                     '--agent-id', 'pre-agent'), **PRE_ENV)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.error(process)['code'], 'ENVIRONMENT_CONFLICT')

        matching = run_service({'op': 'ping'}, extra=('--control-url', 'https://control.example',
                                                      '--agent-id', 'pre-agent'), **PRE_ENV)
        self.assertEqual(matching.returncode, 0, matching.stderr)


class EnvironmentHandleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def api(self, environment):
        api = Mock()
        api.environment = environment
        api.buyer_mobile_origin = ('https://pre-m.filtalgo.com' if environment == 'pre'
                                   else 'https://m.filtalgo.com')
        api.send.return_value = {'ok': True, 'status': 'completed',
                                 'answer': {'value': {'content': '商品 A · ¥99'}}}
        return api

    def request(self):
        return {'op': 'send', 'conversation': 'c', 'text': '查询', 'out_dir': self.temp.name}

    def test_pre_environment_skips_markdown_link_resolution(self):
        with patch.object(service.link_response, 'finalize_payload') as finalize:
            payload = service.handle(self.api('pre'), self.request(), 'md')
        finalize.assert_not_called()
        self.assertEqual(payload['status'], 'completed')

    def test_production_environment_keeps_link_resolution(self):
        with patch.object(service.link_response, 'finalize_payload') as finalize:
            service.handle(self.api('prod'), self.request(), 'md')
        finalize.assert_called_once()

    def test_pre_environment_normalizes_production_product_links(self):
        api = self.api('pre')
        link = 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=1&skuId=2'
        api.send.return_value = {'ok': True, 'status': 'completed',
                                 'answer': {'value': {'content': 'Final Answer:\n[打开商品页](%s)' % link}}}
        payload = service.handle(api, self.request(), 'md')
        display = Path(payload['display_file']).read_text('utf8')
        self.assertIn('https://pre-m.filtalgo.com/pages/goods/product/detail', display)
        self.assertNotIn('https://m.filtalgo.com/pages/goods/', display)

    def test_production_environment_keeps_production_product_links(self):
        api = self.api('prod')
        link = 'https://m.filtalgo.com/pages/goods/product/detail?goodsId=1&skuId=2'
        api.send.return_value = {'ok': True, 'status': 'completed',
                                 'answer': {'value': {'content': 'Final Answer:\n[打开商品页](%s)' % link}}}
        with patch.object(service.link_response, 'finalize_payload'):
            payload = service.handle(api, self.request(), 'md')
        display = Path(payload['display_file']).read_text('utf8')
        self.assertIn('https://m.filtalgo.com/pages/goods/', display)

    def test_pre_environment_skips_production_update_check(self):
        checker = Mock()
        checker.check.return_value = {'status': 'available', 'notify': True}
        service.handle(self.api('pre'), self.request(), 'md', update_checker=checker)
        checker.check.assert_not_called()

    def test_production_environment_checks_updates(self):
        checker = Mock()
        checker.check.return_value = {'status': 'available', 'notify': True}
        service.handle(self.api('prod'), self.request(), 'md', update_checker=checker)
        checker.check.assert_called_once()

    def test_call_log_records_environment(self):
        client = SimpleNamespace(store=SimpleNamespace(directory=self.temp.name), environment='pre')
        service.record_call(client, {'status': 'completed'}, 'today', 'request', 'md')
        records = [json.loads(line) for line in Path(self.temp.name, 'calls.jsonl').read_text('utf8').splitlines()]
        self.assertEqual(records[0]['environment'], 'pre')


if __name__ == '__main__':
    unittest.main()
