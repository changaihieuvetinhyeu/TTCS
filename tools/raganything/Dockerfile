FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/root/.cache/huggingface \
    TRANSFORMERS_CACHE=/root/.cache/huggingface

RUN apt-get update && apt-get install -y \
    curl \
    git \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -g 1000 appuser && useradd -m -u 1000 -g 1000 appuser

WORKDIR /workspace

ARG RAGANYTHING_REF=main
RUN git clone --depth 1 --branch "${RAGANYTHING_REF}" https://github.com/HKUDS/RAG-Anything.git /opt/RAG-Anything
COPY scripts/raganything_batch_parse.py /workspace/scripts/raganything_batch_parse.py

RUN pip install -U pip setuptools wheel && \
    pip install \
      torch==2.11.0 \
      torchvision==0.26.0 && \
    pip install -e /opt/RAG-Anything

CMD ["python", "/workspace/scripts/raganything_batch_parse.py", "/work/input", "--output", "/work/output", "--parser", "mineru", "--method", "auto", "--workers", "2", "--skip-installation-check"]
