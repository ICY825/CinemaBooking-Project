FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# curl cho healthcheck của compose; DejaVu là font có đủ chữ tiếng Việt cho PDF vé/hoá đơn.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# INSTALL_DEV=true cho môi trường dev/CI để có pytest, ruff, mypy trong container.
ARG INSTALL_DEV=false

COPY requirements.txt requirements-dev.txt ./
RUN if [ "$INSTALL_DEV" = "true" ]; then \
        pip install -r requirements-dev.txt; \
    else \
        pip install -r requirements.txt; \
    fi

COPY . .

EXPOSE 8000

# Không đặt --reload, migration hay seed trong image. Compose dev tự thêm qua `command`.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
