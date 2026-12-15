"""
RAG worker — Benchmark 6 Architecture B.

Consumes assist requests from Kafka, runs the same RAG pipeline the sync
path uses, and publishes results back. The comparison point vs. the sync
architecture: throughput under load, tail latency, resource usage, and
fault isolation (a dead worker queues work instead of failing callers).
"""
import json
import logging
import os

import httpx
from confluent_kafka import Consumer, Producer
from opentelemetry import trace
from opentelemetry.propagate import extract, inject

from worker import consumer_config, handle_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("rag-worker")

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
RAG_URL = os.getenv("RAG_URL", "http://localhost:8002")
REQ_TOPIC = "assist.requests"
RESP_TOPIC = "assist.responses"

consumer = Consumer(consumer_config(BOOTSTRAP))
producer = Producer({"bootstrap.servers": BOOTSTRAP})

tracer = trace.get_tracer("rag-worker")


def process(query_request: dict) -> dict:
    """Call the SINGLE shared RAG pipeline over HTTP (rag-service /query)."""
    with httpx.Client(timeout=60.0) as client:
        r = client.post(f"{RAG_URL}/query", json=query_request)
        r.raise_for_status()
        return r.json()


def _carrier(headers) -> dict:
    """confluent-kafka gives [(str, bytes)]; the W3C propagator wants {str: str}."""
    return {k: v.decode() if isinstance(v, (bytes, bytearray)) else v
            for k, v in (headers or [])}


def main():
    consumer.subscribe([REQ_TOPIC])
    log.info("rag-worker consuming %s -> %s via %s", REQ_TOPIC, RESP_TOPIC, BOOTSTRAP)
    while True:
        msg = consumer.poll(1.0)
        if msg is None or msg.error():
            continue

        # Continue llm-gateway's trace across the broker as a PARENT-CHILD edge.
        # Done by hand on purpose: the confluent-kafka auto-instrumentation attaches
        # the producer context as a span *link* and starts a new trace, which splits
        # the async path in two and makes B6's queue-residence time underivable by
        # walking a trace. See the note in requirements.txt.
        with tracer.start_as_current_span(
            f"{REQ_TOPIC} process",
            context=extract(_carrier(msg.headers())),
            kind=trace.SpanKind.CONSUMER,
        ) as span:
            span.set_attribute("messaging.system", "kafka")
            span.set_attribute("messaging.destination.name", REQ_TOPIC)
            span.set_attribute("messaging.operation", "process")
            span.set_attribute("messaging.kafka.offset", msg.offset())
            # Async arm of the sync-vs-async experiment; the payload is Class B.
            span.set_attribute("request_class", "B")

            result = handle_message(msg.value(), process)

            # Carry the context on to the response topic, so llm-gateway's consumer
            # rejoins the same trace and the round trip is one connected graph.
            headers: dict = {}
            inject(headers)
            producer.produce(RESP_TOPIC, key=str(result.get("requestId")),
                             value=json.dumps(result).encode(),
                             headers=list(headers.items()))
            producer.poll(0)


if __name__ == "__main__":
    main()
