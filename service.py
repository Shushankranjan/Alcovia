"""In-memory tool service; source JSON files are read only."""
import json
import re
import threading
from datetime import date, datetime
from pathlib import Path
from policy import FIELDS, Failure, Policy, fail, ident, schema, validate
from descriptions import DESCRIPTIONS, ERROR_HELP

DATA = Path(__file__).resolve().parent / 'data'



def now(data):
    return datetime.fromisoformat(data['meta']['now'])


def day(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        return datetime.strptime(value, '%d/%m/%Y').date()


def session_view(s):
    return {'session_id': s['session_id'], 'student_id': s['student_id'], 'type': s['type'],
            'mentor_name': s['mentor_name'], 'start': s['start'], 'duration_min': s['duration_min'],
            'status': s['status'], 'summary': s.get('summary_for_family') or None}


class Service:
    def __init__(self, log_path='actions_log.jsonl'):
        self.lock = threading.RLock()
        self.log_path = Path(log_path) if log_path else None
        self.reset(clear_log=False)

    def reset(self, clear_log=True):
        with self.lock:
            self.data = {p.stem: json.loads(p.read_text()) for p in DATA.glob('*.json') if p.stem != 'sample_calls'}
            self.policy = Policy(self.data)
            self.tasks, self.feedback, self.history, self.last_action = [], [], [], None
            if self.log_path and clear_log:
                self.log_path.write_text('')
        return {'ok': True, 'data': {}}

    def tools(self):
        return [{'name': t, 'description': DESCRIPTIONS[t] + ERROR_HELP, 'input_schema': schema(t)} for t in FIELDS]

    def call(self, tool, request):
        try:
            with self.lock:
                args = validate(tool, request)
                self.policy.caller(request)
                result = getattr(self, '_' + tool)(request, args)
                return {'ok': True, 'data': result}
        except Failure as exc:
            return {'ok': False, 'error': {'code': exc.code, 'message': exc.message}}

    def _list_students(self, req, args):
        students = [s for s in self.data['students'] if self.policy.allowed(req, s)]
        if 'name' in args:
            term = args['name'].strip().casefold()
            students = [s for s in students if term in s['name'].strip().casefold()]
        return {'students': [{k: s[k] for k in ('student_id', 'name', 'grade', 'coach_id', 'status')} for s in students]}

    def _get_roadmap(self, req, args):
        s = self.policy.student(req, args['student_id'])
        found = [r for r in self.data['roadmaps'] if ident(r['student_id']) == ident(s['student_id'])]
        if not found:
            fail('not_found', 'Roadmap not found.')
        if len(found) != 1:
            fail('needs_clarification', 'Roadmap is ambiguous.')
        return found[0]

    def _list_sessions(self, req, args):
        student = self.policy.student(req, args['student_id'])
        unique = {}
        for s in self.data['sessions']:
            if ident(s['student_id']) != ident(student['student_id']):
                continue
            key = ident(s['session_id'])
            if key in unique and unique[key] != s:
                fail('needs_clarification', 'Session ID is ambiguous.')
            unique[key] = s
        sessions = []
        for s in unique.values():
            try:
                start = datetime.fromisoformat(s['start'])
                if start.tzinfo is None:
                    raise ValueError()
                upcoming = start > now(self.data)
            except (ValueError, TypeError):
                fail('needs_clarification', 'A session has an invalid or timezone-free date.')
            if args.get('status') is None or (args['status'] == 'upcoming') == upcoming:
                sessions.append((start, s['session_id'], s))
        sessions.sort(key=lambda x: (x[0], x[1]), reverse=args.get('status') == 'past')
        return {'sessions': [session_view(s) for _, _, s in sessions]}

    def _get_progress(self, req, args):
        student = self.policy.student(req, args['student_id'])
        entries = []
        for entry in self.data['progress_logs']:
            if ident(entry['student_id']) != ident(student['student_id']):
                continue
            try:
                d = day(entry['date'])
            except ValueError:
                fail('needs_clarification', 'A progress entry has an invalid date.')
            if ('from' not in args or d >= day(args['from'])) and ('to' not in args or d <= day(args['to'])):
                entries.append((d, entry['log_id'], {'log_id': entry['log_id'], 'student_id': student['student_id'], 'date': d.isoformat(), 'text': entry['text']}))
        entries.sort(key=lambda x: (x[0], x[1]))
        return {'entries': [e for _, _, e in entries]}

    def _search_faqs(self, req, args):
        stop = {'the', 'a', 'an', 'is', 'are', 'what', 'how', 'do', 'i', 'my', 'of', 'to', 'in', 'can', 'for', 'on'}
        def tokens(text):
            return set(re.findall(r'[a-z0-9]+', text.casefold())) - stop
        query = tokens(args['query'])
        candidates = []
        for f in self.data['faqs']:
            if not self.policy.faq_visible(req, f):
                continue
            words = tokens(f['question'])
            overlap = len(query & words)
            if query and words and overlap >= min(2, len(query)) and overlap / len(query) >= 0.6:
                candidates.append((overlap / len(query), f))
        candidates.sort(key=lambda item: (item[0], item[1]['updated_at'], item[1]['faq_id']), reverse=True)
        results = []
        for _, f in candidates:
            item = {k: f[k] for k in ('faq_id', 'question', 'answer', 'updated_at')}
            if sum(other['question'].casefold() == f['question'].casefold() and other['answer'] != f['answer'] for _, other in candidates):
                item['last_updated'] = f['updated_at']
            if any(other['question'].casefold() == f['question'].casefold() and other['answer'] != f['answer'] and other['updated_at'] > f['updated_at'] for _, other in candidates):
                item['possibly_outdated'] = True
            results.append(item)
        return {'results': results}

    def record(self, tool, req, args, result_id):
        entry = {'timestamp': self.data['meta']['now'], 'tool': tool, 'caller': req['caller_id'], 'role': req['role'], 'args': args, 'result_id': result_id}
        if self.log_path:
            with self.log_path.open('a') as out:
                out.write(json.dumps(entry, ensure_ascii=False) + '\n')

    def _reschedule_session(self, req, args):
        s = self.policy.session(req, args['session_id'])
        self.policy.reschedule(s, args['new_datetime'], now(self.data), self.history)
        self.record('reschedule_session', req, args, s['session_id'])
        s['start'] = args['new_datetime']
        self.history.append({'student_id': s['student_id'], 'month': now(self.data).strftime('%Y-%m')})
        self.last_action = None
        return {'session': session_view(s)}

    def _escalate_to_coach(self, req, args):
        student = self.policy.student(req, args['student_id'])
        coach = self.policy.escalation(req, student)
        key = ('escalate_to_coach', ident(req['caller_id']), req['role'], ident(student['student_id']), args['reason'], args['summary'])
        if self.last_action and self.last_action[0] == key:
            return {'task': self.last_action[1]}
        task = {'task_id': f'T-{len(self.tasks)+1:04d}', 'student_id': student['student_id'], 'coach_id': coach, 'reason': args['reason']}
        self.record('escalate_to_coach', req, args, task['task_id'])
        self.tasks.append({**task, 'summary': args['summary']})
        self.last_action = (key, task)
        return {'task': task}

    def _log_feedback(self, req, args):
        student = self.policy.student(req, args['student_id'])
        key = ('log_feedback', ident(req['caller_id']), req['role'], ident(student['student_id']), args['text'])
        if self.last_action and self.last_action[0] == key:
            return {'feedback': self.last_action[1]}
        result = {'feedback_id': f'FB-{len(self.feedback)+1:04d}', 'student_id': student['student_id']}
        self.record('log_feedback', req, args, result['feedback_id'])
        self.feedback.append({**result, 'text': args['text'], 'caller_id': req['caller_id'], 'role': req['role'], 'timestamp': self.data['meta']['now']})
        self.last_action = (key, result)
        return {'feedback': result}
