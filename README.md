# Alcovia Assistant Tool Layer

An HTTP service that sits between Alcovia's AI assistant and its student data. It exposes eight tools: five read tools and three action tools. **All permission and validation rules are enforced in code, not by the model**, so a confused or adversarial caller still can't see another family's data or trigger an action that shouldn't happen.

Priorities, in order: never leak data to the wrong person, never present a guess as a fact, never perform an action that shouldn't happen.

## Live URL - https://alcovia-assistant.onrender.com

## or

## Quick start

Requires Python 3.8+ and nothing else (standard library only).

```bash
python3 server.py                          # serves on http://127.0.0.1:8000
python3 -m unittest discover -s tests      # run the test suite (55 tests)
python3 scripts/audit_data.py              # print data-quality findings
```

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/tools` | Lists all eight tools as `{name, description, input_schema}`. Descriptions are written for a model to read. |
| `POST` | `/tools/<name>` | Calls a tool. |
| `POST` | `/reset` | Reloads the data from `data/` and empties `actions_log.jsonl`. |

### Request and response

```jsonc
// request body
{ "caller_id": "P001", "role": "parent", "args": { } }

// success
{ "ok": true, "data": { } }

// failure
{ "ok": false, "error": { "code": "forbidden", "message": "..." } }
```

Example:

```bash
curl -s localhost:8000/tools/list_students \
  -d '{"caller_id":"P001","role":"parent","args":{}}'

curl -s localhost:8000/tools/reschedule_session \
  -d '{"caller_id":"ST001","role":"teen","args":{"session_id":"S001","new_datetime":"2026-12-28T17:30:00+05:30"}}'
```

## Tools

| Tool | Args (`*` = required) | Kind |
| --- | --- | --- |
| `list_students` | `name` | read |
| `get_roadmap` | `student_id*` | read |
| `list_sessions` | `student_id*`, `status` (`upcoming` or `past`) | read |
| `get_progress` | `student_id*`, `from`, `to` (`YYYY-MM-DD`, inclusive) | read |
| `search_faqs` | `query*` | read |
| `reschedule_session` | `session_id*`, `new_datetime*` (ISO 8601 **with** timezone offset) | action |
| `escalate_to_coach` | `student_id*`, `reason*`, `summary*` | action |
| `log_feedback` | `student_id*`, `text*` | action |

Typical flow: call `list_students` first to get a valid `student_id`, then use it in the other tools. Never guess IDs.

## Who can see and do what

| Role | `caller_id` is a… | Scope |
| --- | --- | --- |
| `teen` | student ID | Only themselves |
| `parent` | parent ID | Only their linked children |
| `coach` | coach ID | Only their assigned students |

Scope is always derived from the data, never from arguments. `search_faqs` needs only a valid caller. Internal FAQs are shown to coaches only.

## Error codes

| Code | Meaning | What the caller should do |
| --- | --- | --- |
| `forbidden` | Bad identity or role, or the record exists but is outside the caller's scope, or the role may not do this | Don't retry with other IDs |
| `not_found` | The record doesn't exist, or the data has no answer | Tell the user |
| `invalid_request` | Malformed JSON, missing, extra or wrong-type args, bad date, `from` after `to`, empty text, unknown tool, or a refused action | Fix the input using known info |
| `needs_clarification` | Well-formed but ambiguous, for example a datetime with no timezone | Ask the user; don't guess |

Error messages never reveal details of out-of-scope records. Unknown tool names return `invalid_request` along with the list of valid names. No request returns a stack trace.

## Project layout

```
server.py         HTTP transport (GET /tools, POST /tools/<name>, POST /reset)
service.py        The eight tools, in-memory state, audit log writer
policy.py         ALL validation, identity, scope and action rules, in one module
descriptions.py   Model-facing tool descriptions and error guidance
data/             Pristine JSON data (never modified)
scripts/          audit_data.py, the data-quality checker
tests/            Contract, privacy matrix, refusals, actions, concurrency, adversarial, HTTP, data-quirk tests
actions_log.jsonl Audit log of successful actions (git-ignored, recreated on /reset)
PRD.md            Product requirements
```

## What I found in the data

- `S057` appears twice with identical content; `S006` is marked `scheduled` but is dated in the past.
- `L010` references the student as `st003` (wrong case). `ST011` has leading whitespace in the name.
- Three progress dates use `DD/MM/YYYY` (`L006`, `L023`, `L042`).
- Two students share the first name Aarav (`ST003`, `ST011`).
- `P004` has two children; `ST008` has two parents.
- `ST015` has no roadmap.
- `L057` says a milestone is still pending while the roadmap marks it done for `ST002`. Both are returned as recorded.
- 48 sessions carry an `internal_note`; `F020` and `F021` are internal-only FAQs.
- Conflicting FAQs: `F002` vs `F017` (rescheduling) and `F003` vs `F018` (refunds).

## Decisions and assumptions

- **Links must agree across files.** A parent or coach relationship counts only if both sides list each other; otherwise it is treated as not established and denied.
- **IDs** are trimmed and uppercased for lookup. Identical duplicate session rows count as one session; differing rows with the same ID are `needs_clarification`.
- **Time** comes only from `data/meta.json` (`now`), never the system clock. Past and upcoming are decided by session date, not the stored status.
- **Out-of-scope vs missing:** an existing but out-of-scope ID returns `forbidden`; a nonexistent one returns `not_found`. Neither message leaks details.
- **Roles for actions:** all three roles may reschedule within scope. Only teens and parents may escalate (coaches can't escalate to themselves). Anyone in scope may log feedback.
- **Reschedule refusals:** out of scope, session missing, completed, cancelled or past, bad or timezone-less datetime, new time not in the future or unchanged, overlap with another session of the same student or coach. It also requires at least 12 hours' notice for both the old and new time, and allows at most 3 reschedules per student per month. Those last two rules are my own additions, not in the PRD.
- **Duplicates:** an identical consecutive escalation (same caller, student, reason and summary) or feedback returns the existing record and writes nothing new.
- **FAQs:** simple token-overlap matching with a minimum score, with no nearest-guess fallback. When two answers conflict, both are returned, newest first, and the older one is flagged `possibly_outdated`.
- **Sessions:** `internal_note` is stripped for every role. The family-facing `summary_for_family` is returned.
- **Audit log:** one JSON line per *successful* action (timestamp, tool, caller, role, args, result id). Failed calls change nothing and log nothing.
- **Name filter:** applied only to the caller's already-scoped students, so it can't probe other families. No match returns an empty list.

## Known limitations

- No real authentication; `caller_id` and `role` are trusted but validated against the data.
- State is in memory. Restarting loses tasks, feedback and the monthly reschedule counts, though the log file survives. Don't run several instances against one log file.
- The server binds to `127.0.0.1:8000` only; the port is set in `server.py`.
- FAQ matching is conservative, so some relevant answers may be missed.
- Contradictory free text, such as `L057`, is surfaced but not reconciled.
- No notifications are sent. Actions only write state and the log.
- A crash in the middle of an action isn't transactionally recoverable.
