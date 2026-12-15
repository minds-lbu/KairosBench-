"""local-llm `plan` mode: the real planner's prompt and the parsing of its reply."""
import json

from planning import plan_messages, parse_plan_reply

TOOLS = ["explain", "search_policy", "get_stock"]


def test_the_system_prompt_names_every_offered_tool_and_demands_json():
    msgs = plan_messages("state...", TOOLS)
    system = msgs[0]["content"]
    assert msgs[0]["role"] == "system" and msgs[1] == {"role": "user", "content": "state..."}
    for t in TOOLS:
        assert t in system
    assert "ONLY" in system and "final" in system


def test_a_tool_call_is_parsed():
    assert parse_plan_reply('{"tool": "explain", "args": {"sku": "SKU-900"}}', TOOLS) == \
        {"tool": "explain", "args": {"sku": "SKU-900"}}


def test_a_final_decision_is_parsed_and_normalised():
    r = parse_plan_reply('Sure. {"final": {"action": "flag_for_count", "rationale": "4 units"}}', TOOLS)
    assert r == {"final": {"action": "FLAG_FOR_COUNT", "rationale": "4 units"}}


def test_a_tool_that_was_not_offered_is_rejected():
    assert parse_plan_reply('{"tool": "post_adjustment", "args": {}}', TOOLS) is None


def test_an_invalid_action_or_no_json_is_rejected():
    assert parse_plan_reply('{"final": {"action": "DELETE"}}', TOOLS) is None
    assert parse_plan_reply("I think we should adjust.", TOOLS) is None


def test_missing_args_become_an_empty_object():
    assert parse_plan_reply('{"tool": "get_stock"}', TOOLS) == {"tool": "get_stock", "args": {}}
    json.dumps(parse_plan_reply('{"tool": "get_stock"}', TOOLS))
