"""Settings from the environment or a .env file, including the Groq and Gemini keys."""

import pytest

from saferun.assistant import Assistant, planners_from_env
from saferun.db import create_session_factory, engine_options
from saferun.main import settings_from_env


def names(env):
    return [planner.model for planner in planners_from_env(env)]


def test_no_key_means_rules_only():
    assert planners_from_env({}) == []
    assert planners_from_env({"GROQ_API_KEY": "", "GEMINI_API_KEY": "  "}) == []


def test_each_key_switches_on_its_provider_with_a_default_model():
    assert names({"GROQ_API_KEY": "g"}) == ["openai/gpt-oss-20b"]
    assert names({"GEMINI_API_KEY": "m"}) == ["gemini-3.5-flash-lite"]


def test_with_both_keys_groq_is_asked_first_unless_you_say_otherwise():
    both = {"GROQ_API_KEY": "g", "GEMINI_API_KEY": "m"}

    assert names(both) == ["openai/gpt-oss-20b", "gemini-3.5-flash-lite"]
    assert names({**both, "SAFERUN_LLM_PROVIDER": "gemini"})[0] == "gemini-3.5-flash-lite"


def test_model_names_can_be_changed_without_changing_code():
    assert names({"GROQ_API_KEY": "g", "GROQ_MODEL": "newer"}) == ["newer"]


def test_each_key_goes_only_to_its_own_provider():
    groq, gemini = planners_from_env({"GROQ_API_KEY": "gk", "GEMINI_API_KEY": "mk"})

    assert (groq.url.host, groq.authorization) == ("api.groq.com", "Bearer gk")
    assert gemini.url.host == "generativelanguage.googleapis.com"
    assert gemini.authorization == "Bearer mk"


def test_an_unknown_provider_name_is_an_error():
    with pytest.raises(ValueError, match="SAFERUN_LLM_PROVIDER"):
        planners_from_env({"SAFERUN_LLM_PROVIDER": "openia", "GROQ_API_KEY": "g"})


class Broken:
    model = "first"

    def draft(self, facts, closed):
        raise KeyError("choices")


class Working:
    model = "second"

    def draft(self, facts, closed):
        from saferun.assistant import Draft

        return Draft(explanation="fine", steps=[])


def test_when_one_provider_fails_the_next_is_asked(database_url, service):
    service.execute(
        "run-1", "s", "payment", {"customer_id": "c", "amount_minor": 1, "currency": "AED"}
    )
    assistant = Assistant(service, create_session_factory(database_url), [Broken(), Working()])

    plan = assistant.draft("run-1", "boss")

    assert plan["source"] == "second"
    assert "first" in plan["note"]


def test_blank_values_in_an_env_file_fall_back_to_defaults():
    settings = settings_from_env(
        {"DATABASE_URL": "", "SAFERUN_RATE_LIMIT": "", "SAFERUN_DEMO": " "}
    )

    assert settings["database_url"] == "sqlite:///saferun.db"
    assert (settings["rate_limit"], settings["demo"]) == (60, True)


def test_postgres_works_through_a_connection_pooler():
    options = engine_options("postgresql+psycopg://u:p@host-pooler/db")

    assert options["connect_args"] == {"prepare_threshold": None}
