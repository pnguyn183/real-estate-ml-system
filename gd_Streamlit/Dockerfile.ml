FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# Build context is gd_Streamlit/ (see ../docker-compose.homenest.yml, compose.ml.yaml and .dockerignore).
COPY requirements-ml.txt .
RUN pip install --no-cache-dir -r requirements-ml.txt
# HomeNest's model-serving API (service key, pinned export); the backend's own modeling/ is untouched.
COPY ml_service/modeling/api.py ml_service/modeling/auth.py ./modeling/
COPY homenest/paths.py ./homenest/
COPY homenest/valuation/__init__.py ./homenest/valuation/
COPY homenest/valuation/ml/__init__.py homenest/valuation/ml/export_runtime.py ./homenest/valuation/ml/
COPY scripts/run_export_ml.py ./scripts/
COPY run_local.py .
RUN useradd --create-home --uid 10001 homenest && mkdir -p /app/artifacts/auth && chown -R homenest:homenest /app
USER homenest
EXPOSE 8010
CMD ["python", "scripts/run_export_ml.py", "--host", "0.0.0.0", "--port", "8010"]
