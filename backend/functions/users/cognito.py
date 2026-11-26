"""Cognito post-confirmation trigger: every self sign-up becomes a student.

Teachers are created by scripts/create_teacher.py, never through public sign-up.
"""
import boto3

from cloudstream import db, ids

cognito = boto3.client("cognito-idp")


def handler(event, _context):
    if event.get("triggerSource") != "PostConfirmation_ConfirmSignUp":
        return event
    attrs = event["request"]["userAttributes"]

    cognito.admin_add_user_to_group(
        UserPoolId=event["userPoolId"], Username=event["userName"], GroupName="student"
    )
    try:
        db.users().put(
            {
                "userId": attrs["sub"],
                "email": attrs.get("email", ""),
                "name": attrs.get("name") or attrs.get("email", ""),
                "role": "student",
                "calendarToken": ids.new_id() + ids.new_id(),
                "createdAt": ids.now_iso(),
            },
            if_absent=True,
        )
    except db.Conflict:
        pass
    return event
