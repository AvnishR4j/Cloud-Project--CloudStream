"""Create a teacher account (teachers never sign up publicly).

Usage:
  python scripts/create_teacher.py --stack cloudstream --email ishani@thapar.edu --name "Ishani Rana" --password 'Teach3rPass'
The password is set as permanent, so the teacher can sign in straight away.
"""
import argparse
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from stack import outputs, resource


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="cloudstream")
    ap.add_argument("--email", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--password", required=True, help="At least 8 characters with a lowercase letter and a number")
    args = ap.parse_args()

    pool = outputs(args.stack)["UserPoolId"]
    users_table = resource(args.stack, "UsersTable")
    idp = boto3.client("cognito-idp")

    try:
        idp.admin_create_user(
            UserPoolId=pool,
            Username=args.email,
            UserAttributes=[
                {"Name": "email", "Value": args.email},
                {"Name": "email_verified", "Value": "true"},
                {"Name": "name", "Value": args.name},
            ],
            MessageAction="SUPPRESS",
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "UsernameExistsException":
            raise
        print("User already exists; updating password and group.")

    idp.admin_set_user_password(UserPoolId=pool, Username=args.email, Password=args.password, Permanent=True)
    idp.admin_add_user_to_group(UserPoolId=pool, Username=args.email, GroupName="teacher")
    sub = next(a["Value"] for a in idp.admin_get_user(UserPoolId=pool, Username=args.email)["UserAttributes"] if a["Name"] == "sub")

    boto3.resource("dynamodb").Table(users_table).put_item(
        Item={
            "userId": sub,
            "email": args.email,
            "name": args.name,
            "role": "teacher",
            "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    )
    print(f"Teacher ready: {args.email} (sub {sub})")


if __name__ == "__main__":
    main()
