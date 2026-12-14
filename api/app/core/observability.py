"""Logs, request IDs, metrics, traces and error tracking.

Everything here is opt-in through settings, so a plain `uvicorn app.main:app` behaves as before:

- Every request gets an ID (the caller's `X-Request-ID`, or a new one). It is sent back in the
  response, stamped on every log line written while handling the request, and shown to users on
  "something went wrong" errors so a support ticket can be matched to the logs.
- One access log line per request, with its route template, status and duration. Health checks are
  logged at DEBUG so the host's health probe doesn't drown everything else.
- `LOG_FORMAT=json` writes one JSON object per line, with the trace ID when tracing is on.
- `OTEL_EXPORTER_OTLP_ENDPOINT` sends OpenTelemetry traces and metrics over OTLP/HTTP, e.g. to
  Grafana Cloud: FastAPI's built-in request spans and `http.server.request.duration` metric,
  SQL spans, and business counters (sign-ups, recharges, revenue, renewals, e-mails).
- `SENTRY_DSN` reports unhandled errors, with the request ID attached, to Sentry.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from opentelemetry import metrics, trace

from app.core.config import Settings

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_QUIET_PATHS = frozenset({"/health", "/health/ready"})

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)

access_log = logging.getLogger("airfone.access")

# Business and HTTP metrics. Until a MeterProvider is set these are no-ops, so recording them
# costs nothing in development and tests.
_meter = metrics.get_meter("airfone")
signups = _meter.create_counter("airfone.signups", description="New customer registrations.")
recharges = _meter.create_counter(
    "airfone.recharges", description="Successful recharges, by plan category."
)
# No unit on purpose: Prometheus-style backends would append an unknown unit to the name.
recharge_revenue = _meter.create_counter(
    "airfone.recharge.revenue", description="Rupees collected, by plan category and source."
)
payment_failures = _meter.create_counter(
    "airfone.payment.failures", description="Declined card payments."
)
renewals = _meter.create_counter(
    "airfone.renewals", description="Auto-renewals run by the scheduled jobs, by outcome."
)
emails = _meter.create_counter(
    "airfone.emails", description="E-mail delivery attempts, by outcome."
)


def current_request_id() -> str | None:
    return request_id_var.get()


def new_request_id(incoming: str | None) -> str:
    """Keep a well-formed caller ID (so a proxy's ID carries through), else make one."""
    if incoming and _VALID_REQUEST_ID.match(incoming):
        return incoming
    return uuid.uuid4().hex


# --- logging ---------------------------------------------------------------------------------


def _with_context(factory: Callable[..., logging.LogRecord]) -> Callable[..., logging.LogRecord]:
    """Wrap the log record factory so every record, whoever logs it and wherever it goes,
    carries request_id, trace_id and span_id."""

    def make(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = factory(*args, **kwargs)
        record.request_id = request_id_var.get() or "-"
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            record.trace_id = format(ctx.trace_id, "032x")
            record.span_id = format(ctx.span_id, "016x")
        else:
            record.trace_id = record.span_id = None
        return record

    make._airfone = True  # type: ignore[attr-defined]
    return make


if not getattr(logging.getLogRecordFactory(), "_airfone", False):
    logging.setLogRecordFactory(_with_context(logging.getLogRecordFactory()))


_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
    "request_id",
    "trace_id",
    "span_id",
    "taskName",
    "color_message",  # uvicorn's copy of the message with terminal colours
}


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Extra fields passed with `extra={...}` are kept."""

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("request_id", "trace_id", "span_id"):
            value = getattr(record, key, None)
            if value and value != "-":
                out[key] = value
        for key, value in vars(record).items():
            if key not in _RESERVED and not key.startswith("_"):
                out[key] = value
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def setup_logging(settings: Settings) -> None:
    """Configure the root logger once; uvicorn's loggers are routed through it."""
    root = logging.getLogger()
    handler = logging.StreamHandler()
    if settings.log_format.lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s",
                defaults={"request_id": "-"},
            )
        )
    for old in list(root.handlers):
        if getattr(old, "_airfone", False):
            root.removeHandler(old)
    handler._airfone = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())

    # Our access log replaces uvicorn's, which can't see route templates or request IDs.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True


# --- request middleware ----------------------------------------------------------------------


def _route_template(scope: Scope) -> str:
    # FastAPI's own telemetry knows the full template, prefixes of included routers and all.
    native = getattr(scope.get("fastapi.telemetry"), "route", None)
    if isinstance(native, str) and native:
        return native
    route = scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str):
        return path
    # Unmatched paths would make one metric series per URL; group them instead.
    return "unmatched"


