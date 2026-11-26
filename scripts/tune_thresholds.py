"""Pick copy-detection cut-offs from a real class, then (optionally) apply them to the stack.

Answers to the same questions are always somewhat similar, so fixed cut-offs either flag the whole
class or nobody. This reads the stored embeddings for one assignment, measures the normal spread
between students, and sets the cut-offs well above it:

  review = the higher of (95th percentile of all pairs) and (median + 6 x MAD), rounded up
  flag   = review + 0.04 (at most 0.99)

Copied pairs are outliers far above the class, so they still stand out.

Usage:
  python scripts/tune_thresholds.py                       # busiest assignment, report only
  python scripts/tune_thresholds.py --assignment-id ID
  python scripts/tune_thresholds.py --apply               # also update the stack (no rebuild needed)
"""
import argparse
import json
import math
import sys
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Key

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stack import outputs, resource  # noqa: E402


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def percentile(sorted_values, q):
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (k - lo)


def propose(scores):
    """Return (review, flag, stats) for a list of pairwise similarity scores."""
    s = sorted(scores)
    median = percentile(s, 0.5)
    mad = percentile(sorted(abs(x - median) for x in s), 0.5)
    p95 = percentile(s, 0.95)
    review = max(p95, median + 6 * mad, 0.80)
    review = min(math.ceil(review * 100) / 100, 0.95)
    flag = min(round(review + 0.04, 2), 0.99)
    return review, flag, {"pairs": len(s), "median": median, "mad": mad, "p95": p95, "max": s[-1] if s else 0}


def load_vectors(s3, bucket, assignment_id):
    vectors = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"emb/{assignment_id}/"):
        for obj in page.get("Contents", []):
            sid = obj["Key"].rsplit("/", 1)[-1].removesuffix(".json")
            vectors[sid] = json.loads(s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read())["vector"]
    return vectors


def busiest_assignment(s3, bucket):
    counts = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="emb/"):
        for obj in page.get("Contents", []):
            aid = obj["Key"].split("/")[1]
            counts[aid] = counts.get(aid, 0) + 1
    return max(counts, key=counts.get) if counts else None


def names_for(stack, assignment_id):
    ddb = boto3.resource("dynamodb")
    found = ddb.Table(resource(stack, "AssignmentsTable")).query(
        IndexName="byId", KeyConditionExpression=Key("assignmentId").eq(assignment_id))["Items"]
    if not found:
        return {}, assignment_id
    members = ddb.Table(resource(stack, "MembersTable")).query(
        KeyConditionExpression=Key("classId").eq(found[0]["classId"]))["Items"]
    return {m["userId"]: m.get("name", m["userId"][:8]) for m in members}, found[0].get("title", assignment_id)


def apply(stack, review, flag):
    cfn = boto3.client("cloudformation")
    params = cfn.describe_stacks(StackName=stack)["Stacks"][0]["Parameters"]
    new = []
    for p in params:
        key = p["ParameterKey"]
        if key == "SimilarityReviewThreshold":
            new.append({"ParameterKey": key, "ParameterValue": f"{review:.2f}"})
        elif key == "SimilarityFlagThreshold":
            new.append({"ParameterKey": key, "ParameterValue": f"{flag:.2f}"})
        else:
            new.append({"ParameterKey": key, "UsePreviousValue": True})
    cfn.update_stack(StackName=stack, UsePreviousTemplate=True, Parameters=new,
                     Capabilities=["CAPABILITY_IAM", "CAPABILITY_AUTO_EXPAND"])
    print("Updating the stack...")
    cfn.get_waiter("stack_update_complete").wait(StackName=stack, WaiterConfig={"Delay": 10, "MaxAttempts": 60})
    print("Done. New cut-offs apply to the next submissions and to the Integrity tab immediately.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="cloudstream")
    ap.add_argument("--assignment-id")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    bucket = outputs(args.stack).get("ArtifactsBucketName") or resource(args.stack, "ArtifactsBucket")
    s3 = boto3.client("s3")
    aid = args.assignment_id or busiest_assignment(s3, bucket)
    if not aid:
        sys.exit("No embeddings yet. Seed the demo class (or wait for submissions) with AI turned on.")
    vectors = load_vectors(s3, bucket, aid)
    if len(vectors) < 6:
        sys.exit(f"Only {len(vectors)} submissions have embeddings; need at least 6 for a useful baseline.")
    names, title = names_for(args.stack, aid)

    ids = sorted(vectors)
    pairs = [(cosine(vectors[a], vectors[b]), a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
    review, flag, st = propose([p[0] for p in pairs])
    pairs.sort(reverse=True)

    print(f"\n{title}: {len(vectors)} submissions, {st['pairs']} pairs")
    print(f"  typical similarity (median) {st['median']:.3f}, spread (MAD) {st['mad']:.3f}, "
          f"95th percentile {st['p95']:.3f}, highest {st['max']:.3f}")
    print(f"\nProposed cut-offs: review at {review:.2f}, flag at {flag:.2f}\n")
    print("Most similar pairs:")
    for score, a, b in pairs[:8]:
        tag = "FLAG  " if score >= flag else "review" if score >= review else "      "
        print(f"  {tag} {score:.3f}  {names.get(a, a[:8])}  /  {names.get(b, b[:8])}")
    flagged = sum(1 for p in pairs if p[0] >= flag)
    reviewed = sum(1 for p in pairs if review <= p[0] < flag)
    print(f"\nWith these cut-offs: {flagged} pair(s) flagged, {reviewed} to review.")

    if args.apply:
        apply(args.stack, review, flag)
    else:
        print("Run again with --apply to set them on the stack.")


if __name__ == "__main__":
    main()
