FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
COPY requirements-shared-data.txt .
RUN pip install --no-cache-dir -r requirements.txt -r requirements-shared-data.txt
COPY *.py ./
COPY homenest ./homenest
COPY customer_portal ./customer_portal
COPY shared_data ./shared_data
COPY assets ./assets
COPY .streamlit ./.streamlit
RUN useradd --create-home --uid 10001 homenest && mkdir -p /app/data/images && chown -R homenest:homenest /app
USER homenest
ENV HOMENEST_DATA_DIR=/app/data
RUN python deployment_check.py
EXPOSE 8501 8000
CMD ["python", "-m", "streamlit", "run", "web.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
