"""Grading: save and release marks, export results (CSV or a ZIP of every PDF), integrity report."""
import csv
import io
import json
import os
import re
import tempfile
import zipfile

from cloudstream import ai, auth, cloud, config, db, ids, ledger, subs
from cloudstream.http import bad_request, body, not_found, path, raw, router


def save_grade(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    student_id = path(event, "studentId")
    if not db.get_membership(assignment["classId"], student_id):
        raise not_found("That student is not in this class.")

    data = body(event)
    max_marks = int(assignment.get("maxMarks", 10))
    criteria_in = data.get("criteria") or []
    criteria = []
    rubric = {r["criterion"]: int(r["marks"]) for r in assignment.get("rubric", [])}
    for row in criteria_in:
        name = str(row.get("criterion", "")).strip()
        if name not in rubric:
            raise bad_request(f"Unknown rubric criterion: {name}")
        marks = float(row.get("marks", 0))
        if not 0 <= marks <= rubric[name]:
            raise bad_request(f"Marks for {name} must be between 0 and {rubric[name]}.")
        criteria.append({"criterion": name, "marks": marks, "comment": str(row.get("comment", ""))[:1000]})

    if criteria:
        marks_total = sum(r["marks"] for r in criteria)
    else:
        try:
            marks_total = float(data.get("marks"))
        except (TypeError, ValueError) as exc:
            raise bad_request("Enter marks for this submission.") from exc
    if not 0 <= marks_total <= max_marks:
        raise bad_request(f"Marks must be between 0 and {max_marks}.")

    # Late penalty: a flat percentage of the marks earned, taken off when the student's latest
    # accepted upload was late. The teacher's raw marks are kept so the deduction stays visible.
    raw_marks = marks_total
    penalty_marks = 0.0
    pct = int(assignment.get("latePenaltyPercent", 0) or 0)
    if pct:
        grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"]))
        latest = (grouped.get(student_id) or {}).get("latest")
        if latest and latest.get("late") and latest.get("pipelineStatus") != "REJECTED":
            penalty_marks = round(raw_marks * pct / 100, 2)
            marks_total = round(raw_marks - penalty_marks, 2)

    key = {"assignmentId": assignment["assignmentId"], "sk": ids.grade_sk(student_id)}
    existing = db.get(db.submissions(), key) or {}
    item = {
        **key,
        "studentId": student_id,
        "marks": _num(marks_total),
        "rawMarks": _num(raw_marks) if penalty_marks else None,
        "latePenalty": _num(penalty_marks) if penalty_marks else None,
        "criteria": [{**r, "marks": _num(r["marks"])} for r in criteria],
        "feedback": str(data.get("feedback", "")).strip()[:4000],
        "gradedBy": c.sub,
        "updatedAt": ids.now_iso(),
        "releasedAt": existing.get("releasedAt"),
    }
    if data.get("release"):
        item["releasedAt"] = ids.now_iso()
    elif data.get("release") is False:
        item["releasedAt"] = None
    db.submissions().put({k: v for k, v in item.items() if v is not None})
    return subs.public_grade(item, for_student=False)


def _num(value: float):
    from decimal import Decimal

    return Decimal(str(round(float(value), 2)))


def _results_csv(assignment) -> tuple[str, str, dict]:
    """The results table for one assignment, plus each student's latest submission (for the ZIP)."""
    grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"]))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Name", "Email", "Status", "Submitted at (UTC)", "Late", "Minutes late", "Version",
                     "Receipt ID", "SHA-256", "Marks", "Max marks", "Released"])
    latest_by_student = {}
    for m in sorted(db.class_roster(assignment["classId"]), key=lambda x: x.get("name", "")):
        if m.get("role") != "student":
            continue
        entry = grouped.get(m["userId"], {"latest": None, "grade": None})
        latest, grade = entry["latest"], entry["grade"]
        if latest:
            latest_by_student[m["userId"]] = {**latest, "name": m.get("name", "")}
        writer.writerow([
            m.get("name", ""), m.get("email", ""),
            latest.get("pipelineStatus", "") if latest else "PENDING",
            latest.get("receivedAt", "") if latest else "",
            "yes" if latest and latest.get("late") else "no" if latest else "",
            latest.get("minutesLate", "") if latest else "",
            latest.get("version", "") if latest else "",
            latest.get("receiptId", "") if latest else "",
            latest.get("sha256", "") if latest else "",
            grade.get("marks", "") if grade else "",
            assignment.get("maxMarks", ""),
            "yes" if grade and grade.get("releasedAt") else "no",
        ])
    return buf.getvalue(), _safe(assignment["title"]), latest_by_student


def _safe(text: str, limit: int = 40) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:limit] or "file"


