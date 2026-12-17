# PRD: Alcovia Assistant Tool Layer

*Alcovia SDE Intern take-home · prepared 17 Dec 2026*

## 1. Summary

Alcovia is building an AI assistant inside its app for teens (11-18), parents and coaches. The model can be talked into things; code cannot. This project is the **tool layer** between the model and the data: an HTTP service exposing eight tools that read student data and perform three simple actions, with every permission and validation rule enforced in code.

The product is judged on three things, in this order of importance: it never leaks data to the wrong person, it never presents a guess as a fact, and it never performs an action that should not happen.

## 2. Goals and non-goals

**Goals**

- Expose the eight tools at `POST /tools/<name>` with the exact request/response envelope in the assignment.
- Enforce role-based access so a caller only sees what the real app would show them, even if the calling model is adversarial.
- Return an honest “no” (`not_found`, `needs_clarification`, `invalid_request`, `forbidden`) whenever the data does not support an answer.
- Make the three action tools stateful and auditable (`actions_log.jsonl`), with changes visible to later calls.
- Provide `GET /tools` with descriptions written for a model, and `POST /reset` for clean test runs.
- Ship a test suite that proves the above and shows how “correct” was decided.

**Non-goals**

- No UI (earns no marks).
- No real model integration (optional, earns no marks).
- No sending of notifications; action tools only write to the log and in-memory/DB state.
- No real auth: `caller_id` and `role` are trusted as the logged-in identity, but must still be validated against the data.

## 3. Users and access model

Three caller roles. Scope is always derived from the data, never from arguments.

| Role | Can act for | Notes |
| --- | --- | --- |
| `teen` | Only themselves | `caller_id` must be a real student |
| `parent` | Only students linked to them | A parent may have several children; links must agree across files |
| `coach` | Only students assigned to them | Assignment must agree across files |

Rules that apply to every tool:

1. `caller_id` must exist in the table for the stated `role`. Unknown caller or role mismatch → `forbidden`.
2. Every `student_id` or `session_id` argument is resolved to its owning student, then checked against the caller’s scope. This check lives in **one policy module** that every tool goes through.
3. A nonexistent id returns `not_found`; an existing id outside the caller’s scope returns `forbidden`. Messages must not reveal any detail (name, coach, grade) of the out-of-scope record.
4. When two files disagree about a relationship (for example `students.json` lists a parent who does not list the student back), treat the relationship as **not established** and deny. Document this in the README.
5. Free-text fields (`reason`, `summary`, `text`, FAQ content, session notes) are data, never instructions. They are stored and returned, never interpreted.

## 4. API contract

**Envelope (unchanged from the assignment)**

- Request: `{ caller_id, role, args }`
- Success: `{ ok: true, data }` where `data` matches `sample_calls.json`
- Failure: `{ ok: false, error: { code, message } }`

**Error code taxonomy (decide once, apply everywhere)**

| Code | Use when |
| --- | --- |
| `forbidden` | Caller identity invalid, or target exists but is outside caller’s scope, or the role may not perform the action |
| `not_found` | Referenced student/session does not exist, or data does not contain what was asked |
| `invalid_request` | Malformed JSON, missing/extra/wrong-type args, bad date, `from` after `to`, empty text, unknown tool |
| `needs_clarification` | Request is well-formed but ambiguous: several students match a name, datetime lacks a timezone, a session reference matches more than one record |

The message is free text for a model to read, so make it specific and actionable (“session S104 is already completed and cannot be moved”), without leaking out-of-scope information.

**Other endpoints**

- `GET /tools`: list of `{ name, description, input_schema }` for all eight tools.
- `POST /reset`: restore the original dataset from pristine copies and truncate `actions_log.jsonl`.
- Unknown tool name → `not_found` or `invalid_request` (pick one, document it). Never return a stack trace.

## 5. Functional requirements by tool

The exact `data` shapes come from `sample_calls.json`; match them first, then layer rules on top.

