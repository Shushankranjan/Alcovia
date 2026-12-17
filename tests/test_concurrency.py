import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from service import Service


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / 'actions.jsonl'
        self.service = Service(self.log)

    def run_together(self, calls):
        barrier = threading.Barrier(len(calls))
        def invoke(call):
            barrier.wait()
            return call()
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            return list(pool.map(invoke, calls))

    def test_simultaneous_identical_escalations_create_one_task_and_log(self):
        request = {'caller_id': 'P009', 'role': 'parent', 'args': {'student_id': 'ST009', 'reason': 'help', 'summary': 'help needed'}}
        calls = [lambda: self.service.call('escalate_to_coach', request) for _ in range(8)]
        results = self.run_together(calls)
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(len(self.service.tasks), 1)
        self.assertEqual(len([json.loads(line) for line in self.log.read_text().splitlines()]), 1)

    def test_competing_reschedules_check_updated_state(self):
        requests = [
            {'caller_id': 'P014', 'role': 'parent', 'args': {'session_id': 'S005', 'new_datetime': '2026-12-28T12:00:00+05:30'}},
            {'caller_id': 'P003', 'role': 'parent', 'args': {'session_id': 'S024', 'new_datetime': '2026-12-28T12:00:00+05:30'}},
        ]
        results = self.run_together([lambda req=req: self.service.call('reschedule_session', req) for req in requests])
        self.assertEqual(sum(result['ok'] for result in results), 1)
        failure = next(result for result in results if not result['ok'])
        self.assertEqual(failure['error']['code'], 'invalid_request')
        self.assertIn('overlap', failure['error']['message'])
        self.assertEqual(len([json.loads(line) for line in self.log.read_text().splitlines()]), 1)
        self.assertEqual(len(self.service.history), 1)

    def test_distinct_concurrent_feedback_has_unique_ids_and_complete_log_lines(self):
        def action(n):
            return lambda: self.service.call('log_feedback', {'caller_id': 'P001', 'role': 'parent', 'args': {'student_id': 'ST001', 'text': f'feedback {n}'}})
        results = self.run_together([action(n) for n in range(12)])
        ids = {result['data']['feedback']['feedback_id'] for result in results}
        self.assertEqual(len(ids), 12)
        self.assertEqual({json.loads(line)['result_id'] for line in self.log.read_text().splitlines()}, ids)
        self.assertEqual(len(self.service.feedback), 12)
