"""Check an AWS account can run CloudStream before deploying anything.

Checks: credentials and region, whether it looks like an AWS Academy lab (which usually can't create
IAM roles or Cognito pools), Cognito, Step Functions, and Bedrock access to the two models we use.
Prints a short report and, on the last line, the AI provider to deploy with:  AI_PROVIDER=bedrock|gemini|off

Usage:  python scripts/preflight.py [--region ap-south-1] [--chat-model apac.amazon.nova-lite-v1:0]
"""
import argparse
import json
import sys

import boto3
from botocore.exceptions import ClientError, NoCredentialsError

ok_count, problems = 0, []


def line(status, name, detail=""):
    global ok_count
    colour = {"OK": "\033[32m", "FAIL": "\033[31m", "WARN": "\033[33m"}[status]
    print(f"  {colour}{status:4}\033[0m  {name}" + (f"  ({detail})" if detail else ""))
    if status == "OK":
        ok_count += 1
    elif status == "FAIL":
        problems.append(name)


def code(exc):
    return exc.response.get("Error", {}).get("Code", "") if isinstance(exc, ClientError) else type(exc).__name__


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="ap-south-1")
    ap.add_argument("--chat-model", default="apac.amazon.nova-lite-v1:0")
    ap.add_argument("--embed-model", default="amazon.titan-embed-text-v2:0")
    args = ap.parse_args()
    session = boto3.Session(region_name=args.region)
    print(f"\nPreflight for region {args.region}\n")

    try:
        ident = session.client("sts").get_caller_identity()
    except (NoCredentialsError, ClientError) as exc:
        line("FAIL", "AWS credentials", f"{code(exc)}: run 'aws configure' first")
        print("\nAI_PROVIDER=off")
        sys.exit(1)
    arn = ident["Arn"]
    line("OK", "AWS credentials", f"account {ident['Account']}, {arn.split(':')[-1]}")
    if "voclabs" in arn or "LabRole" in arn or "vocareum" in arn.lower():
        line("WARN", "This looks like an AWS Academy lab account",
             "these often block IAM role creation and Cognito; a personal account is safer")

    try:
        session.client("cognito-idp").list_user_pools(MaxResults=1)
        line("OK", "Cognito")
    except ClientError as exc:
        line("FAIL", "Cognito", code(exc))
    try:
        session.client("stepfunctions").list_state_machines(maxResults=1)
        line("OK", "Step Functions")
    except ClientError as exc:
        line("FAIL", "Step Functions", code(exc))
    try:
        session.client("iam").get_account_summary()
        line("OK", "IAM (needed to create Lambda roles)")
    except ClientError as exc:
        line("WARN", "IAM read denied", f"{code(exc)}: role creation may also be blocked")

    br = session.client("bedrock-runtime")
    chat_ok = embed_ok = False
    try:
        br.converse(modelId=args.chat_model, messages=[{"role": "user", "content": [{"text": "Reply with OK"}]}],
                    inferenceConfig={"maxTokens": 5})
        chat_ok = True
        line("OK", f"Bedrock chat model {args.chat_model}")
    except ClientError as exc:
        line("WARN", f"Bedrock chat model {args.chat_model}",
             f"{code(exc)}: enable it under Bedrock > Model access in {args.region}")
    try:
        br.invoke_model(modelId=args.embed_model, body=json.dumps({"inputText": "hello"}))
        embed_ok = True
        line("OK", f"Bedrock embeddings {args.embed_model}")
    except ClientError as exc:
        line("WARN", f"Bedrock embeddings {args.embed_model}", f"{code(exc)}: enable it under Bedrock > Model access")

    provider = "bedrock" if chat_ok and embed_ok else "off"
    if provider == "off":
        try:
            session.client("ssm").get_parameter(Name="/cloudstream/gemini-api-key", WithDecryption=False)
            provider = "gemini"
            line("OK", "Gemini key found in SSM", "will use Gemini instead of Bedrock")
        except ClientError:
            line("WARN", "AI features will be off",
                 "the hidden-instruction scan still works; enable Bedrock or store a Gemini key to turn AI on")

    print(f"\n{ok_count} checks OK, {len(problems)} blocking problems")
    print(f"AI_PROVIDER={provider}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
