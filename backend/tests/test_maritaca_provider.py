import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm.maritaca_provider import MaritacaProvider
from llm.router import get_llm, get_model_identifier, get_provider_name


class MaritacaTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'MARITACA_API_KEY': 'test-key', 'MARITACA_MODEL': 'sabia-4',
                                     'MARITACA_BASE_URL': 'https://chat.maritaca.ai/api'})
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def response(status=200, content='SELECT 1', finish='stop'):
        return Mock(status_code=status, json=Mock(return_value={
            'choices': [{'message': {'content': content}, 'finish_reason': finish}],
            'model': 'sabia-4', 'usage': {'total_tokens': 10}}))

    def test_router_uses_api_without_ollama_fallback(self):
        for name in ['sabia', 'sabia-4', 'sabiazinho-4', 'sabia-4-2026-01-06']:
            self.assertIsInstance(get_llm(name), MaritacaProvider)
        self.assertEqual(get_model_identifier('sabia'), 'sabia-4')
        self.assertEqual(get_provider_name('qwen2.5-coder:7b'), 'ollama')

    def test_missing_key_fails_before_network(self):
        with patch.dict(os.environ, {'MARITACA_API_KEY': ''}), patch('llm.maritaca_provider.requests.post') as post:
            with self.assertRaisesRegex(ValueError, 'MARITACA_API_KEY'):
                get_llm('sabia')
            post.assert_not_called()

    def test_payload_and_diagnostics(self):
        with patch('llm.maritaca_provider.requests.post', return_value=self.response()) as post, patch('llm.maritaca_provider.record') as record:
            result = get_llm('sabia').generate('pergunta', temperature=0, num_predict=500, timeout_s=60)
        self.assertEqual(result, 'SELECT 1')
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs['json']['max_tokens'], 500)
        self.assertEqual(kwargs['json']['temperature'], 0)
        self.assertEqual(kwargs['timeout'], 60)
        self.assertFalse(kwargs['allow_redirects'])
        self.assertNotIn('test-key', str(record.call_args))

    def test_json_mode_uses_instruction(self):
        with patch('llm.maritaca_provider.requests.post', return_value=self.response(content='{}')) as post:
            self.assertEqual(get_llm('sabia').generate('dados', response_format='json'), '{}')
        self.assertEqual(post.call_args.kwargs['json']['messages'][0]['role'], 'system')

    def test_auth_error_is_not_retried_and_does_not_leak_body(self):
        with patch('llm.maritaca_provider.requests.post', return_value=self.response(status=401)) as post:
            with self.assertRaisesRegex(RuntimeError, 'HTTP 401'):
                get_llm('sabia').generate('dados', max_retries=3)
            self.assertEqual(post.call_count, 1)

    def test_rate_limit_retry_is_bounded(self):
        with patch('llm.maritaca_provider.requests.post', side_effect=[self.response(status=429), self.response()]) as post, patch('llm.maritaca_provider.time.sleep'):
            self.assertEqual(get_llm('sabia').generate('dados', max_retries=2), 'SELECT 1')
            self.assertEqual(post.call_count, 2)

    def test_timeout_does_not_expose_exception_details(self):
        with patch('llm.maritaca_provider.requests.post', side_effect=requests.Timeout('secret-test-key')):
            with self.assertRaises(RuntimeError) as error:
                get_llm('sabia').generate('dados')
            self.assertNotIn('secret-test-key', str(error.exception))

    def test_truncated_and_empty_outputs_are_rejected(self):
        for response in [self.response(finish='length'), self.response(content=None)]:
            with patch('llm.maritaca_provider.requests.post', return_value=response):
                with self.assertRaises(RuntimeError):
                    get_llm('sabia').generate('dados')

    def test_available_models_checks_api_without_generation(self):
        response = Mock(status_code=200, json=Mock(return_value={'data': [{'id': 'sabia-4'}]}))
        with patch('llm.maritaca_provider.requests.get', return_value=response) as get, patch('llm.maritaca_provider.requests.post') as post:
            self.assertTrue(get_llm('sabia').check_available()['ready'])
            self.assertTrue(get.call_args.args[0].endswith('/models'))
            post.assert_not_called()


if __name__ == '__main__':
    unittest.main()
