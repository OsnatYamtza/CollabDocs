FROM python:3.12-slim
WORKDIR /tests
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY test_api.py test_realtime.py test_sharing.py ./
CMD ["pytest", "-v", "-n", "4", "test_api.py", "test_realtime.py", "test_sharing.py"]
