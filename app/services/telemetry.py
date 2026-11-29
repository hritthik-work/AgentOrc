import base64
import os
from functools import cache

from agent_framework.observability import configure_otel_providers
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter


@cache
def configure() -> bool:
    host = os.getenv("LANGFUSE_BASE_URL")
    public = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret = os.getenv("LANGFUSE_SECRET_KEY")
    exporters = []
    if host and public and secret:
        auth = base64.b64encode(f"{public}:{secret}".encode()).decode()
        exporters.append(OTLPSpanExporter(
            endpoint=f"{host.rstrip('/')}/api/public/otel/v1/traces",
            headers={"Authorization": f"Basic {auth}", "x-langfuse-ingestion-version": "4"},
            timeout=15,
        ))
    configure_otel_providers(
        service_name="agentorc", exporters=exporters,
        enable_sensitive_data=False, enable_message_events=False,
    )
    if isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider):
        trace.set_tracer_provider(TracerProvider(resource=Resource.create({"service.name": "agentorc"})))
    return bool(exporters)


def flush():
    provider = trace.get_tracer_provider()
    if hasattr(provider, "force_flush"):
        provider.force_flush(timeout_millis=20000)
