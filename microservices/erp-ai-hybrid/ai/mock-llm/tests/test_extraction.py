from extraction import extract_order_id


def test_first_integer_in_query_becomes_order_id():
    assert extract_order_id("What is the status of order 1?") == {"orderId": "1"}


def test_first_of_several_integers_wins():
    assert extract_order_id("order 42 shipped, see note 7") == {"orderId": "42"}


def test_no_integer_yields_empty():
    assert extract_order_id("what is the return policy?") == {}


def test_none_and_empty_are_safe():
    assert extract_order_id("") == {}
    assert extract_order_id(None) == {}