def export_csv(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    text, base, _ = _results_csv(assignment)
    return raw(text, "text/csv; charset=utf-8",
               headers={"Content-Disposition": f'attachment; filename="{base}_results.csv"'})


ARCHIVED_STATES = {"CHECKED", "RECORDED", "ANALYSED"}
ZIP_URL_TTL_SECONDS = 600


def export_zip(event):
    """Every student's latest archived PDF plus the results CSV, as one ZIP behind a 10-minute link.

    Files are read from the locked archive, never from the upload bucket, so the ZIP holds exactly
    the bytes whose SHA-256 is on each student's receipt.
    """
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    text, base, latest = _results_csv(assignment)
    files = 0
    with tempfile.NamedTemporaryFile(suffix=".zip", dir=tempfile.gettempdir(), delete=False) as tmp:
        tmp_path = tmp.name
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{base}_results.csv", text)
            used = set()
            for sid, item in sorted(latest.items(), key=lambda kv: kv[1]["name"]):
                if item.get("pipelineStatus") not in ARCHIVED_STATES or not item.get("archiveKey"):
                    continue
                name = f"{_safe(item['name'] or sid, 60)}_v{int(item['version']):03d}.pdf"
                if name in used:
                    name = f"{name[:-4]}_{sid[:6]}.pdf"
                used.add(name)
                with zf.open(name, "w") as dest:
                    for chunk in cloud.stream_blob(config.ARCHIVE_BUCKET, item["archiveKey"]):
                        dest.write(chunk)
                files += 1
        key = f"exports/{assignment['assignmentId']}/{ids.now_iso().replace(':', '')}_{base}.zip"
        cloud.upload_file(tmp_path, config.ARTIFACTS_BUCKET, key, "application/zip")
    finally:
        os.remove(tmp_path)

    url = cloud.presign_download(config.ARTIFACTS_BUCKET, key, ZIP_URL_TTL_SECONDS, f"{base}_submissions.zip")
    return {"url": url, "files": files, "expiresIn": ZIP_URL_TTL_SECONDS}


def _vector(assignment_id: str, student_id: str):
    try:
        return json.loads(cloud.get_blob(config.ARTIFACTS_BUCKET, f"emb/{assignment_id}/{student_id}.json"))["vector"]
    except cloud.BlobMissing:
        return None


def integrity(event):
    """Everything a teacher needs to check honesty for one assignment, in one call."""
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    aid = assignment["assignmentId"]
    grouped = subs.group_by_student(subs.load_assignment_items(aid))
    names = {m["userId"]: m.get("name", "") for m in db.class_roster(assignment["classId"])}

    injections, vectors, ai_status = [], {}, {}
    for sid, entry in grouped.items():
        latest = entry["latest"]
        if not latest or latest.get("pipelineStatus") == "REJECTED":
            continue
        info = latest.get("ai") or {}
        ai_status[info.get("status", "pending")] = ai_status.get(info.get("status", "pending"), 0) + 1
        inj = info.get("injection") or {}
        if inj.get("flag"):
            injections.append({
                "studentId": sid, "name": names.get(sid, ""), "version": int(latest["version"]),
                "evidence": inj.get("evidence", []), "source": inj.get("source", ""),
            })
        vec = _vector(aid, sid)
        if vec:
            vectors[sid] = vec

    pairs, all_scores = [], []
    ids_ = sorted(vectors)
    for i, a in enumerate(ids_):
        for b in ids_[i + 1:]:
            score = ai.cosine(vectors[a], vectors[b])
            all_scores.append(score)
            level = ai.similarity_level(score)
            if level != "none":
                pairs.append({"a": {"studentId": a, "name": names.get(a, "")},
                              "b": {"studentId": b, "name": names.get(b, "")},
                              "score": round(score, 4), "level": level})
    pairs.sort(key=lambda p: p["score"], reverse=True)

    chain = ledger.verify_chain(ledger.load_chain(assignment["classId"]))
    return {
        "pairs": pairs[:25],
        "injections": injections,
        "ledger": {"intact": chain["intact"], "length": chain["length"], "brokenAt": chain.get("brokenAt")},
        "aiStatus": ai_status,
        "comparedCount": len(vectors),
        # Typical similarity between two answers in this class: answers to the same questions are never 0%.
        "baseline": round(sorted(all_scores)[len(all_scores) // 2], 4) if all_scores else None,
        "thresholds": ai.similarity_thresholds(),
    }


handler = router(
    {
        "PUT /submissions/{assignmentId}/{studentId}/grade": save_grade,
        "GET /assignments/{assignmentId}/export.csv": export_csv,
        "POST /assignments/{assignmentId}/export.zip": export_zip,
        "GET /assignments/{assignmentId}/integrity": integrity,
    }
)
