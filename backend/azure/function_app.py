"""Azure Functions entry point (Python v2 programming model).

HTTP  : one catch-all route; azure_http maps it onto the same handlers the AWS build uses.
Queue : blob-events  (Event Grid -> queue, like S3 -> SQS)  starts a run; pipeline  runs the steps.
Timer : hourly deadline reminders.
"""
import json
import logging
import os

import azure.functions as func

import azure_http
import pipeline_runner
from cloudstream import config
from handlers import assignments, authsvc, grading, insights, pipeline, public, reminders, submissions, telegram, users

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
log = logging.getLogger()

ROUTER = azure_http.Router({
    "authsvc": authsvc.handler, "users": users.handler, "assignments": assignments.handler,
    "submissions": submissions.handler, "grading": grading.handler, "insights": insights.handler,
    "telegram": telegram.handler, "public": public.handler, "reminders": reminders._api,
})


@app.route(route="{*path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def api(req: func.HttpRequest) -> func.HttpResponse:
    host = req.headers.get("x-forwarded-host") or req.headers.get("host", "")
    result = azure_http.dispatch(
        ROUTER, req.method, "/" + (req.route_params.get("path") or ""), dict(req.headers), dict(req.params),
        req.get_body(), host, authsvc.verify_token,
    )
    return func.HttpResponse(result["body"], status_code=result["statusCode"], headers=result.get("headers"))


@app.queue_trigger(arg_name="msg", queue_name="blob-events", connection="STORAGE_CONNECTION")
def on_blob_created(msg: func.QueueMessage) -> None:
    """A file landed in the incoming container. Errors raise, so the queue retries, then poisons the message."""
    for ev in pipeline_runner.parse_blob_events(msg.get_body().decode("utf-8")):
        if ev["container"] != config.INCOMING_BUCKET:
            continue
        pipeline._start_one(ev["container"], ev["key"], ev["eventTime"], ev["size"])


@app.queue_trigger(arg_name="msg", queue_name="pipeline", connection="STORAGE_CONNECTION")
def run_pipeline(msg: func.QueueMessage) -> None:
    job = json.loads(msg.get_body().decode("utf-8"))
    log.info("Pipeline run %s", job.get("name"))
    pipeline_runner.run(pipeline, job["input"])


@app.timer_trigger(arg_name="timer", schedule="0 0 * * * *", run_on_startup=False)
def hourly_reminders(timer: func.TimerRequest) -> None:
    reminders.scheduled({}, None)