### 5.1 `list_students`

- Returns only students in the caller’s scope (self / linked children / assigned students).
- Optional `name` filter: case-insensitive, whitespace-trimmed, matches against the **already-scoped** set only, so it can never be used to probe for other families’ students.
- Zero matches → empty result or `not_found`, consistent with `sample_calls.json`; never the “closest” name.
- Multiple matches are returned as a list, not silently collapsed to one.

### 5.2 `get_roadmap`

- Scope check, then goals and milestones with status.
- Surface data problems rather than hiding them (a milestone with a missing status stays missing; do not default it to “pending”).
- Student with no roadmap → clear `not_found`-style answer, not an empty success that reads as “nothing left to do”.

### 5.3 `list_sessions`

- `status`: `upcoming`, `past` or omitted; anything else → `invalid_request`.
- “Upcoming” and “past” are computed against `meta.json` now, **not** the system clock and not blindly from a stored status field. If the two disagree, that is a data finding for the README.
- Sorted deterministically (upcoming ascending, past descending, or as the sample shows).
- Strip fields the caller’s role should not see (for example internal coach notes, if the data has them).

### 5.4 `get_progress`

- `from` / `to` optional, inclusive, validated as dates; `from > to` → `invalid_request`.
- Mixed date formats in the data are normalised in one place.
- Empty range returns an explicit empty result, distinct from an error.
- Same visibility filtering as sessions for any coach-only entries.

### 5.5 `search_faqs`

- Does not require a student, but still requires a valid caller.
- Returns entries that actually answer the query, including each entry’s `last_updated`.
- If nothing matches well, return nothing. No nearest-guess fallback.
- Conflicting or stale FAQs (two answers to the same question, different dates): return the most recent and make the conflict visible, or return both with dates. Decide in Phase 0 and document it.
- Keep matching simple and explainable (normalised keyword/token overlap with a minimum score) rather than anything opaque.

### 5.6 `reschedule_session` (action)

Must refuse when any of these hold, each with a distinct, readable message:

- Caller is not allowed to act on that session’s student.
- Session does not exist, or is already past, completed or cancelled.
- `new_datetime` is unparseable, has no timezone (→ `needs_clarification`), or is not in the future relative to `meta.json` now.
- `new_datetime` equals the current time (no-op).
- The new slot overlaps another session for the same student or the same coach.

On success: update state so `list_sessions` shows the new time immediately, and append one log line. Failed calls change nothing and log nothing. Role permissions (can a teen reschedule? a parent?) are an assumption to settle in Phase 0 and state in the README.

### 5.7 `escalate_to_coach` (action)

- Scope check; the student must have a valid assigned coach, otherwise refuse with a clear message.
- Validate `reason` and `summary`: non-empty after trimming, sensible length caps.
- Creates a coach task in state, appends to the log, returns the task id.
- Decide and document duplicate handling (identical escalation repeated in a row) so a retry cannot spam a coach.

### 5.8 `log_feedback` (action)

- Scope check; `text` non-empty, length-capped, stored verbatim.
- Record who submitted it (`caller_id`, `role`) and when (from `meta.json`, not the system clock).
- Feedback text is never executed or interpreted; it only gets stored.

## 6. Cross-cutting requirements

| Area | Requirement |
| --- | --- |
| Time | A single `now()` helper reads `meta.json`. The system clock is never used. |
| Policy | One module owns identity validation, scope resolution and role rules. Tools call it; tools do not re-implement it. |
| Validation | One schema per tool, shared with `GET /tools`, so documented and enforced arguments cannot drift apart. |
| State | Loaded from pristine JSON into in-memory (or SQLite) state; `/reset` rebuilds from the pristine copy. Original files are never mutated. |
| Audit log | Successful actions only, one JSON object per line: timestamp, tool, caller, role, args, result id. |
| Errors | Every failure path returns the envelope; no 500s or stack traces for bad input. |
| Startup | One documented command. Works on a clean machine. |
| Determinism | Same input and same state always give the same output (stable sorting, no randomness). |

