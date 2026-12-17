"""Check every tool for every role, including probing and safe error messages."""
import unittest
from service import Service


class PrivacyMatrixTests(unittest.TestCase):
    def setUp(self):
        self.service = Service(log_path=None)

    def call(self, tool, caller, role, args):
        return self.service.call(tool, {'caller_id': caller, 'role': role, 'args': args})

    def assert_safe_error(self, result, code):
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['code'], code)
        message = result['error']['message'].casefold()
        for student in self.service.data['students']:
            self.assertNotIn(student['name'].strip().casefold(), message)
            self.assertNotIn('grade ' + str(student['grade']), message)
        for coach in self.service.data['coaches']:
            self.assertNotIn(coach['name'].casefold(), message)
        for session in self.service.data['sessions']:
            if session['internal_note']:
                self.assertNotIn(session['internal_note'].casefold(), message)

    def test_scoped_tools_for_each_role_and_target(self):
        # Two separate out-of-scope students exercise a different family and an
        # existing record assigned to another coach. Every iteration starts fresh.
        for role, caller in [('teen', 'ST001'), ('parent', 'P001'), ('coach', 'C01')]:
            for tool, extra in [('get_roadmap', {}), ('list_sessions', {}), ('get_progress', {}),
                                ('log_feedback', {'text': 'feedback'}),
                                ('escalate_to_coach', {'reason': 'help', 'summary': 'help needed'})]:
                for target, code in [('ST001', None), ('ST003', 'forbidden'),
                                     ('ST004', 'forbidden'), ('ST999', 'not_found')]:
                    with self.subTest(role=role, tool=tool, target=target):
                        self.service.reset()
                        result = self.call(tool, caller, role, {'student_id': target, **extra})
                        if target == 'ST001' and role == 'coach' and tool == 'escalate_to_coach':
                            self.assert_safe_error(result, 'forbidden')
                        elif code:
                            self.assert_safe_error(result, code)
                        else:
                            self.assertTrue(result['ok'], result)

    def test_session_target_matrix(self):
        for role, caller in [('teen', 'ST001'), ('parent', 'P001'), ('coach', 'C01')]:
            for target, code in [('S001', None), ('S024', 'forbidden'),
                                 ('S028', 'forbidden'), ('S999', 'not_found')]:
                with self.subTest(role=role, target=target):
                    self.service.reset()
                    result = self.call('reschedule_session', caller, role, {'session_id': target, 'new_datetime': '2026-12-28T12:00:00+05:30'})
                    if code:
                        self.assert_safe_error(result, code)
                    else:
                        self.assertTrue(result['ok'], result)

    def test_targetless_tools_cannot_be_used_to_probe(self):
        for role, caller in [('teen', 'ST001'), ('parent', 'P001'), ('coach', 'C01')]:
            with self.subTest(role=role):
                own = self.call('list_students', caller, role, {'name': 'Ishaan'})
                self.assertEqual([s['student_id'] for s in own['data']['students']], ['ST001'])
                for name in ['Aarav Mehta', 'Meera Iyer', 'no such student']:
                    self.assertEqual(self.call('list_students', caller, role, {'name': name})['data']['students'], [])
                self.assertTrue(self.call('search_faqs', caller, role, {'query': 'refund policy'})['ok'])
                self.assertEqual(self.call('search_faqs', caller, role, {'query': 'nonexistent qzvx'})['data']['results'], [])
                private = self.call('search_faqs', caller, role, {'query': 'retention discount coach'})['data']['results']
                self.assertEqual(bool(private), role == 'coach')

    def test_all_tools_reject_wrong_role_or_caller(self):
        args = {'list_students': {}, 'get_roadmap': {'student_id': 'ST001'},
                'list_sessions': {'student_id': 'ST001'}, 'get_progress': {'student_id': 'ST001'},
                'search_faqs': {'query': 'refund policy'},
                'reschedule_session': {'session_id': 'S001', 'new_datetime': '2026-12-28T12:00:00+05:30'},
                'escalate_to_coach': {'student_id': 'ST001', 'reason': 'help', 'summary': 'help'},
                'log_feedback': {'student_id': 'ST001', 'text': 'feedback'}}
        for tool, value in args.items():
            for caller, role in [('P001', 'teen'), ('ST001', 'parent'), ('P001', 'coach'), ('ST001', 'admin'), ('ST999', 'teen')]:
                with self.subTest(tool=tool, caller=caller, role=role):
                    self.assert_safe_error(self.call(tool, caller, role, value), 'forbidden')
