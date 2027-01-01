"""Entry point: uvicorn saferun.main:app --env-file .env"""

import os
from collections.abc import Mapping

from saferun.api import create_app
from saferun.assistant import planners_from_env
from saferun.policy import Policy
from saferun.tracing import setup_from_env


def settings_from_env(env: Mapping[str, str]) -> dict:
    # A blank line in .env, such as DATABASE_URL=, means "use the default".
    value = {name: text.strip() for name, text in env.items() if text.strip()}
    risks = value.get("SAFERUN_APPROVAL_RISKS", "").split(",")
    return {
        "database_url": value.get("DATABASE_URL", "sqlite:///saferun.db"),
        "demo": value.get("SAFERUN_DEMO", "true").lower() == "true",
        "stale_after": float(value.get("SAFERUN_STALE_AFTER", "30")),
        "recovery_interval": float(value.get("SAFERUN_RECOVERY_INTERVAL", "10")),
        "api_keys": value.get("SAFERUN_API_KEYS"),
        "rate_limit": int(value.get("SAFERUN_RATE_LIMIT", "60")),
        "llm": planners_from_env(value),
        "policy": Policy(
            payment_limit_minor=int(value.get("SAFERUN_APPROVAL_LIMIT", "50000")),
            approve_risks=frozenset(r.strip() for r in risks if r.strip()),
        ),
    }


setup_from_env()
app = create_app(**settings_from_env(os.environ))
