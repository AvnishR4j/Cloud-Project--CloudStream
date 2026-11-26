"""End-to-end check of a deployed CloudStream stack, through the public API, exactly like a real user.

It creates a throwaway teacher and student, makes a class and an assignment, uploads a PDF with a
presigned POST, waits for the pipeline, then checks the receipt, the public verify page, grading and
release, the integrity report, both exports, the calendar feed and the website. Every step prints
PASS / FAIL / WARN with timings; the exit code is non-zero if anything failed.

Usage:
  python scripts/smoke_test.py                  # stack "cloudstream" in your default region
  python scripts/smoke_test.py --keep           # keep the throwaway accounts afterwards

The class it creates is named "[smoke test] ..."; the two accounts are deleted at the end unless --keep.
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

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdfs import answer_pdf  # noqa: E402
from seed_demo import ensure_user  # noqa: E402
from stack import outputs, resource  # noqa: E402

PASSWORD = "Smoke" + uuid.uuid4().hex[:8] + "9a"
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


def sign_in(idp, client_id, email):
    out = idp.initiate_auth(ClientId=client_id, AuthFlow="USER_PASSWORD_AUTH",
                            AuthParameters={"USERNAME": email, "PASSWORD": PASSWORD})
    return out["AuthenticationResult"]["IdToken"]


def presigned_post(url, fields, data: bytes):
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="answer.pdf"\r\n'
                 f"Content-Type: application/pdf\r\n\r\n".encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(url, data=b"".join(parts), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    with urllib.request.urlopen(req, timeout=60) as res:
        return res.status


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as res:
        return res.status, res.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="cloudstream")
    ap.add_argument("--timeout", type=int, default=180, help="Seconds to wait for the pipeline")
    ap.add_argument("--keep", action="store_true", help="Keep the throwaway accounts")
    args = ap.parse_args()

    out = outputs(args.stack)
    api_url, pool, client_id = out["ApiUrl"], out["UserPoolId"], out["UserPoolClientId"]
    idp = boto3.client("cognito-idp")
    users_table = boto3.resource("dynamodb").Table(resource(args.stack, "UsersTable"))
    tag = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    t_email, s_email = f"smoke-teacher-{tag}@example.com", f"smoke-student-{tag}@example.com"

    print(f"\nCloudStream smoke test against {api_url}\n")
    try:
        # Accounts
        t_sub = ensure_user(idp, pool, t_email, "Smoke Teacher", PASSWORD, "teacher")
        users_table.put_item(Item={"userId": t_sub, "email": t_email, "name": "Smoke Teacher", "role": "teacher"})
        s_sub = ensure_user(idp, pool, s_email, "Smoke Student", PASSWORD, "student")
        users_table.put_item(Item={"userId": s_sub, "email": s_email, "name": "Smoke Student", "role": "student"})
        teacher, student = Api(api_url, sign_in(idp, client_id, t_email)), Api(api_url, sign_in(idp, client_id, s_email))
        report("Cognito sign-in (teacher + student)", "PASS")

        status, me = student.call("GET", "/me")
        report("GET /me", "PASS" if status == 200 and me["role"] == "student" else "FAIL", f"HTTP {status}")

        # Class + assignment
        status, cls = teacher.call("POST", "/classes", {"name": f"[smoke test] {tag}"})
        assert status == 200, cls
        status, joined = student.call("POST", "/classes/join", {"joinCode": cls["joinCode"]})
        report("Create class and join with code", "PASS" if status == 200 else "FAIL", cls["joinCode"])

        status, bad = student.call("POST", f"/classes/{cls['classId']}/assignments", {"title": "x"})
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

        # Upload
        pdf = answer_pdf(f"smoke {tag}")
        local_sha = hashlib.sha256(pdf).hexdigest()
        status, up = student.call("POST", f"/assignments/{aid}/upload-url", {})
        assert status == 200, up
        t0 = time.time()
        status = presigned_post(up["url"], up["fields"], pdf)
        report("Presigned POST straight to S3", "PASS" if status in (200, 204) else "FAIL", f"HTTP {status}")

        # Pipeline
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
            time.sleep(1)
        path = " → ".join(f"{s} {t}s" for s, t in seen)
        done = latest and latest["pipelineStatus"] == "ANALYSED"
        report("Pipeline: S3 → SQS → Step Functions", "PASS" if done else "FAIL", path or "no submission appeared")
        if not done:
            raise SystemExit(1)
        report("Receipt hash matches the file", "PASS" if latest["sha256"] == local_sha else "FAIL", latest["receiptId"])
        report("Students can't see AI or similarity fields",
               "PASS" if "ai" not in latest and "similarity" not in latest else "FAIL")

        # Public verify (no auth)
        status, v = Api(api_url).call("GET", f"/verify/{latest['receiptId']}")
        ok = status == 200 and v["fileSha256"] == local_sha and v["entryValid"] and v["chain"]["intact"]
        report("Public receipt verification + ledger chain", "PASS" if ok else "FAIL",
               f"seq {v.get('ledgerSeq')}, student shown as {v.get('student')!r}" if status == 200 else f"HTTP {status}")

        # Teacher view, AI
        status, roster = teacher.call("GET", f"/assignments/{aid}/submissions")
        row = next(r for r in roster["rows"] if r["studentId"] == s_sub)
        ai_info = (row["latest"] or {}).get("ai") or {}
        ai_status = ai_info.get("status", "missing")
        if ai_status == "ready":
            report("AI rubric draft", "PASS", f"draft {(ai_info.get('draft') or {}).get('draftMarks', '?')}/10")
        elif ai_status == "off":
            report("AI rubric draft", "WARN", "AiProvider=off")
        else:
            report("AI rubric draft", "WARN", f"status {ai_status!r}: check Bedrock model access or the Gemini key")
        sim = (row["latest"] or {}).get("similarity") or {}
        sim_status = sim.get("status", "missing")
        report("Similarity embeddings", "PASS" if sim_status == "ready" else "WARN",
               "Titan embeddings stored" if sim_status == "ready" else f"status {sim_status!r}")

        # Grade + release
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

        # Integrity + exports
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
            report("Export ZIP from the locked archive", "PASS" if same else "FAIL", f"{len(pdfs)} PDF")
        else:
            report("Export ZIP from the locked archive", "FAIL", f"HTTP {status}")

        # Calendar
        _, me = student.call("GET", "/me")
        if me.get("calendarUrl"):
            status, ics = fetch(me["calendarUrl"])
            report("Calendar feed", "PASS" if b"BEGIN:VCALENDAR" in ics and b"Smoke test" in ics else "FAIL")
        else:
            report("Calendar feed", "WARN", "no calendarUrl")

        # Website
        site = out.get("SiteUrl")
        if site:
            status, _ = fetch(site)
            status2, cfg = fetch(site.rstrip("/") + "/config.json")
            cfg_ok = status2 == 200 and json.loads(cfg).get("apiUrl", "").rstrip("/") == api_url.rstrip("/")
            report("Website + config.json on CloudFront", "PASS" if status == 200 and cfg_ok else "FAIL",
                   site if cfg_ok else "config.json missing or points elsewhere: run scripts/deploy_frontend.sh")
        report("Telegram bot", "PASS" if me.get("telegramAvailable") else "WARN",
               "configured" if me.get("telegramAvailable") else "not set up (optional)")
    except SystemExit:
        pass
    except Exception as exc:  # noqa: BLE001 - report and carry on to cleanup
        report("Unexpected error", "FAIL", repr(exc)[:300])
    finally:
        if not args.keep:
            for email in (t_email, s_email):
                try:
                    idp.admin_delete_user(UserPoolId=pool, Username=email)
                except Exception:  # noqa: BLE001
                    pass

    fails = [r for r in RESULTS if r[1] == "FAIL"]
    warns = [r for r in RESULTS if r[1] == "WARN"]
    print(f"\n{len(RESULTS) - len(fails) - len(warns)} passed, {len(warns)} warnings, {len(fails)} failed\n")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
