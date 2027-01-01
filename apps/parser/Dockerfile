FROM ghcr.io/astral-sh/uv:0.12.20@sha256:100047e74f30778ab704942321a09750d6158739573ff58bf3924085cc6cd2d8 AS uv
FROM python:3.13.15-slim-bookworm@sha256:2325bb286ec344af3e5898cc224b5844e2707ac6e26b1632516fd3edc84a5e26
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python UV_LINK_MODE=copy     PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 KNOWLEDGE_MODEL_CACHE=/models
WORKDIR /lockin
RUN apt-get update     && apt-get install --no-install-recommends -y libseccomp2 tesseract-ocr tesseract-ocr-eng tesseract-ocr-kor     && rm -rf /var/lib/apt/lists/*
COPY apps/api/pyproject.toml apps/api/uv.lock apps/api/
COPY apps/parser/pyproject.toml apps/parser/uv.lock apps/parser/
RUN uv sync --directory apps/api --python /usr/local/bin/python --locked --no-dev --no-install-project --no-cache     && uv python install 3.12.12     && uv sync --directory apps/parser --python 3.12.12 --locked --no-dev --no-install-project --no-cache
COPY apps/api/ai_buddy apps/api/ai_buddy
COPY apps/parser/parse.py apps/parser/parse.py
WORKDIR /lockin/apps/api
USER 10001:10001
HEALTHCHECK --interval=60s --timeout=12s --start-period=15s CMD [".venv/bin/python", "-m", "ai_buddy.knowledge.worker", "--check"]
CMD [".venv/bin/python", "-m", "ai_buddy.knowledge.worker"]
