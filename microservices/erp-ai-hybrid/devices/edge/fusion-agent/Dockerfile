# Built from the REPO ROOT (see docker-compose.yml) so the image carries the shared
# perception package and the served model as they are — never a fork. The sibling
# Dockerfile.dockerignore keeps the context down to exactly those paths.
FROM python:3.12-slim
WORKDIR /app
COPY devices/edge/fusion-agent/requirements.txt .
RUN pip install --no-cache-dir "setuptools<80" -r requirements.txt && opentelemetry-bootstrap -a install
COPY ai/perception-service/perception ./perception
COPY ai/perception-service/model ./model
COPY devices/edge/fusion-agent/*.py ./
CMD ["opentelemetry-instrument", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8011"]
