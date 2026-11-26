"""Deadline-surge test for the submission pipeline.

Drops N PDFs into the incoming bucket at once (as N students uploading in the last minute would),
then measures how long each takes to be RECORDED in the ledger. Prints numbers for the slides.

Usage (after seed_demo.py, which prints the class and assignment ids):
  python scripts/loadtest_pipeline.py --class-id <id> --assignment-id <id> --count 100
Use a throwaway assignment: this creates real submissions.
"""
import argparse
import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from pdfs import answer_pdf  # noqa: E402

from stack import outputs, resource  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="cloudstream")
    ap.add_argument("--class-id", required=True)
    ap.add_argument("--assignment-id", required=True)
    ap.add_argument("--count", type=int, default=100)
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    bucket = outputs(args.stack)["IncomingBucketName"]
    table = boto3.resource("dynamodb").Table(resource(args.stack, "SubmissionsTable"))
    s3 = boto3.client("s3")
    pdf = answer_pdf("Load test")

    # Synthetic student ids: they are not class members, which is fine for measuring the pipeline.
    students = [f"loadtest-{uuid.uuid4().hex[:12]}" for _ in range(args.count)]
    sent_at = {}

    def upload(sid):
        key = f"submissions/{args.class_id}/{args.assignment_id}/{sid}/v001.pdf"
        sent_at[sid] = time.time()
        s3.put_object(Bucket=bucket, Key=key, Body=pdf, ContentType="application/pdf")

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=50) as pool:
        list(pool.map(upload, students))
    upload_secs = time.time() - t0
    print(f"Uploaded {args.count} PDFs in {upload_secs:.1f} s")

    done = {}
    while len(done) < args.count and time.time() - t0 < args.timeout:
        for sid in students:
            if sid in done:
                continue
            item = table.get_item(Key={"assignmentId": args.assignment_id, "sk": f"{sid}#v001"}).get("Item")
            if item and item.get("pipelineStatus") in ("RECORDED", "ANALYSED"):
                done[sid] = time.time() - sent_at[sid]
        print(f"  {len(done)}/{args.count} recorded after {time.time() - t0:.0f} s", end="\r")
        time.sleep(2)

    print()
    if not done:
        raise SystemExit("Nothing was recorded. Check the pipeline in the Step Functions console.")
    lat = sorted(done.values())
    p95 = lat[max(0, int(len(lat) * 0.95) - 1)]
    print(f"Recorded:            {len(done)}/{args.count}")
    print(f"Upload to recorded:  median {statistics.median(lat):.1f} s, p95 {p95:.1f} s, max {lat[-1]:.1f} s")
    print(f"Whole surge cleared: {max(sent_at[s] + done[s] for s in done) - t0:.1f} s after the first upload")
    print(f"Finished at {datetime.now():%H:%M:%S}. Screenshot the CloudWatch dashboard now (stack output DashboardUrl).")


if __name__ == "__main__":
    main()
