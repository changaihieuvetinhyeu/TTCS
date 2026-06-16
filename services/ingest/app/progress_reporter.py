from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path


class ProgressReporter:
    def __init__(self, report_path: str | Path, run_id: int) -> None:
        self.report_path = Path(report_path)
        self.run_id = run_id
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_header()

    def _ensure_header(self) -> None:
        if self.report_path.exists() and self.report_path.stat().st_size > 0:
            return
        with self.report_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "timestamp_utc",
                    "run_id",
                    "index",
                    "total_files",
                    "filename",
                    "doc_key",
                    "status",
                    "reason",
                    "extraction_mode",
                    "version_no",
                    "chunks",
                ]
            )

    def write(
        self,
        *,
        index: int,
        total_files: int,
        filename: str,
        status: str,
        reason: str = "",
        doc_key: str = "",
        extraction_mode: str = "",
        version_no: str | int = "",
        chunks: str | int = "",
    ) -> None:
        with self.report_path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    datetime.now(timezone.utc).isoformat(),
                    self.run_id,
                    index,
                    total_files,
                    filename,
                    doc_key,
                    status,
                    reason,
                    extraction_mode,
                    version_no,
                    chunks,
                ]
            )
