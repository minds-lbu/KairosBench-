from extraction import extract_order_id, first_json


def test_first_json_parses_embedded_object():
    assert first_json('noise {"answer": "hi", "orderId": 5} trailing') == {"answer": "hi", "orderId": 5}


def test_first_json_returns_none_for_absent_or_malformed():
    assert first_json("no json here") is None
    assert first_json("{not valid json}") is None
    assert first_json(None) is None


def test_model_json_order_id_is_preferred():
    assert extract_order_id('{"answer": "ok", "orderId": 7}', "status of order 99?") == {"orderId": "7"}


def test_snake_case_order_id_also_accepted():
    assert extract_order_id('{"order_id": 12}', "anything") == {"orderId": "12"}


def test_null_model_order_id_falls_back_to_query_integer():
    assert extract_order_id('{"answer": "n/a", "orderId": null}', "status of order 3?") == {"orderId": "3"}


def test_no_json_falls_back_to_first_integer_in_query_only():
    # the "500" in the model text (context) must be ignored; the query has the id
    assert extract_order_id("the context mentions 500 units", "where is order 8?") == {"orderId": "8"}


def test_no_id_anywhere_yields_empty():
    assert extract_order_id("no numbers", "no numbers") == {}
