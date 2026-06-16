#!/usr/bin/env bash
set -e

mkdir -p backups
docker exec -t clinic-postgres pg_dump -U clinic clinic > "backups/clinic_$(date +%F_%H%M%S).sql"
echo "[OK] backup done"