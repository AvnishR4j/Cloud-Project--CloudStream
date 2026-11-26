"""Caller identity and authorisation checks.

API Gateway's JWT authorizer has already verified the Cognito token. Every Lambda still checks
role and class membership itself (defence in depth).
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List

from . import db
from .http import forbidden, not_found


@dataclass
class Caller:
    sub: str
    email: str
    name: str
    groups: List[str] = field(default_factory=list)

    @property
    def is_teacher(self) -> bool:
        return "teacher" in self.groups


def _parse_groups(value: Any) -> List[str]:
    """HTTP APIs pass array claims as strings such as "[teacher]" or "[a b]"."""
    if isinstance(value, list):
        return [str(v) for v in value]
    if not value:
        return []
    text = str(value).strip().strip("[]")
    return [g.strip().strip('"') for g in text.replace(",", " ").split() if g.strip()]


def caller(event: Dict[str, Any]) -> Caller:
    claims = (
        event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    )
    sub = claims.get("sub")
    if not sub:
        raise forbidden("Please sign in again.")
    return Caller(
        sub=sub,
        email=claims.get("email", ""),
        name=claims.get("name", claims.get("email", "")),
        groups=_parse_groups(claims.get("cognito:groups")),
    )


def require_teacher(c: Caller) -> None:
    if not c.is_teacher:
        raise forbidden("Only teachers can do this.")


def require_class_teacher(c: Caller, class_id: str) -> Dict[str, Any]:
    require_teacher(c)
    cls = db.get(db.classes(), {"classId": class_id})
    if not cls:
        raise not_found("Class not found.")
    if cls.get("teacherId") != c.sub:
        raise forbidden("You don't teach this class.")
    return cls


def require_member(c: Caller, class_id: str) -> Dict[str, Any]:
    membership = db.get_membership(class_id, c.sub)
    if not membership:
        raise forbidden("You are not a member of this class.")
    return membership


def load_assignment_for(c: Caller, assignment_id: str, teacher_only: bool = False) -> Dict[str, Any]:
    assignment = db.get_assignment(assignment_id)
    if not assignment:
        raise not_found("Assignment not found.")
    if teacher_only:
        require_class_teacher(c, assignment["classId"])
    else:
        require_member(c, assignment["classId"])
    return assignment
