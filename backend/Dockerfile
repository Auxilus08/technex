FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml /app/pyproject.toml
COPY backend /app/backend
RUN python -m pip install --no-cache-dir . \
    && python -c "from ortools.sat.python import cp_model; cp_model.CpSolver()"

ENV PYTHONPATH=/app/backend
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=5s --start-period=10s --retries=10 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
