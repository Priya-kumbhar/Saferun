"""Entry point: uvicorn saferun.main:app"""

import os

from saferun.api import create_app

app = create_app(
    database_url=os.getenv("DATABASE_URL", "sqlite:///saferun.db"),
    demo=os.getenv("SAFERUN_DEMO", "true").lower() == "true",
)
