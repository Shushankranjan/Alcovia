"""Each refusal preserves both the complete state and the audit log."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from service import Service


class RescheduleRefusalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / 'actions.jsonl'
        self.log.write_text('{"existing":"entry"}\n')
        self.service = Service(self.log)
        self.session = next(s for s in self.service.data['sessions'] if s['session_id'] == 'S005')

    def refuse(self, args, code, phrase, caller='P014'):
        before = copy.deepcopy((self.service.data, self.service.history, self.service.tasks, self.service.feedback, self.service.last_action))
        log_before = self.log.read_bytes()
        result = self.service.call('reschedule_session', {'caller_id': caller, 'role': 'parent', 'args': args})
        self.assertEqual(result['error']['code'], code, result)
        self.assertIn(phrase, result['error']['message'].casefold())
        self.assertEqual((self.service.data, self.service.history, self.service.tasks, self.service.feedback, self.service.last_action), before)
        self.assertEqual(self.log.read_bytes(), log_before)

    def args(self, value='2026-12-28T17:30:00+05:30', sid='S005'):
        return {'session_id': sid, 'new_datetime': value}

    def test_past_session(self):
        self.session['start'] = '2026-12-20T12:00:00+05:30'
        self.refuse(self.args(), 'invalid_request', 'past')

    def test_completed_session(self):
        self.session['status'] = 'completed'
        self.refuse(self.args(), 'invalid_request', 'completed')

    def test_cancelled_session(self):
        self.session['status'] = 'cancelled'
        self.refuse(self.args(), 'invalid_request', 'cancelled')

    def test_no_timezone(self):
        self.refuse(self.args('2026-12-28T17:30:00'), 'needs_clarification', 'timezone')

    def test_unparseable_time(self):
        self.refuse(self.args('tomorrow'), 'invalid_request', 'iso')

    def test_new_time_is_past(self):
        self.refuse(self.args('2026-12-20T17:30:00+05:30'), 'invalid_request', 'future')

    def test_same_time(self):
        self.refuse(self.args(self.session['start']), 'invalid_request', 'current session')

    def test_clash_same_student(self):
        self.refuse(self.args('2026-12-26T18:00:00+05:30'), 'invalid_request', 'overlap')

    def test_clash_same_coach_other_student(self):
        other = copy.deepcopy(self.session)
        other.update(session_id='S-TEST', student_id='ST003', start='2026-12-28T17:30:00+05:30')
        self.service.data['sessions'].append(other)
        self.refuse(self.args(), 'invalid_request', 'overlap')

    def test_original_12_hour_notice(self):
        self.session['start'] = '2026-12-21T18:00:00+05:30'
        self.refuse(self.args(), 'invalid_request', '12 hours')

    def test_proposed_12_hour_notice(self):
        self.refuse(self.args('2026-12-21T18:00:00+05:30'), 'invalid_request', '12 hours')

    def test_three_per_month_limit(self):
        self.service.history.extend([{'student_id': 'ST014', 'month': '2026-12'}] * 3)
        self.refuse(self.args(), 'invalid_request', '3 reschedules')

    def test_out_of_scope(self):
        self.refuse(self.args(), 'forbidden', 'scope', caller='P001')

    def test_nonexistent_session(self):
        self.refuse(self.args(sid='S999'), 'not_found', 'not found')
