"""Guardrails package (input, context, and output validation).

Disables Guardrails AI's built-in phone-home telemetry so all validation stays
strictly local and our own OpenTelemetry + Langfuse pipeline owns tracing.
"""

from __future__ import annotations

import os

os.environ.setdefault("GUARDRAILS_DISABLE_TRACING", "true")

try:
    from guardrails import settings as _gr_settings

    _gr_settings.disable_tracing = True
    if getattr(_gr_settings, "rc", None) is not None:
        _gr_settings.rc.enable_metrics = False
except Exception:
    pass
