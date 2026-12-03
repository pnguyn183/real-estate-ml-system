FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY real-estate-ml-system/requirements.txt real-estate-ml-system/requirements-pipeline.txt ./
RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements-pipeline.txt
COPY real-estate-ml-system/ .
# Shared HomeNest business rules (address normalisation, integrity engine) from the web project.
COPY gd_Streamlit/homenest ./homenest
COPY gd_Streamlit/shared_data ./shared_data
COPY gd_Streamlit/assets/data ./assets/data
EXPOSE 8003
CMD ["python", "processing/kafka_to_mongo.py"]
