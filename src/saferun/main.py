"""Entry point: uvicorn saferun.main:app"""

import os

from saferun.api import create_app
from saferun.policy import Policy

app = create_app(
    database_url=os.getenv("DATABASE_URL", "sqlite:///saferun.db"),
    demo=os.getenv("SAFERUN_DEMO", "true").lower() == "true",
    stale_after=float(os.getenv("SAFERUN_STALE_AFTER", "30")),
    recovery_interval=float(os.getenv("SAFERUN_RECOVERY_INTERVAL", "10")),
    api_keys=os.getenv("SAFERUN_API_KEYS"),
    rate_limit=int(os.getenv("SAFERUN_RATE_LIMIT", "60")),
    policy=Policy(
        payment_limit_minor=int(os.getenv("SAFERUN_APPROVAL_LIMIT", "50000")),
        approve_risks=frozenset(
            r.strip() for r in os.getenv("SAFERUN_APPROVAL_RISKS", "").split(",") if r.strip()
        ),
    ),
)
