FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/app \
    XDG_CACHE_HOME=/home/app/.cache

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
RUN addgroup --system --gid 1000 app \
    && adduser --system --uid 1000 --ingroup app --home /home/app app \
    && mkdir -p /home/app/.cache \
    && chown -R app:app /app /home/app

EXPOSE 8020

USER app

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8020"]
