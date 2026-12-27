FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY collabdocs/ collabdocs/
COPY public/ public/
# 1 worker so in-memory metrics are shared; many threads because each open
# real-time connection holds one thread
CMD ["gunicorn", "--workers", "1", "--threads", "1000", "--bind", "0.0.0.0:8000", "app:app"]
