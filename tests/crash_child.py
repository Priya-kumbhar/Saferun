"""Run one payment and kill the whole process in the middle of it. Used by test_recovery.py."""

import os
import sys

from saferun.db import create_session_factory
from saferun.service import ActionService
from saferun.tools import DatabaseStore, FakeWorld, Tool, build_registry

url, moment = sys.argv[1], sys.argv[2]
sessions = create_session_factory(url)
registry = build_registry(FakeWorld(DatabaseStore(sessions)))
real = registry["payment"]


def die(args, key):
    if moment == "after_effect":
        real.run(args, key)
    os._exit(9)  # no cleanup, no exception handlers: the same as pulling the plug


registry["payment"] = Tool("payment", real.args_model, die, real.lookup)
ActionService(sessions, registry).execute(
    "run-1", "step-1", "payment", {"customer_id": "c1", "amount_minor": 5000, "currency": "AED"}
)
