FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir "setuptools<80" -r requirements.txt && opentelemetry-bootstrap -a install
COPY *.py ./
COPY perception ./perception
COPY model ./model
CMD ["opentelemetry-instrument", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8009"]
