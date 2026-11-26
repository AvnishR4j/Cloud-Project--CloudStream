"""End-to-end check of a deployed CloudStream on Azure, through the public API, like a real user.

It signs in as the teacher (creating the account the first time, if the email is in TEACHER_EMAILS), signs up a
throwaway student, makes a class and an assignment, uploads a PDF with a SAS URL, waits for the pipeline, then
checks the receipt, public verification, grading and release, integrity, both exports, the calendar feed and the
website. Every step prints PASS / FAIL / WARN; the exit code is non-zero if anything failed.

Usage:
  python scripts/smoke_azure.py --api https://<app>.azurewebsites.net --site https://<account>.z13.web.core.windows.net \
      --teacher-email you@example.com --teacher-password '...'
The "[smoke test] ..." class stays in the teacher's account afterwards (there is no delete endpoint).
"""
import argparse
import hashlib
import io
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from pdfs import answer_pdf

RESULTS = []


def report(name, status, detail=""):
    RESULTS.append((name, status, detail))
    colour = {"PASS": "\033[32m", "FAIL": "\033[31m", "WARN": "\033[33m"}[status]
    print(f"  {colour}{status:4}\033[0m  {name}" + (f"  ({detail})" if detail else ""), flush=True)


class Api:
    def __init__(self, base, token=None):
        self.base, self.token = base.rstrip("/"), token

    def call(self, method, route, body=None, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + route, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                payload = res.read()
                return res.status, (payload if raw else json.loads(payload or b"{}").get("data"))
        except urllib.error.HTTPError as exc:
            text = exc.read().decode(errors="replace")
            try:
                return exc.code, json.loads(text)
            except ValueError:
                return exc.code, text


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as res:
        return res.status, res.read()


def sas_put(ticket, data: bytes):
    req = urllib.request.Request(ticket["url"], data=data, method="PUT", headers=ticket["headers"])
    with urllib.request.urlopen(req, timeout=60) as res:
        return res.status


def auth(base, email, password, name=None):
    """Sign in; if the account doesn't exist yet and a name is given, sign up."""
    api = Api(base)
    status, out = api.call("POST", "/auth/login", {"email": email, "password": password})
    if status != 200 and name:
        status, out = api.call("POST", "/auth/signup", {"email": email, "password": password, "name": name})
    if status != 200:
        raise SystemExit(f"Could not sign in as {email}: HTTP {status} {out}")
    return out["token"], out["user"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--site", default="")
    ap.add_argument("--teacher-email", required=True)
    ap.add_argument("--teacher-password", required=True)
    ap.add_argument("--timeout", type=int, default=180, help="Seconds to wait for the pipeline")
    args = ap.parse_args()

    api_url = args.api.rstrip("/")
    tag = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    s_email, s_pass = f"smoke-student-{tag}@example.com", "Smoke" + uuid.uuid4().hex[:8] + "9a"

    print(f"\nCloudStream (Azure) smoke test against {api_url}\n")
    try:
        t_token, t_user = auth(api_url, args.teacher_email, args.teacher_password, "Teacher")
        s_token, s_user = auth(api_url, s_email, s_pass, "Smoke Student")
        teacher, student = Api(api_url, t_token), Api(api_url, s_token)
        report("Sign-in service (teacher + student)", "PASS" if t_user["role"] == "teacher" else "FAIL",
               f"teacher role = {t_user['role']}" + ("" if t_user["role"] == "teacher" else ": add the email to TEACHER_EMAILS"))
        if t_user["role"] != "teacher":
            raise SystemExit(1)
        s_sub = s_user["userId"]

        status, _ = Api(api_url).call("GET", "/me")
        report("Requests without a token are refused", "PASS" if status == 401 else "FAIL", f"HTTP {status}")
        status, me = student.call("GET", "/me")
        report("GET /me", "PASS" if status == 200 and me["role"] == "student" else "FAIL", f"HTTP {status}")

        status, cls = teacher.call("POST", "/classes", {"name": f"[smoke test] {tag}"})
        assert status == 200, cls
        status, _ = student.call("POST", "/classes/join", {"joinCode": cls["joinCode"]})
        report("Create class and join with code", "PASS" if status == 200 else "FAIL", cls["joinCode"])
        status, _ = student.call("POST", f"/classes/{cls['classId']}/assignments", {"title": "x"})
        report("Students can't create assignments", "PASS" if status == 403 else "FAIL", f"HTTP {status}")

        due = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        status, a = teacher.call("POST", f"/classes/{cls['classId']}/assignments", {
            "title": "Smoke test: serverless", "instructions": "Answer all three questions.",
            "dueAt": due, "graceMinutes": 5, "allowLate": True, "maxMarks": 10,
            "rubric": [{"criterion": "Correctness", "marks": 6, "description": "Right"},
                       {"criterion": "Explanation", "marks": 4, "description": "Clear"}],
        })
        assert status == 200, a
        aid = a["assignmentId"]
        report("Create assignment with rubric", "PASS")

        pdf = answer_pdf(f"smoke {tag}")
        local_sha = hashlib.sha256(pdf).hexdigest()
        status, up = student.call("POST", f"/assignments/{aid}/upload-url", {})
        assert status == 200, up
        t0 = time.time()
        status = sas_put(up, pdf)
        report("SAS upload straight to Blob Storage", "PASS" if status in (200, 201) else "FAIL", f"HTTP {status}")

        seen, latest = [], None
        while time.time() - t0 < args.timeout:
            _, mine = student.call("GET", f"/assignments/{aid}/my-submissions")
            versions = (mine or {}).get("versions") or []
            if versions:
                latest = versions[0]
                if not seen or seen[-1][0] != latest["pipelineStatus"]:
                    seen.append((latest["pipelineStatus"], round(time.time() - t0, 1)))
                if latest["pipelineStatus"] in ("ANALYSED", "REJECTED"):
                    break
            time.sleep(2)
        path = " -> ".join(f"{s} {t}s" for s, t in seen)
        done = latest and latest["pipelineStatus"] == "ANALYSED"
        report("Pipeline: Event Grid -> queue -> Functions", "PASS" if done else "FAIL", path or "no submission appeared")
        if not done:
            raise SystemExit(1)
        report("Receipt hash matches the file", "PASS" if latest["sha256"] == local_sha else "FAIL", latest["receiptId"])
        report("Students can't see AI or similarity fields",
               "PASS" if "ai" not in latest and "similarity" not in latest else "FAIL")

        status, v = Api(api_url).call("GET", f"/verify/{latest['receiptId']}")
        ok = status == 200 and v["fileSha256"] == local_sha and v["entryValid"] and v["chain"]["intact"]
        report("Public receipt verification + ledger chain", "PASS" if ok else "FAIL",
               f"seq {v.get('ledgerSeq')}, student shown as {v.get('student')!r}" if status == 200 else f"HTTP {status}")

        status, roster = teacher.call("GET", f"/assignments/{aid}/submissions")
        row = next(r for r in roster["rows"] if r["studentId"] == s_sub)
        ai_status = ((row["latest"] or {}).get("ai") or {}).get("status", "missing")
        report("AI rubric draft", "PASS" if ai_status == "ready" else "WARN",
               "ready" if ai_status == "ready" else f"status {ai_status!r} (AI_PROVIDER=off, or the Gemini key is missing)")
        sim_status = ((row["latest"] or {}).get("similarity") or {}).get("status", "missing")
        report("Similarity embeddings", "PASS" if sim_status == "ready" else "WARN", f"status {sim_status!r}")

        grade = {"criteria": [{"criterion": "Correctness", "marks": 5, "comment": "Good"},
                              {"criterion": "Explanation", "marks": 3.5, "comment": "Mostly clear"}],
                 "feedback": "Smoke test feedback", "release": False}
        teacher.call("PUT", f"/submissions/{aid}/{s_sub}/grade", grade)
        _, mine = student.call("GET", f"/assignments/{aid}/my-submissions")
        hidden = mine["grade"] is None
        teacher.call("PUT", f"/submissions/{aid}/{s_sub}/grade", {**grade, "release": True})
        _, mine = student.call("GET", f"/assignments/{aid}/my-submissions")
        released = (mine["grade"] or {}).get("marks") == 8.5
        report("Grade hidden until released, then visible", "PASS" if hidden and released else "FAIL")

        status, integ = teacher.call("GET", f"/assignments/{aid}/integrity")
        report("Integrity report", "PASS" if status == 200 and integ["ledger"]["intact"] else "FAIL",
               f"ledger length {integ.get('ledger', {}).get('length')}" if status == 200 else f"HTTP {status}")
        status, csv_bytes = teacher.call("GET", f"/assignments/{aid}/export.csv", raw=True)
        report("Export CSV", "PASS" if status == 200 and b"Smoke Student" in csv_bytes else "FAIL")
        status, z = teacher.call("POST", f"/assignments/{aid}/export.zip", {})
        if status == 200:
            _, blob = fetch(z["url"])
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                pdfs = [n for n in zf.namelist() if n.endswith(".pdf")]
                same = bool(pdfs) and hashlib.sha256(zf.read(pdfs[0])).hexdigest() == local_sha
            report("Export ZIP from the immutable archive", "PASS" if same else "FAIL", f"{len(pdfs)} PDF")
        else:
            report("Export ZIP from the immutable archive", "FAIL", f"HTTP {status}")

        _, me = student.call("GET", "/me")
        if me.get("calendarUrl"):
            status, ics = fetch(me["calendarUrl"])
            report("Calendar feed", "PASS" if b"BEGIN:VCALENDAR" in ics and b"Smoke test" in ics else "FAIL")
        else:
            report("Calendar feed", "WARN", "no calendarUrl")

        if args.site:
            site = args.site.rstrip("/")
            status, _ = fetch(site + "/")
            status2, cfg = fetch(site + "/config.json")
            cfg_ok = status2 == 200 and json.loads(cfg).get("apiUrl", "").rstrip("/") == api_url
            report("Website + config.json", "PASS" if status == 200 and cfg_ok else "FAIL",
                   site if cfg_ok else "config.json missing or points elsewhere")
        report("Telegram bot", "PASS" if me.get("telegramAvailable") else "WARN",
               "configured" if me.get("telegramAvailable") else "not set up (optional)")
    except SystemExit:
        pass
    except Exception as exc:  # noqa: BLE001
        report("Unexpected error", "FAIL", repr(exc)[:300])

    fails = [r for r in RESULTS if r[1] == "FAIL"]
    warns = [r for r in RESULTS if r[1] == "WARN"]
    print(f"\n{len(RESULTS) - len(fails) - len(warns)} passed, {len(warns)} warnings, {len(fails)} failed\n")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
