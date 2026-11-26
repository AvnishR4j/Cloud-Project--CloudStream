"""Adapter: Azure Functions HTTP request -> the API Gateway-style event the handlers already understand.

Pure Python (no azure.functions import) so it is unit-tested without the Functions runtime.
"""
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import jwt

# Routes that need no sign-in (everything else requires a valid bearer token).
PUBLIC_ROUTES = {
    "POST /auth/signup", "POST /auth/login", "POST /auth/verify", "POST /auth/resend", "GET /verify/{receiptId}", "GET /calendar/{token}", "POST /telegram/webhook",
}


def _compile(route_key: str) -> Tuple[str, re.Pattern, List[str]]:
    method, template = route_key.split(" ", 1)
    names = re.findall(r"\{(\w+)\}", template)
    pattern = re.compile("^" + re.sub(r"\\\{\w+\\\}", r"([^/]+)", re.escape(template)) + "/?$")
    return method, pattern, names


class Router:
    def __init__(self, handlers: Dict[str, Callable]):
        """handlers: module name -> its `handler` (each with a .routes dict)."""
        self.table: List[Tuple[str, re.Pattern, List[str], str, Callable]] = []
        for handler in handlers.values():
            for route_key in getattr(handler, "routes", {}):
                method, pattern, names = _compile(route_key)
                self.table.append((method, pattern, names, route_key, handler))
        # Static segments before parameterised ones (e.g. /classes/join before /classes/{classId}/...).
        self.table.sort(key=lambda r: r[3].count("{"))

    def match(self, method: str, path: str) -> Optional[Tuple[str, Dict[str, str], Callable]]:
        path = "/" + path.strip("/")
        for m, pattern, names, route_key, handler in self.table:
            if m != method.upper():
                continue
            hit = pattern.match(path)
            if hit:
                return route_key, dict(zip(names, hit.groups())), handler
        return None


def claims_from_header(authorization: str, verify: Callable[[str], dict]) -> Optional[dict]:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        return verify(authorization.split(" ", 1)[1].strip())
    except jwt.InvalidTokenError:
        return None


def build_event(route_key: str, path_params: Dict[str, str], method: str, headers: Dict[str, str], query: Dict[str, str],
                body: bytes, host: str, claims: Optional[dict]) -> Dict[str, Any]:
    ctx: Dict[str, Any] = {"domainName": host}
    if claims is not None:
        ctx["authorizer"] = {"jwt": {"claims": claims}}
    return {
        "routeKey": route_key,
        "pathParameters": path_params,
        "headers": {k.lower(): v for k, v in headers.items()},
        "queryStringParameters": query or {},
        "body": body.decode("utf-8", "replace") if body else None,
        "isBase64Encoded": False,
        "requestContext": ctx,
    }


def error_response(status: int, code: str, message: str) -> Dict[str, Any]:
    import json

    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": {"code": code, "message": message}})}


def dispatch(router: Router, method: str, path: str, headers: Dict[str, str], query: Dict[str, str], body: bytes,
             host: str, verify: Callable[[str], dict]) -> Dict[str, Any]:
    """Run one HTTP request through the matching handler. Returns {statusCode, headers, body}."""
    found = router.match(method, path)
    if not found:
        return error_response(404, "not_found", f"No route for {method.upper()} {path}")
    route_key, params, handler = found
    claims = None
    if route_key not in PUBLIC_ROUTES:
        auth_header = next((v for k, v in headers.items() if k.lower() == "authorization"), "")
        claims = claims_from_header(auth_header, verify)
        if claims is None:
            return error_response(401, "unauthorized", "Please sign in again.")
    event = build_event(route_key, params, method, headers, query, body, host, claims)
    return handler(event, None)
