# Trainer image for research sweeps rendered as Kubernetes Jobs (ml/sweep.py).
# Built from the REPO ROOT so it carries the simulator, the oracle and the shared feature
# definition as they are:   docker build -f research/Dockerfile -t erp-research-trainer .
FROM python:3.12-slim
WORKDIR /repo
RUN pip install --no-cache-dir numpy scipy && \
    pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY ai/device-sim/simulator.py ai/device-sim/oracle.py ai/device-sim/modalities.py ai/device-sim/scenarios.py ai/device-sim/
COPY ai/perception-service/perception ai/perception-service/perception
COPY research/ml research/ml
WORKDIR /repo/research
ENTRYPOINT []
CMD ["python", "-m", "ml.cli", "--help"]