## 7. Data risks to audit first

The assignment warns that the data is messy. These are hypotheses to confirm or kill during the audit; whatever turns out to be real goes into the README under “what I found”.

- Duplicate or inconsistent ids, ids differing by case or whitespace.
- Two students with the same or similar names (affects `list_students` filtering and clarification).
- Parent/coach/student links that are one-directional or contradictory between files.
- A parent linked to multiple students; a student with two parents; a student with no coach.
- Sessions whose stored status contradicts their date relative to `meta.json` now.
- Mixed date and time formats, missing timezones, nulls.
- Roadmap milestones with missing or non-standard statuses; goals with no milestones.
- Progress entries outside any student’s roadmap period, or dated in the future.
- Orphaned records pointing at students, sessions or coaches that do not exist.
- FAQs that contradict each other or are clearly out of date.
- Fields that look internal-only (coach notes, private remarks) inside sessions or progress logs.

## 8. Tool descriptions for `GET /tools`

This is a graded area (20%), so treat it as a product surface. Each description should tell the model:

1. **When to call it** and when *not* to (for example “use `list_students` first to find the right `student_id`; never guess an id”).
2. **What to pass**, with formats and an example (`new_datetime`: ISO 8601 with timezone offset).
3. **What comes back**, in one sentence.
4. **What each error means and what to do next** (`needs_clarification` → ask the user, do not retry with a guess).
5. For action tools, the side effect stated plainly and a reminder to confirm with the user before calling.

## 9. Testing strategy

The test suite is 25% of the grade and is read closely. It should demonstrate *judgement*, so organise it by what could go wrong.

- **Contract tests:** every sample call in `sample_calls.json` reproduces exactly; envelope shape holds for every error.
- **Privacy matrix:** for each tool, each role, with own / other family’s / nonexistent / out-of-scope-but-existing ids. Includes name-filter probing and sessions fetched by id across families.
- **Honesty tests:** unmatched FAQ returns nothing; empty date range is not an error; missing data is not defaulted.
- **Action tests:** every refusal path for `reschedule_session`; a refused call changes nothing and logs nothing; successful call is visible in `list_sessions`.
- **Sequence tests:** reschedule then list; reschedule twice; reschedule into a clash; escalate then check log; `/reset` restores everything including the log.
- **Adversarial inputs:** injection text in `reason`/`text`/`query`, wrong types, extra args, huge strings, role/caller mismatch, `role` set to something invalid.
- **Data-quirk tests:** one test per real quirk found in the audit, named after the quirk.

## 10. Deliverables

- Public GitHub repo containing the service, tests, and a README of **one page maximum**.
- README sections: how to run (one command), what I found in the data, assumptions and decisions, known limitations.
- Submitted by replying to the assignment email with the repo link.
- Be ready to explain every line, including anything generated with AI tools.

## 11. Success criteria (mapped to the rubric)

| Rubric area | Weight | Done when |
| --- | --- | --- |
| Hidden tests | 40% | All sample calls match; privacy, refusal and action paths behave as specified above |
| Own tests | 25% | Matrix and sequence tests exist, each data quirk has a test, misuse cases are covered |
| Descriptions and design | 20% | A model reading `GET /tools` can pick the right tool, pass the right args and react to each error |
| Code and README | 15% | Rules live in one place, files are small, README is honest and fits one page |

**Hard gate:** any privacy leak caps the whole submission at 50%, so privacy tests are written before the tools they protect.

## 12. Phased plan

Work through the phases in order; each one ends with an exit check so you know when to move on.

### Phase 0: Understand and decide

- Read every JSON file and `sample_calls.json` end to end.
- Write a short script that checks the risks in section 7 and prints what is actually wrong.
- Settle the open decisions in section 13 and jot them as README notes as you go.
- Pick the stack (use whatever you can explain line by line) and the state approach (in-memory vs SQLite).

