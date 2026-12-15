"""
Deterministic order-id extraction (domain logic, no framework).

Methodology feature: the Class A' nl-lookup must be reproducible AND correct, so
extraction takes the first integer in the user QUERY (not the retrieved context)
as the orderId. Kept pure and dependency-free so it can be pinned by tests.
"""
import re


def extract_order_id(source: str) -> dict:
    """First integer in ``source`` -> {"orderId": "<n>"}; {} if none."""
    match = re.search(r"\d+", source or "")
    return {"orderId": match.group(0)} if match else {}
