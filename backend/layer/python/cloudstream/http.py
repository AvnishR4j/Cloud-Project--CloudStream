"""HTTP helpers for API Gateway HTTP API (payload format 2.0)."""
import base64
import json
from decimal import Decimal
from typing import Any, Callable, Dict


class ApiError(Exception):
    """An error whose message is safe to show to the user."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def bad_request(message: str) -> ApiError:
    return ApiError(400, "bad_request", message)


def forbidden(message: str = "You don't have access to this.") -> ApiError:
    return ApiError(403, "forbidden", message)


def not_found(message: str = "Not found.") -> ApiError:
    return ApiError(404, "not_found", message)


def conflict(message: str) -> ApiError:
    return ApiError(409, "conflict", message)


def _default(value: Any):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(f"Not JSON serialisable: {type(value)}")


def to_json(data: Any) -> str:
    return json.dumps(data, default=_default)


def ok(data: Any, status: int = 200) -> Dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": to_json({"data": data}),
    }


def raw(body: str, content_type: str, status: int = 200, headers: Dict[str, str] | None = None):
    return {
        "statusCode": status,
        "headers": {"Content-Type": content_type, **(headers or {})},
        "body": body,
    }


def error(err: ApiError) -> Dict[str, Any]:
    return {
        "statusCode": err.status,
        "headers": {"Content-Type": "application/json"},
        "body": to_json({"error": {"code": err.code, "message": err.message}}),
    }


def body(event: Dict[str, Any]) -> Dict[str, Any]:
    raw_body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw_body = base64.b64decode(raw_body).decode("utf-8")
    try:
        parsed = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise bad_request("The request body is not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise bad_request("The request body must be a JSON object.")
    return parsed


def path(event: Dict[str, Any], name: str) -> str:
    value = (event.get("pathParameters") or {}).get(name)
    if not value:
        raise bad_request(f"Missing path parameter: {name}")
    return value


def router(routes: Dict[str, Callable[[Dict[str, Any]], Any]]):
    """Build a Lambda handler that dispatches on the HTTP API routeKey."""

    def handler(event, _context):
        route = event.get("routeKey", "")
        fn = routes.get(route)
        if fn is None:
            return error(not_found(f"No route for {route}"))
        try:
            result = fn(event)
            if isinstance(result, dict) and "statusCode" in result:
                return result
            return ok(result)
        except ApiError as err:
            return error(err)
        except Exception:  # noqa: BLE001 - last-resort guard, details go to CloudWatch
            import logging
            import traceback

            logging.getLogger().error(traceback.format_exc())
            return error(ApiError(500, "internal", "Something went wrong on our side. Please try again."))

    handler.routes = routes  # lets other hosts (Azure Functions) reuse the same route table
    return handler