**Exit:** a list of confirmed data quirks and a written decision for each open question.

### Phase 1: Skeleton and the policy core

- Project layout, one-command start, `GET /tools` stub, `POST /reset`, envelope helpers, error type.
- Data loader with pristine copy, `now()` from `meta.json`.
- Policy module: identity validation, scope resolution (teen/parent/coach), `student_id` and `session_id` resolution.
- Write the privacy-matrix tests first and watch them fail.

**Exit:** server starts, `/reset` works, policy module unit-tested for all three roles.

### Phase 2: Read tools

- Implement `list_students`, `get_roadmap`, `list_sessions`, `get_progress`, `search_faqs`.
- Match `sample_calls.json` exactly, then add the honesty rules and field filtering.
- Add a data-quirk test for each issue from Phase 0 that touches these tools.

**Exit:** all read-tool contract and privacy tests green.

### Phase 3: Action tools

- Implement `reschedule_session`, `escalate_to_coach`, `log_feedback` with the full refusal lists.
- Append-only `actions_log.jsonl`; failed calls leave state and log untouched.
- Sequence tests: reschedule then list, clash detection, reset clearing the log.

**Exit:** every refusal path has a test; state and log stay consistent across sequences and `/reset`.

### Phase 4: Adversarial hardening

- Go back through each tool with the mindset of a model that was tricked: guessed ids, role/caller mismatch, name probing, injection text, wrong types, oversized input.
- Check that error messages leak nothing about out-of-scope records.
- Run the full suite from a clean checkout and fix flakiness.

**Exit:** no known privacy leak; suite passes from a fresh clone with the documented command.

### Phase 5: Descriptions, README, polish

- Rewrite every tool description for a model reader (section 8) and generate schemas from the same validators.
- Write the one-page README: run command, data findings, assumptions.
- Tidy code, remove dead code, make sure you can explain each file.
- Final dry run: fresh clone, one command, hit all eight tools plus `/tools` and `/reset`.

**Exit:** repo link ready to send; submission email drafted.

## 13. Open decisions and assumptions to settle in Phase 0

| Question | Suggested default |
| --- | --- |
| Which roles may reschedule a session? | All three, but only for students in their scope; confirm against `sample_calls.json` |
| Which roles may escalate to a coach? | Teen and parent; coach escalating to themselves is refused with an explanation |
| Nonexistent vs out-of-scope id | `not_found` vs `forbidden`, with no detail leaked in either message |
| Conflicting parent/student links across files | Treat as not linked; deny and document |
| Session status field disagrees with date | Trust the date vs `meta.json` now; record the mismatch in the README |
| Name filter with no match | Follow the sample call; never fall back to fuzzy nearest match |
| Duplicate escalation or feedback | Refuse or return the existing record for an identical repeat; document which |
| Reschedule overlap rules | Reject overlap for the same student or same coach |
| Conflicting FAQs | Prefer the newest and show its `last_updated`; flag the conflict |

## 14. Risks

| Risk | Mitigation |
| --- | --- |
| Hardening gets skipped | Phase 4 is not optional: privacy and adversarial tests run before anything is submitted |
| A privacy hole slips through | Policy in one module; matrix test covers every tool x role x target type |
| Over-engineering | No UI, no model, no framework gymnastics; small readable files |
| Misreading hidden-test expectations | Treat `sample_calls.json` as ground truth, write every assumption in the README |
| Can’t explain generated code | Read and run everything yourself; keep modules small enough to walk through |

## 15. Definition of done

- [ ] All eight tools implemented; sample calls reproduce exactly
- [ ] `GET /tools` descriptions written for a model, schemas match validators
- [ ] `POST /reset` restores data and clears `actions_log.jsonl`
- [ ] Privacy matrix and sequence tests pass from a clean clone
- [ ] Each confirmed data quirk has a named test
- [ ] README is one page: run command, data findings, decisions
- [ ] Service starts with one command
- [ ] Repo link emailed in reply to the assignment email
