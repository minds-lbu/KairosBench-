FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir "setuptools<80" -r requirements.txt && opentelemetry-bootstrap -a install
COPY *.py ./
CMD ["opentelemetry-instrument", "python", "main.py"]
