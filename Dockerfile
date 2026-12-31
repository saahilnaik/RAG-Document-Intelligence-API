# ---- build stage: compile/install wheels, nothing from here ships except /install ----
FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt constraints.txt ./
# CPU-only torch: the default PyPI wheel bundles ~4 GB of CUDA libraries that are never
# used (EMBEDDING_DEVICE=cpu). Installed in ONE resolver call with the CPU index added:
# the "+cpu" local version outranks the plain PyPI release of the same version, so pip
# picks it. (A separate earlier `pip install torch` does not work with --prefix: pip does
# not see /install as installed and would pull the CUDA wheel again.)
# For GPU hosts: --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu128
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install --prefix=/install --extra-index-url ${TORCH_INDEX} -r requirements.txt torch -c constraints.txt


# ---- runtime stage: no compilers, non-root ----
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/opt/hf-cache \
    SENTENCE_TRANSFORMERS_HOME=/opt/hf-cache \
    LOG_FORMAT=json \
    ENVIRONMENT=production

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app

COPY --from=builder /install /usr/local

# Pre-download the embedding model so containers start fast and offline.
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('BAAI/bge-small-en-v1.5'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')" \
    && chown -R app:app /opt/hf-cache

# Models are baked in above; from here on never contact the Hugging Face Hub at runtime
# (set after the download step, which needs the network).
ENV HF_HUB_OFFLINE=1

WORKDIR /app
COPY --chown=app:app . .
RUN mkdir -p /app/data/uploads /app/data/chroma && chown -R app:app /app/data

USER app
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=40s --retries=3 \
    CMD curl -fsS http://localhost:8000/healthz || exit 1

# Worker count comes from WEB_CONCURRENCY (see gunicorn.conf.py).
CMD ["gunicorn", "-c", "gunicorn.conf.py", "main:app"]
