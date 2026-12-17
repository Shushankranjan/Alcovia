# Alcovia tool layer

Run `python3 server.py` (Python 3 standard library); test with `python3 -m unittest discover -s tests`. Data stays in `data/`; `/reset` reloads it and clears the audit log.

## What I found

`S057` is duplicated identically; `S006` is marked scheduled but is in the past. `L010` uses `st003`, three progress dates use day/month/year, and `ST011` has leading name whitespace. Two students share the first name Aarav; `P004` has two children and `ST008` has two parents. `ST015` has no roadmap. `L057` contradicts a completed milestone for `ST002`; both are returned unchanged. Sessions have internal notes; `F020` and `F021` are internal. Rescheduling and refund FAQs have conflicting answers. Run `python3 scripts/audit_data.py` for structural checks.

## Assumptions and decisions

In-memory state uses a lock around mutations. Identity and scope require reciprocal links; IDs are trimmed and uppercased for lookup. Identical duplicate session rows are one session; differing rows with one ID are ambiguous. Session dates determine past/upcoming. All roles can reschedule in scope; only teens and parents can escalate. Both the original and new session time must be at least 12 hours after `meta.json` now; at most three changes per student per calendar month of the action are allowed. Only successful reschedules since startup or reset count. Identical consecutive escalation or feedback from the same caller for the same student returns the existing record without another log entry; the entire reason and summary must match for an escalation. Conflicting FAQs are returned newest first, with the older marked possibly outdated; internal FAQs are coach-only. Unknown tools return `invalid_request` and valid names; an unmatched student name returns an empty list.

## Known limitations

No authentication beyond the supplied identity, persistence across restarts, notifications, or semantic reconciliation of contradictory free text. Time is fixed by `meta.json`. FAQ matching uses a conservative token-overlap heuristic, so some relevant answers may be missed. Session notes are excluded for all roles. State is process-local; do not run multiple service instances against one audit log. The log survives a restart but in-memory IDs and monthly counts restart; disk failures or a crash during an action are not transactionally recoverable.
