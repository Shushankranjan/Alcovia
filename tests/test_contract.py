import json
import unittest
from pathlib import Path
from service import Service


class ContractTests(unittest.TestCase):
    def test_samples(self):
        samples = json.loads((Path(__file__).resolve().parent.parent / 'data/sample_calls.json').read_text())
        for sample in samples:
            with self.subTest(tool=sample['tool']):
                actual = Service(log_path=None).call(sample['tool'], sample['request'])
                self.assertEqual(actual, sample['response'])

    def test_quirks_and_faq_visibility(self):
        service = Service(log_path=None)
        def call(tool, caller, role, args):
            return service.call(tool, {'caller_id': caller, 'role': role, 'args': args})
        progress = call('get_progress', 'ST003', 'teen', {'student_id': 'ST003'})
        self.assertIn('L010', [e['log_id'] for e in progress['data']['entries']])
        sessions = call('list_sessions', 'ST012', 'teen', {'student_id': 'ST012'})
        self.assertEqual([s['session_id'] for s in sessions['data']['sessions']].count('S057'), 1)
        self.assertEqual(call('get_roadmap', 'ST015', 'teen', {'student_id': 'ST015'})['error']['code'], 'not_found')
        self.assertEqual(call('search_faqs', 'ST001', 'teen', {'query': 'retention discount coach'})['data']['results'], [])
        faq = call('search_faqs', 'C01', 'coach', {'query': 'refund policy'})['data']['results']
        self.assertEqual([f['faq_id'] for f in faq], ['F018', 'F003'])
        self.assertTrue(faq[1]['possibly_outdated'])

    def test_invalid_inputs(self):
        service = Service(log_path=None)
        for request in [None, {}, {'caller_id': 'P001', 'role': 'parent', 'args': {'extra': 1}}]:
            self.assertEqual(service.call('list_students', request)['error']['code'], 'invalid_request')
