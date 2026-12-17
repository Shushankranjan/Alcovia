"""Report data risks without changing the source files. Run: python3 scripts/audit_data.py"""

import json
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
data = {path.stem: json.loads(path.read_text()) for path in DATA.glob("*.json")}
students = {s["student_id"]: s for s in data["students"]}
now = datetime.fromisoformat(data["meta"]["now"])


def report(label, values):
    if values:
        print(f"{label}: {values}")


for table, key in [("students", "student_id"), ("parents", "parent_id"),
                   ("coaches", "coach_id"), ("sessions", "session_id"),
                   ("progress_logs", "log_id"), ("faqs", "faq_id"),
                   ("roadmaps", "student_id")]:
    counts = Counter(row[key].strip().casefold() for row in data[table])
    report(f"{table} duplicate normalized IDs", [k for k, n in counts.items() if n > 1])

for role in ("parents", "coaches"):
    key = "parent_id" if role == "parents" else "coach_id"
    for person in data[role]:
        linked = set(person["student_ids"])
        reverse = {sid for sid, s in students.items() if
                   (person[key] in s["parent_ids"] if role == "parents"
                    else person[key] == s["coach_id"])}
        report(f"{person[key]} one-sided links", sorted(linked ^ reverse))

names = defaultdict(list)
for student in students.values():
    names[student["name"].strip().casefold().split()[0]].append(student["student_id"])
    if student["name"] != student["name"].strip():
        report("Name has surrounding whitespace", student["student_id"])
report("Shared first names", {k: v for k, v in names.items() if len(v) > 1})
report("Parents with multiple children", [p["parent_id"] for p in data["parents"] if len(p["student_ids"]) > 1])
report("Students with multiple parents", [s["student_id"] for s in students.values() if len(s["parent_ids"]) > 1])
report("Students without a coach", [s["student_id"] for s in students.values() if not s["coach_id"]])

for table in ("sessions", "progress_logs", "roadmaps"):
    for row in data[table]:
        sid = row["student_id"]
        if sid not in students:
            report(f"{table} unknown student reference", (row.get("session_id", row.get("log_id", sid)), sid))

for session in data["sessions"]:
    try:
        start = datetime.fromisoformat(session["start"])
        if start.tzinfo is None:
            report("Session missing timezone", session["session_id"])
        elif (start < now and session["status"] == "scheduled") or (start > now and session["status"] == "completed"):
            report("Session date/status mismatch", (session["session_id"], session["start"], session["status"]))
    except (TypeError, ValueError):
        report("Invalid session date", session["session_id"])
report("Sessions with internal notes", sum(bool(s.get("internal_note")) for s in data["sessions"]))

roadmaps = {r["student_id"]: r for r in data["roadmaps"]}
report("Students without roadmaps", sorted(set(students) - set(roadmaps)))
for roadmap in data["roadmaps"]:
    for goal in roadmap["goals"]:
        if not goal.get("milestones"):
            report("Goal without milestones", goal["goal_id"])
        for milestone in goal.get("milestones", []):
            if milestone.get("status") not in {"done", "in_progress", "not_started"}:
                report("Missing or unusual milestone status", (milestone["milestone_id"], milestone.get("status")))

for entry in data["progress_logs"]:
    raw = entry["date"]
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        try:
            parsed = datetime.strptime(raw, "%d/%m/%Y").date()
            report("Non-ISO progress date", (entry["log_id"], raw))
        except ValueError:
            report("Invalid progress date", (entry["log_id"], raw))
            continue
    if parsed > now.date():
        report("Future progress entry", entry["log_id"])

questions = defaultdict(list)
for faq in data["faqs"]:
    questions[faq["question"].strip().casefold()].append(faq)
    if faq["audience"] != "all":
        report("Restricted FAQ", (faq["faq_id"], faq["audience"]))
for group in questions.values():
    if len({f["answer"] for f in group}) > 1:
        report("Conflicting FAQ answers", [(f["faq_id"], f["updated_at"]) for f in group])
