"""All request validation, identity, scope, and action rules."""
from datetime import date, datetime, timedelta


class Failure(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


def fail(code, message):
    raise Failure(code, message)


def ident(value):
    return value.strip().upper()


FIELDS = {
    'list_students': ({}, {'name': str}),
    'get_roadmap': ({'student_id': str}, {}),
    'list_sessions': ({'student_id': str}, {'status': str}),
    'get_progress': ({'student_id': str}, {'from': str, 'to': str}),
    'search_faqs': ({'query': str}, {}),
    'reschedule_session': ({'session_id': str, 'new_datetime': str}, {}),
    'escalate_to_coach': ({'student_id': str, 'reason': str, 'summary': str}, {}),
    'log_feedback': ({'student_id': str, 'text': str}, {}),
}


def schema(tool):
    required, optional = FIELDS[tool]
    properties = {k: {'type': 'string', 'minLength': 1, 'maxLength': 4000 if k in ('text', 'summary') else 500} for k in required | optional}
    if 'status' in properties:
        properties['status']['enum'] = ['upcoming', 'past']
    return {'type': 'object', 'properties': properties,
            'required': list(required), 'additionalProperties': False}


def validate(tool, request):
    if tool not in FIELDS:
        fail('invalid_request', 'Unknown tool. Valid tools: ' + ', '.join(FIELDS))
    if not isinstance(request, dict) or set(request) != {'caller_id', 'role', 'args'}:
        fail('invalid_request', 'Expected caller_id, role and args.')
    if not isinstance(request['caller_id'], str) or not isinstance(request['role'], str) or not isinstance(request['args'], dict):
        fail('invalid_request', 'caller_id and role must be strings; args must be an object.')
    args = request['args']
    required, optional = FIELDS[tool]
    if not required.keys() <= args.keys() or args.keys() - (required | optional).keys():
        fail('invalid_request', 'Missing or extra arguments.')
    for key, value in args.items():
        if not isinstance(value, str) or not value.strip() or len(value) > (4000 if key in ('text', 'summary') else 500):
            fail('invalid_request', f'{key} must be nonempty text within the length limit.')
    if args.get('status') not in (None, 'upcoming', 'past'):
        fail('invalid_request', 'status must be upcoming or past.')
    dates = []
    for key in ('from', 'to'):
        if key in args:
            try:
                parsed = date.fromisoformat(args[key])
                if parsed.isoformat() != args[key]:
                    raise ValueError()
                dates.append(parsed)
            except ValueError:
                fail('invalid_request', f'{key} must be a date in YYYY-MM-DD format.')
    if len(dates) == 2 and dates[0] > dates[1]:
        fail('invalid_request', 'from must not be after to.')
    return args


class Policy:
    def __init__(self, data):
        self.data = data

    def faq_visible(self, request, faq):
        return faq['audience'] == 'all' or (faq['audience'] == 'internal' and request['role'] == 'coach')

    def caller(self, request):
        role, caller = request['role'], ident(request['caller_id'])
        tables = {'teen': ('students', 'student_id'), 'parent': ('parents', 'parent_id'), 'coach': ('coaches', 'coach_id')}
        if role not in tables:
            fail('forbidden', 'Invalid caller identity or role.')
        table, key = tables[role]
        matches = [x for x in self.data[table] if ident(x[key]) == caller]
        if len(matches) != 1:
            fail('forbidden', 'Invalid caller identity or role.')
        return matches[0]

    def allowed(self, request, student):
        person = self.caller(request)
        sid, role = ident(student['student_id']), request['role']
        if role == 'teen':
            return ident(person['student_id']) == sid
        if role == 'parent':
            return sid in map(ident, person['student_ids']) and ident(person['parent_id']) in map(ident, student['parent_ids'])
        return sid in map(ident, person['student_ids']) and ident(person['coach_id']) == ident(student.get('coach_id') or '')

    def student(self, request, sid):
        matches = [s for s in self.data['students'] if ident(s['student_id']) == ident(sid)]
        if not matches:
            fail('not_found', 'Student not found.')
        if len(matches) != 1:
            fail('needs_clarification', 'Student ID is ambiguous.')
        if not self.allowed(request, matches[0]):
            fail('forbidden', 'Student is outside your scope.')
        return matches[0]

    def session(self, request, session_id):
        matches = [s for s in self.data['sessions'] if ident(s['session_id']) == ident(session_id)]
        if not matches:
            fail('not_found', 'Session not found.')
        for session in matches:
            self.student(request, session['student_id'])
        if any(s != matches[0] for s in matches[1:]):
            fail('needs_clarification', 'Session ID is ambiguous.')
        return matches[0]

    def escalation(self, request, student):
        if request['role'] == 'coach':
            fail('forbidden', 'Coaches cannot escalate to themselves.')
        coach = ident(student.get('coach_id') or '')
        matches = [c for c in self.data['coaches'] if ident(c['coach_id']) == coach]
        if len(matches) != 1 or ident(student['student_id']) not in map(ident, matches[0]['student_ids']):
            fail('not_found', 'Student has no valid assigned coach.')
        return coach

    def reschedule(self, session, new_value, now, history):
        try:
            new = datetime.fromisoformat(new_value)
        except ValueError:
            fail('invalid_request', 'new_datetime must be ISO 8601.')
        if new.tzinfo is None or new.utcoffset() is None:
            fail('needs_clarification', 'new_datetime needs a timezone offset.')
        try:
            old = datetime.fromisoformat(session['start'])
            if old.tzinfo is None:
                raise ValueError()
        except ValueError:
            fail('needs_clarification', 'Session time lacks a valid timezone.')
        if session['status'] == 'completed':
            fail('invalid_request', 'Session is completed and cannot be moved.')
        if session['status'] == 'cancelled':
            fail('invalid_request', 'Session is cancelled and cannot be moved.')
        if old <= now:
            fail('invalid_request', 'Session is past and cannot be moved.')
        if new <= now:
            fail('invalid_request', 'New time must be in the future.')
        if new == old:
            fail('invalid_request', 'New time is the current session time.')
        if old - now < timedelta(hours=12) or new - now < timedelta(hours=12):
            fail('invalid_request', 'Rescheduling requires at least 12 hours notice.')
        sid = ident(session['student_id'])
        if sum(ident(h['student_id']) == sid and h['month'] == now.strftime('%Y-%m') for h in history) >= 3:
            fail('invalid_request', 'Maximum of 3 reschedules per student per month reached.')
        student = next(s for s in self.data['students'] if ident(s['student_id']) == sid)
        for other in self.data['sessions']:
            if ident(other['session_id']) == ident(session['session_id']) or other['status'] == 'cancelled':
                continue
            other_student = next((s for s in self.data['students'] if ident(s['student_id']) == ident(other['student_id'])), None)
            if not other_student:
                fail('invalid_request', 'Cannot verify session conflicts due to incomplete data.')
            if ident(other['student_id']) != sid and ident(other_student.get('coach_id') or '') != ident(student.get('coach_id') or ''):
                continue
            try:
                start = datetime.fromisoformat(other['start'])
                if start.tzinfo is None:
                    raise ValueError()
                end = start + timedelta(minutes=other['duration_min'])
                if new < end and start < new + timedelta(minutes=session['duration_min']):
                    fail('invalid_request', 'New time overlaps another session for the student or coach.')
            except (ValueError, TypeError, KeyError):
                fail('invalid_request', 'Cannot verify session conflicts due to incomplete data.')
        return new
