"""OpenTelemetry spans. Without a configured exporter they cost almost nothing and go nowhere.

Spans carry names and statuses only, never arguments, results or error messages.
"""

import os
from contextlib import contextmanager

from opentelemetry import trace

_provider = None  # tests set their own; otherwise the global one is used


def use_provider(provider) -> None:
    global _provider
    _provider = provider


@contextmanager
def span(name: str, **attributes):
    tracer = trace.get_tracer("saferun", tracer_provider=_provider)
    # Exception messages can contain data, so they are never copied onto a span.
    with tracer.start_as_current_span(
        name, record_exception=False, set_status_on_exception=False
    ) as current:
        for key, value in attributes.items():
            current.set_attribute(f"saferun.{key}", value)
        yield current


def current_trace_id() -> str | None:
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


def setup_from_env() -> None:
    """Send spans somewhere if the environment asks for it."""
    otlp = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    console = os.getenv("SAFERUN_TRACE_CONSOLE", "").lower() == "true"
    if not (otlp or console):
        return
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

    provider = TracerProvider(resource=Resource.create({"service.name": "saferun"}))
    if otlp:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    if console:
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)
