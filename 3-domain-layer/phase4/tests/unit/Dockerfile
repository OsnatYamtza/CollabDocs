# Unit tests: built with the project root as context, run with no network
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
COPY tests/unit/requirements.txt unit-requirements.txt
RUN pip install --no-cache-dir -r requirements.txt -r unit-requirements.txt
COPY collabdocs/ collabdocs/
COPY tests/unit/ tests/unit/
ENV PYTHONPATH=/app
CMD ["pytest", "-v", "tests/unit"]
