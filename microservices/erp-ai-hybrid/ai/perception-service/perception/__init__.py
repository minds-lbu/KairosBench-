"""perception — the C2 decision domain: features, fusion, numpy inference, escalation policy.

Pure: numpy only, no FastAPI/Kafka/MCP imports. research/ml imports ``features`` from
here so training and serving can never featurize differently.
"""
