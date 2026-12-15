"""mock-llm's scripted `plan` mode — the deterministic stand-in for an agent's planner.

Pinned like extraction and latency: C3's controlled runs depend on it being exactly
reproducible, and on it never reading anything a decision path could not see."""
import json

from plan import parse_plan, scripted_step

TOOLS = ["explain", "history", "search_policy", "get_stock"]


def test_the_plan_is_read_from_a_comma_separated_env_value():
    assert parse_plan(" explain, search_policy ,") == ["explain", "search_policy"]
    assert parse_plan("") == []


def test_steps_walk_the_script_in_order_with_empty_arguments():
    plan = ["explain", "search_policy"]
    assert scripted_step(plan, 0, TOOLS, "ADJUST") == {"tool": "explain", "args": {}}
    assert scripted_step(plan, 1, TOOLS, "ADJUST") == {"tool": "search_policy", "args": {}}


def test_after_the_script_the_final_answer_follows_the_small_models_proposal():
    """With mock-llm, C3's accuracy equals C2's BY CONSTRUCTION. The mock measures the
    cascade's latency and cost structure; escalation accuracy needs real-LLM runs."""
    step = scripted_step(["explain"], 1, TOOLS, "IGNORE")
    assert step["final"]["action"] == "IGNORE"


def test_without_a_proposal_the_final_answer_is_the_safe_recount():
    assert scripted_step([], 0, TOOLS, None)["final"]["action"] == "FLAG_FOR_COUNT"


def test_tools_the_caller_did_not_offer_are_skipped():
    plan = ["explain", "drop_database", "search_policy"]
    assert scripted_step(plan, 1, TOOLS, "ADJUST") == {"tool": "search_policy", "args": {}}
    assert "final" in scripted_step(plan, 2, TOOLS, "ADJUST")


def test_every_step_is_json_serialisable():
    for i in range(4):
        json.dumps(scripted_step(["explain", "history"], i, TOOLS, "ADJUST"))
