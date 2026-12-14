# Production Dockerfile for JalSanket Flood Early Warning System
FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

# Patch base Debian packages cleanly for container security (no extra curl package needed)
RUN apt-get update && apt-get dist-upgrade -y --no-install-recommends && \
    apt-get autoremove -y && \
    rm -rf /var/lib/apt/lists/*

# Copy dependency definition
COPY requirements.txt .

# Install Python dependencies, then remove package managers/build BOMs from the runtime image
# (eliminates pip/_vendor/bom.cdx.json phantom setuptools 70.3.0 / CVE-2025-47273 while keeping all app dist-info intact for Trivy)
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt && \
    python -m pip uninstall -y pip setuptools wheel || true && \
    rm -rf /usr/local/lib/python3.*/ensurepip /usr/local/lib/python3.*/site-packages/setuptools* /usr/local/lib/python3.*/site-packages/pip*

# Copy application and model artifacts
COPY . .

# Create non-root user for security
RUN useradd -m -u 1000 appuser && \
    chown -R appuser:appuser /app

USER appuser

# Expose HTTP port
EXPOSE 8000

# Healthcheck targeting /healthz
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz', timeout=4)" || exit 1

# Start Uvicorn ASGI server
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
