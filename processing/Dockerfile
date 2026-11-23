FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements-pipeline.txt ./
RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements-pipeline.txt
COPY . .
EXPOSE 8003
CMD ["python", "processing/kafka_to_mongo.py"]
