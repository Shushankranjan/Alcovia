import http.client
import json
import threading
import tempfile
import unittest
from http.server import ThreadingHTTPServer
import server
from server import Handler
from service import Service


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.original_service = server.service
        server.service = Service(cls.temp.name + '/actions.jsonl')
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        server.service = cls.original_service
        cls.temp.cleanup()

    def request(self, method, path, body=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        conn.request(method, path, body=body)
        result = json.loads(conn.getresponse().read())
        conn.close()
        return result

    def test_endpoints(self):
        self.assertEqual(len(self.request('GET', '/tools')), 8)
        self.assertTrue(self.request('POST', '/reset')['ok'])
        self.assertEqual(self.request('POST', '/tools/list_students', '{')['error']['code'], 'invalid_request')
        unknown = self.request('POST', '/tools/missing', '{}')
        self.assertEqual(unknown['error']['code'], 'invalid_request')
        self.assertIn('list_students', unknown['error']['message'])

    def test_http_reset_restores_state_and_clears_log(self):
        request = {'caller_id': 'P014', 'role': 'parent', 'args': {'session_id': 'S005', 'new_datetime': '2026-12-28T17:30:00+05:30'}}
        self.assertTrue(self.request('POST', '/tools/reschedule_session', json.dumps(request))['ok'])
        self.assertTrue(server.service.log_path.read_text())
        self.assertTrue(self.request('POST', '/reset')['ok'])
        self.assertEqual(server.service.log_path.read_text(), '')
        request['args'] = {'student_id': 'ST014'}
        sessions = self.request('POST', '/tools/list_sessions', json.dumps(request))['data']['sessions']
        self.assertEqual(next(s for s in sessions if s['session_id'] == 'S005')['start'], '2026-12-29T16:30:00+05:30')

    def test_descriptions_explain_use_errors_and_confirmation(self):
        tools = self.request('GET', '/tools')
        for tool in tools:
            with self.subTest(tool=tool['name']):
                description = tool['description'].casefold()
                for phrase in ('use to', 'do not', 'pass ', 'return', 'forbidden', 'not_found', 'invalid_request', 'needs_clarification'):
                    self.assertIn(phrase, description)
                self.assertIn('ask the user', description)
                if tool['name'] in ('reschedule_session', 'escalate_to_coach', 'log_feedback'):
                    self.assertIn('confirm with the user first', description)
