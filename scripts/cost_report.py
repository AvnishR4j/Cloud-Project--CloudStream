"""Measure what one submission costs, from real usage in CloudWatch, times AWS list prices.

Run it after a load test (scripts/loadtest_pipeline.py). It reads, for the time window you give:
pipeline executions (the number of submissions), Lambda invocations and GB-seconds per function,
Step Functions state transitions (counted from a sample of execution histories), DynamoDB capacity
used, SQS requests and Bedrock tokens. S3 request counts aren't in CloudWatch by default, so they are
counted from the pipeline's code path (fixed per submission).

Prices are list prices in USD and change over time: check https://aws.amazon.com/pricing/ for your
region and edit PRICES below before quoting the figure. Free-tier allowances are ignored on purpose,
so the number is what it would cost at scale.

Usage:
  python scripts/cost_report.py --minutes 30          # the last 30 minutes
  python scripts/cost_report.py --start 2026-11-25T10:00 --end 2026-11-25T10:30   (UTC)
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stack import outputs, resource  # noqa: E402

PRICES = {  # USD, list prices; edit for your region
    "lambda_request": 0.20 / 1_000_000,
    "lambda_gb_s_arm": 0.0000133334,
    "sfn_transition": 0.025 / 1000,
    "ddb_write_unit": 0.625 / 1_000_000,
    "ddb_read_unit": 0.125 / 1_000_000,
    "sqs_request": 0.40 / 1_000_000,
    "s3_put": 0.005 / 1000,
    "s3_get": 0.0004 / 1000,
    "bedrock_chat_in_1k": 0.00006,   # Amazon Nova Lite
    "bedrock_chat_out_1k": 0.00024,
    "bedrock_embed_in_1k": 0.00002,  # Titan Text Embeddings V2
    "ses_email": 0.10 / 1000,
}
S3_PER_SUBMISSION = {"put": 5, "get": 6}  # upload, archive copy, text, embedding, receipt fields / reads in steps
PIPELINE_FUNCTIONS = ["StartPipelineFn", "ValidateFn", "HashExtractFn", "LedgerFn", "ReceiptFn",
                      "AiReviewFn", "SimilarityFn", "FinalizeFn", "RejectFn"]
TABLES = ["SubmissionsTable", "LedgerTable", "AssignmentsTable", "MembersTable", "UsersTable", "ClassesTable"]


def metric_sum(cw, namespace, name, dims, start, end):
    res = cw.get_metric_statistics(Namespace=namespace, MetricName=name, Dimensions=dims,
                                   StartTime=start, EndTime=end, Statistics=["Sum"],
                                   Period=max(60, -(-int((end - start).total_seconds()) // 1440 // 60) * 60))
    return sum(p["Sum"] for p in res["Datapoints"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="cloudstream")
    ap.add_argument("--minutes", type=int, default=30)
    ap.add_argument("--start")
    ap.add_argument("--end")
    args = ap.parse_args()

    end = datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc) if args.end else datetime.now(timezone.utc)
    start = (datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc) if args.start
             else end - timedelta(minutes=args.minutes))
    cw, lam, sfn = boto3.client("cloudwatch"), boto3.client("lambda"), boto3.client("stepfunctions")
    out = outputs(args.stack)
    sm_arn = out["StateMachineArn"]

    sm_dims = [{"Name": "StateMachineArn", "Value": sm_arn}]
    submissions = metric_sum(cw, "AWS/States", "ExecutionsStarted", sm_dims, start, end)
    if not submissions:
        sys.exit("No pipeline executions in that window. Run a load test first, or widen --minutes.")

    cost, rows = {}, []

    # Lambda
    invocations = gb_s = 0.0
    for logical in PIPELINE_FUNCTIONS:
        name = resource(args.stack, logical)
        dims = [{"Name": "FunctionName", "Value": name}]
        inv = metric_sum(cw, "AWS/Lambda", "Invocations", dims, start, end)
        dur_ms = metric_sum(cw, "AWS/Lambda", "Duration", dims, start, end)
        mem = lam.get_function_configuration(FunctionName=name)["MemorySize"]
        invocations += inv
        gb_s += dur_ms / 1000 * mem / 1024
        rows.append((logical, int(inv), dur_ms / max(inv, 1)))
    cost["Lambda"] = invocations * PRICES["lambda_request"] + gb_s * PRICES["lambda_gb_s_arm"]

    # Step Functions: transitions per execution, from a sample
    execs = sfn.list_executions(stateMachineArn=sm_arn, maxResults=20)["executions"]
    per_exec = []
    for e in execs[:10]:
        hist = sfn.get_execution_history(executionArn=e["executionArn"], maxResults=1000)["events"]
        per_exec.append(sum(1 for h in hist if h["type"].endswith("StateEntered")) + 1)
    transitions_each = sum(per_exec) / len(per_exec) if per_exec else 12
    cost["Step Functions"] = submissions * transitions_each * PRICES["sfn_transition"]

    # DynamoDB
    wcu = rcu = 0.0
    for logical in TABLES:
        dims = [{"Name": "TableName", "Value": resource(args.stack, logical)}]
        wcu += metric_sum(cw, "AWS/DynamoDB", "ConsumedWriteCapacityUnits", dims, start, end)
        rcu += metric_sum(cw, "AWS/DynamoDB", "ConsumedReadCapacityUnits", dims, start, end)
    cost["DynamoDB"] = wcu * PRICES["ddb_write_unit"] + rcu * PRICES["ddb_read_unit"]

    # SQS
    qname = resource(args.stack, "PipelineQueue").rsplit("/", 1)[-1]
    qd = [{"Name": "QueueName", "Value": qname}]
    sqs_req = sum(metric_sum(cw, "AWS/SQS", m, qd, start, end)
                  for m in ("NumberOfMessagesSent", "NumberOfMessagesReceived", "NumberOfMessagesDeleted",
                            "NumberOfEmptyReceives"))
    cost["SQS"] = sqs_req * PRICES["sqs_request"]

    # S3 (fixed per submission)
    cost["S3 requests"] = submissions * (S3_PER_SUBMISSION["put"] * PRICES["s3_put"]
                                         + S3_PER_SUBMISSION["get"] * PRICES["s3_get"])

    # Bedrock
    chat_in = chat_out = embed_in = 0.0
    for m in cw.list_metrics(Namespace="AWS/Bedrock", MetricName="InputTokenCount")["Metrics"]:
        model = next((d["Value"] for d in m["Dimensions"] if d["Name"] == "ModelId"), "")
        tokens = metric_sum(cw, "AWS/Bedrock", "InputTokenCount", m["Dimensions"], start, end)
        if "embed" in model:
            embed_in += tokens
        else:
            chat_in += tokens
            chat_out += metric_sum(cw, "AWS/Bedrock", "OutputTokenCount", m["Dimensions"], start, end)
    cost["Bedrock (AI draft + embeddings)"] = (chat_in / 1000 * PRICES["bedrock_chat_in_1k"]
                                               + chat_out / 1000 * PRICES["bedrock_chat_out_1k"]
                                               + embed_in / 1000 * PRICES["bedrock_embed_in_1k"])

    total = sum(cost.values())
    per = total / submissions
    print(f"\nWindow {start:%Y-%m-%d %H:%M} to {end:%H:%M} UTC: {int(submissions)} submissions\n")
    print(f"  {'Service':34} {'Total USD':>11} {'Per submission':>16}")
    for k, v in sorted(cost.items(), key=lambda kv: -kv[1]):
        print(f"  {k:34} {v:11.5f} {v / submissions:16.7f}")
    print(f"  {'TOTAL':34} {total:11.5f} {per:16.7f}")
    print(f"\n  ≈ USD {per * 1000:.3f} per 1,000 submissions  (≈ ₹{per * 1000 * 84:.2f}; edit the rate if needed)")
    print(f"  A class of 60 students, 10 assignments a term: ≈ USD {per * 600:.4f}")
    print(f"\n  Usage: {int(invocations)} Lambda invocations, {gb_s:.1f} GB-s, "
          f"{transitions_each:.0f} state transitions per submission, {int(wcu)} WCU / {int(rcu)} RCU,")
    print(f"         Bedrock tokens: {int(chat_in)} in / {int(chat_out)} out (chat), {int(embed_in)} (embeddings)")
    print("\n  Lambda per step (invocations, average ms):")
    for logical, inv, avg in rows:
        if inv:
            print(f"    {logical:16} {inv:6d} {avg:8.0f} ms")
    print("\nPrices are list prices from the PRICES table in this script; free tier not applied.")


if __name__ == "__main__":
    main()
