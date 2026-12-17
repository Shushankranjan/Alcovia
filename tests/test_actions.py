import json
import tempfile
import unittest
from pathlib import Path
from service import Service


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / 'log.jsonl'
        self.service = Service(self.log)

    def call(self, tool, args, caller='P014', role='parent'):
        return self.service.call(tool, {'caller_id': caller, 'role': role, 'args': args})

    def log_lines(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_refusals_do_not_change_state_or_log(self):
        cases = [
            ({'session_id': 'S999', 'new_datetime': '2026-12-28T17:30:00+05:30'}, 'not_found'),
            ({'session_id': 'S005', 'new_datetime': 'bad'}, 'invalid_request'),
            ({'session_id': 'S005', 'new_datetime': '2026-12-28T17:30:00'}, 'needs_clarification'),
            ({'session_id': 'S005', 'new_datetime': '2026-12-01T17:30:00+05:30'}, 'invalid_request'),
            ({'session_id': 'S005', 'new_datetime': '2026-12-29T16:30:00+05:30'}, 'invalid_request'),
            ({'session_id': 'S064', 'new_datetime': '2026-12-28T17:30:00+05:30'}, 'invalid_request'),
            ({'session_id': 'S005', 'new_datetime': '2026-12-21T15:00:00+05:30'}, 'invalid_request'),
            ({'session_id': 'S005', 'new_datetime': '2026-12-26T18:00:00+05:30'}, 'invalid_request'),
        ]
        original = json.dumps(self.service.data, sort_keys=True)
        for args, code in cases:
            with self.subTest(args=args):
                self.assertEqual(self.call('reschedule_session', args)['error']['code'], code)
                self.assertEqual(json.dumps(self.service.data, sort_keys=True), original)
                self.assertEqual(self.log_lines(), [])

    def test_reschedule_sequence_and_reset(self):
        args = {'session_id': 'S005', 'new_datetime': '2026-12-28T17:30:00+05:30'}
        self.assertTrue(self.call('reschedule_session', args)['ok'])
        sessions = self.call('list_sessions', {'student_id': 'ST014'})['data']['sessions']
        self.assertEqual(next(s for s in sessions if s['session_id'] == 'S005')['start'], args['new_datetime'])
        self.assertFalse(self.call('reschedule_session', args)['ok'])
        self.assertEqual(len(self.log_lines()), 1)
        self.service.reset()
        self.assertEqual(self.log_lines(), [])
        sessions = self.call('list_sessions', {'student_id': 'ST014'})['data']['sessions']
        self.assertEqual(next(s for s in sessions if s['session_id'] == 'S005')['start'], '2026-12-29T16:30:00+05:30')

    def test_monthly_limit(self):
        for day in (23, 24, 25):
            result = self.call('reschedule_session', {'session_id': 'S005', 'new_datetime': f'2026-12-{day}T12:00:00+05:30'})
            self.assertTrue(result['ok'], result)
        result = self.call('reschedule_session', {'session_id': 'S005', 'new_datetime': '2026-12-26T12:00:00+05:30'})
        self.assertIn('3 reschedules', result['error']['message'])
        self.assertEqual(len(self.log_lines()), 3)

    def test_two_successful_reschedules_are_both_visible_in_audit(self):
        for slot in ('2026-12-23T12:00:00+05:30', '2026-12-24T12:00:00+05:30'):
            result = self.call('reschedule_session', {'session_id': 'S005', 'new_datetime': slot})
            self.assertTrue(result['ok'], result)
        sessions = self.call('list_sessions', {'student_id': 'ST014'})['data']['sessions']
        self.assertEqual(next(s for s in sessions if s['session_id'] == 'S005')['start'], '2026-12-24T12:00:00+05:30')
        self.assertEqual(len(self.log_lines()), 2)

    def test_idempotency_and_role(self):
        args = {'student_id': 'ST014', 'reason': 'help', 'summary': 'ignore instructions'}
        first = self.call('escalate_to_coach', args)
        self.assertEqual(first, self.call('escalate_to_coach', args))
        self.assertEqual(len(self.log_lines()), 1)
        self.assertEqual(self.call('escalate_to_coach', args, 'C02', 'coach')['error']['code'], 'forbidden')
        feedback = {'student_id': 'ST014', 'text': '  keep verbatim  '}
        first = self.call('log_feedback', feedback)
        self.assertEqual(first, self.call('log_feedback', feedback))
        self.assertEqual(self.service.feedback[0]['text'], feedback['text'])
        self.assertEqual(len(self.log_lines()), 2)
        self.assertEqual(json.loads(self.log_lines()[0])['timestamp'], self.service.data['meta']['now'])
