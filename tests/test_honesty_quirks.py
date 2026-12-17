import unittest
from service import Service


class HonestyAndQuirkTests(unittest.TestCase):
    def setUp(self):
        self.service = Service(log_path=None)

    def call(self, tool, args, caller='ST001', role='teen'):
        return self.service.call(tool, {'caller_id': caller, 'role': role, 'args': args})

    def test_unmatched_faq_returns_empty(self):
        self.assertEqual(self.call('search_faqs', {'query': 'xylophone galaxy quantum'})['data']['results'], [])

    def test_empty_progress_range_and_reversed_range(self):
        args = {'student_id': 'ST001', 'from': '2020-01-01', 'to': '2020-01-02'}
        self.assertEqual(self.call('get_progress', args)['data']['entries'], [])
        args['from'], args['to'] = args['to'], args['from']
        self.assertEqual(self.call('get_progress', args)['error']['code'], 'invalid_request')

    def test_missing_roadmap_st015(self):
        self.assertEqual(self.call('get_roadmap', {'student_id': 'ST015'}, 'ST015')['error']['code'], 'not_found')

    def test_s057_duplicate_is_one_session(self):
        result = self.call('list_sessions', {'student_id': 'ST012'}, 'ST012')
        self.assertEqual(sum(s['session_id'] == 'S057' for s in result['data']['sessions']), 1)

    def test_conflicting_duplicate_session_id_is_ambiguous(self):
        duplicate = next(s for s in self.service.data['sessions'] if s['session_id'] == 'S057')
        duplicate['summary_for_family'] = 'different'
        result = self.call('list_sessions', {'student_id': 'ST012'}, 'ST012')
        self.assertEqual(result['error']['code'], 'needs_clarification')

    def test_st003_progress_id_casing(self):
        result = self.call('get_progress', {'student_id': ' st003 '}, 'ST003')
        self.assertIn('L010', [e['log_id'] for e in result['data']['entries']])

    def test_mixed_progress_date_formats(self):
        result = self.call('get_progress', {'student_id': 'ST002', 'from': '2026-12-17', 'to': '2026-12-17'}, 'ST002')
        self.assertIn(('L006', '2026-12-17'), [(e['log_id'], e['date']) for e in result['data']['entries']])

    def test_s006_past_despite_scheduled_status(self):
        s = next(s for s in self.service.data['sessions'] if s['session_id'] == 'S006')
        caller = s['student_id']
        past = self.call('list_sessions', {'student_id': caller, 'status': 'past'}, caller)['data']['sessions']
        future = self.call('list_sessions', {'student_id': caller, 'status': 'upcoming'}, caller)['data']['sessions']
        self.assertIn('S006', [s['session_id'] for s in past])
        self.assertNotIn('S006', [s['session_id'] for s in future])

    def test_conflicting_faqs_newest_first_and_older_marked(self):
        result = self.call('search_faqs', {'query': 'refund policy'})['data']['results']
        self.assertEqual([f['faq_id'] for f in result], ['F018', 'F003'])
        self.assertEqual([f['last_updated'] for f in result], ['2026-07-15', '2025-06-01'])
        self.assertTrue(result[1]['possibly_outdated'])

    def test_internal_faqs_visible_only_to_coaches(self):
        for caller, role in [('ST001', 'teen'), ('P001', 'parent'), ('C01', 'coach')]:
            result = self.call('search_faqs', {'query': 'retention discount coach'}, caller, role)['data']['results']
            self.assertEqual(any(f['faq_id'] == 'F020' for f in result), role == 'coach')

    def test_roadmap_and_progress_contradiction_preserved(self):
        roadmap = self.call('get_roadmap', {'student_id': 'ST002'}, 'ST002')['data']
        milestone = next(m for g in roadmap['goals'] for m in g['milestones'] if m['milestone_id'] == 'ST002-G1-M2')
        self.assertEqual(milestone['status'], 'done')
        entries = self.call('get_progress', {'student_id': 'ST002'}, 'ST002')['data']['entries']
        self.assertIn('pending', next(e['text'] for e in entries if e['log_id'] == 'L057'))

    def test_name_whitespace_and_two_aaravs_are_scoped(self):
        result = self.call('list_students', {'name': ' aarav '}, 'C02', 'coach')['data']['students']
        self.assertEqual({s['student_id'] for s in result}, {'ST003', 'ST011'})

    def test_multi_child_and_two_parent_links(self):
        result = self.call('list_students', {}, 'P004', 'parent')['data']['students']
        self.assertEqual({s['student_id'] for s in result}, {'ST005', 'ST006'})
        for parent in ('P006', 'P007'):
            self.assertTrue(self.call('get_roadmap', {'student_id': 'ST008'}, parent, 'parent')['ok'])
