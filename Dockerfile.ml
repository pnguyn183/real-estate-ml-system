FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# Build context is the parent `final/` folder (see compose.ml.yaml and ../.dockerignore).
COPY gd_Streamlit/requirements-ml.txt .
RUN pip install --no-cache-dir -r requirements-ml.txt
COPY real-estate-ml-system/modeling/api.py real-estate-ml-system/modeling/auth.py ./modeling/
COPY gd_Streamlit/homenest/paths.py ./homenest/
COPY gd_Streamlit/homenest/valuation/__init__.py ./homenest/valuation/
COPY gd_Streamlit/homenest/valuation/ml/__init__.py gd_Streamlit/homenest/valuation/ml/export_runtime.py ./homenest/valuation/ml/
COPY gd_Streamlit/scripts/run_export_ml.py ./scripts/
COPY gd_Streamlit/run_local.py .
RUN useradd --create-home --uid 10001 homenest && mkdir -p /app/artifacts/auth && chown -R homenest:homenest /app
USER homenest
EXPOSE 8010
CMD ["python", "scripts/run_export_ml.py", "--host", "0.0.0.0", "--port", "8010"]
