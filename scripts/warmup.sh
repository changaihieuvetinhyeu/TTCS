#!/usr/bin/env bash
set -e

curl -X POST http://localhost:8080/internal/warmup-embed
curl -X POST http://localhost:8080/internal/warmup-reranker
curl http://localhost:8080/health/ready