class RequestContextMiddleware:
    """Request IDs and the access log, as plain ASGI middleware.

    Request-duration metrics and request spans come from FastAPI's built-in telemetry.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        request_id = new_request_id(headers.get(REQUEST_ID_HEADER.lower()))
        token = request_id_var.set(request_id)
        status = 500
        status_sent = False
        started = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status, status_sent
            if message["type"] == "http.response.start":
                status = message["status"]
                status_sent = True
                message.setdefault("headers", [])
                message["headers"] = [
                    *message["headers"],
                    (REQUEST_ID_HEADER.encode(), request_id.encode()),
                ]
            await send(message)

        try:
            _tag_sentry(request_id)
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            # Handled here rather than by Starlette's outermost error handler, so the 500 still
            # carries the request ID, is logged with it, and reaches Sentry and the trace.
            logging.getLogger("airfone.errors").exception("unhandled error")
            span = trace.get_current_span()
            span.record_exception(exc)
            span.set_status(trace.StatusCode.ERROR)
            if _sentry_on:
                import sentry_sdk

                sentry_sdk.capture_exception(exc)
            if status_sent:
                raise
            await _send_error(send_with_id, request_id)
        finally:
            duration = time.perf_counter() - started
            path = scope.get("path", "")
            route = _route_template(scope)
            level = logging.DEBUG if path in _QUIET_PATHS and status < 400 else logging.INFO
            access_log.log(
                level,
                "%s %s %s %.1fms",
                scope.get("method", ""),
                path,
                status,
                duration * 1000,
                extra={
                    "http_method": scope.get("method", ""),
                    "http_path": path,
                    "http_route": route,
                    "http_status": status,
                    "duration_ms": round(duration * 1000, 1),
                },
            )
            request_id_var.reset(token)


async def _send_error(send, request_id: str) -> None:
    body = json.dumps(
        {
            "detail": "Something went wrong on our side. Please try again.",
            "request_id": request_id,
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 500,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


# --- Sentry ----------------------------------------------------------------------------------

_sentry_on = False


def _tag_sentry(request_id: str) -> None:
    if _sentry_on:
        import sentry_sdk

        sentry_sdk.set_tag("request_id", request_id)


def _scrub(event: dict, _hint: dict) -> dict:
    """Never send credentials or card data, whatever a request carried."""
    request = event.get("request") or {}
    headers = request.get("headers")
    if isinstance(headers, dict):
        for key in list(headers):
            if key.lower() in {"authorization", "cookie", "x-jobs-token"}:
                headers[key] = "[removed]"
    if "data" in request:
        request["data"] = "[removed]"
    request.pop("cookies", None)
    return event


def setup_sentry(settings: Settings) -> bool:
    global _sentry_on
    if not settings.sentry_dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        release=f"airfone@{settings.project_version}",
        traces_sample_rate=settings.sentry_traces_sample_rate,
        # Stack-frame variables can hold request headers and card details; leave them out,
        # along with request bodies, user details and SQL parameters.
        data_collection={
            "stack_frame_variables": False,
            "http_bodies": [],
            "user_info": False,
            "database_query_data": False,
        },
        before_send=_scrub,
    )
    _sentry_on = True
    return True


# --- OpenTelemetry ---------------------------------------------------------------------------

_otel_providers: tuple[Any, Any] | None = None


def _resource(settings: Settings):
    from opentelemetry.sdk.resources import Resource

    return Resource.create(
        {
            "service.name": "airfone-api",
            "service.version": settings.project_version,
            "deployment.environment.name": settings.environment,
        }
    )


def setup_otel(settings: Settings) -> bool:
    """Install trace and metric exporters once per process. False when not configured."""
    global _otel_providers
    if not settings.otel_exporter_otlp_endpoint:
        return False
    if _otel_providers:
        return True
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    base = settings.otel_exporter_otlp_endpoint.rstrip("/")
    resource = _resource(settings)
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{base}/v1/traces"))
    )
    trace.set_tracer_provider(tracer_provider)
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{base}/v1/metrics"), export_interval_millis=30_000
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[reader])
    metrics.set_meter_provider(meter_provider)
    _otel_providers = (tracer_provider, meter_provider)
    return True


def fastapi_telemetry() -> dict[str, Any]:
    """Options for FastAPI's built-in OpenTelemetry, which traces requests and endpoints.

    It uses the providers that setup_otel installs. Its own setup from environment variables is
    turned off, so the same OTEL_EXPORTER_OTLP_ENDPOINT doesn't get a second exporter.
    """
    return {
        "auto_configure": False,
        "exclude": lambda scope: scope.get("path") in _QUIET_PATHS,
    }


def instrument_sql(engine: Engine) -> None:
    """Trace each SQL statement as a child span of the request. Call after setup_otel.

    Statements use bound parameters, so the text recorded holds no customer data.
    """
    from sqlalchemy import event

    if getattr(engine, "_airfone_traced", False):
        return
    engine._airfone_traced = True  # type: ignore[attr-defined]
    tracer = trace.get_tracer("airfone.sql")
    system = engine.dialect.name

    @event.listens_for(engine, "before_cursor_execute")
    def _start(conn, _cursor, statement, _params, context, _many):
        operation = statement.lstrip().split(None, 1)[0].upper() if statement.strip() else "SQL"
        span = tracer.start_span(
            f"{operation} {system}",
            kind=trace.SpanKind.CLIENT,
            attributes={
                "db.system.name": system,
                "db.operation.name": operation,
                "db.query.text": statement[:2000],
            },
        )
        context._airfone_span = span

    @event.listens_for(engine, "after_cursor_execute")
    def _end(_conn, _cursor, _statement, _params, context, _many):
        span = getattr(context, "_airfone_span", None)
        if span is not None:
            span.end()

    @event.listens_for(engine, "handle_error")
    def _error(exc_context):
        span = getattr(exc_context.execution_context, "_airfone_span", None)
        if span is not None:
            span.record_exception(exc_context.original_exception)
            span.set_status(trace.StatusCode.ERROR)
            span.end()


def shutdown() -> None:
    """Flush buffered spans and metrics, e.g. when the host stops the instance."""
    if _otel_providers:
        for provider in _otel_providers:
            provider.shutdown()
    if _sentry_on:
        import sentry_sdk

        sentry_sdk.flush(timeout=2)
