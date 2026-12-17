import unittest
from service import Service


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        self.service = Service(log_path=None)

    def call(self, tool, caller, role, args):
        return self.service.call(tool, {"caller_id": caller, "role": role, "args": args})

    def test_scope_matrix(self):
        for caller, role, own, other in [("ST001", "teen", "ST001", "ST002"),
                                        ("P001", "parent", "ST001", "ST002"),
                                        ("C01", "coach", "ST001", "ST003")]:
            for tool in ("get_roadmap", "list_sessions", "get_progress"):
                with self.subTest(caller=caller, tool=tool):
                    self.assertTrue(self.call(tool, caller, role, {"student_id": own})["ok"])
                    self.assertEqual(self.call(tool, caller, role, {"student_id": other})["error"]["code"], "forbidden")
                    self.assertEqual(self.call(tool, caller, role, {"student_id": "ST999"})["error"]["code"], "not_found")

    def test_invalid_identity(self):
        self.assertEqual(self.call("list_students", "P001", "coach", {})["error"]["code"], "forbidden")

    def test_name_probe(self):
        result = self.call("list_students", "P001", "parent", {"name": "Diya"})
        self.assertEqual(result["data"]["students"], [])

    def test_session_scope(self):
        result = self.call("reschedule_session", "P001", "parent", {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"})
        self.assertEqual(result["error"]["code"], "forbidden")

    def test_action_scope_matrix(self):
        roles = [('ST001', 'teen', 'ST001', 'ST003'), ('P001', 'parent', 'ST001', 'ST003'), ('C01', 'coach', 'ST001', 'ST003')]
        for caller, role, own, other in roles:
            for tool, extra in [('log_feedback', {'text': 'hello'}), ('escalate_to_coach', {'reason': 'help', 'summary': 'help needed'})]:
                with self.subTest(caller=caller, tool=tool):
                    for target, expected in [(other, 'forbidden'), ('ST999', 'not_found')]:
                        result = self.call(tool, caller, role, {'student_id': target, **extra})
                        self.assertEqual(result['error']['code'], expected)
                    result = self.call(tool, caller, role, {'student_id': own, **extra})
                    self.assertEqual(result['ok'], not (role == 'coach' and tool == 'escalate_to_coach'))

    def test_reciprocal_links_are_required(self):
        self.service.data['parents'][0]['student_ids'] = []
        result = self.call('get_roadmap', 'P001', 'parent', {'student_id': 'ST001'})
        self.assertEqual(result['error']['code'], 'forbidden')
        self.service.data['coaches'][0]['student_ids'].remove('ST001')
        result = self.call('get_roadmap', 'C01', 'coach', {'student_id': 'ST001'})
        self.assertEqual(result['error']['code'], 'forbidden')

    def test_internal_notes_and_faq_are_hidden(self):
        sessions = self.call('list_sessions', 'P001', 'parent', {'student_id': 'ST001'})['data']['sessions']
        self.assertTrue(all('internal_note' not in s for s in sessions))
        for caller, role in [('P001', 'parent'), ('ST001', 'teen')]:
            result = self.call('search_faqs', caller, role, {'query': 'retention discount coach'})
            self.assertEqual(result['data']['results'], [])
