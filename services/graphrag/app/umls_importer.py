from __future__ import annotations

import gzip
import io
import logging
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from app.neo4j_store import Neo4jGraphStore

logger = logging.getLogger(__name__)

MRCONSO_CUI = 0
MRCONSO_LAT = 1
MRCONSO_LUI = 3
MRCONSO_SUI = 5
MRCONSO_ISPREF = 6
MRCONSO_AUI = 7
MRCONSO_SAB = 11
MRCONSO_TTY = 12
MRCONSO_CODE = 13
MRCONSO_STR = 14
MRCONSO_SUPPRESS = 16

MRREL_CUI1 = 0
MRREL_AUI1 = 1
MRREL_STYPE1 = 2
MRREL_REL = 3
MRREL_CUI2 = 4
MRREL_AUI2 = 5
MRREL_STYPE2 = 6
MRREL_RELA = 7
MRREL_RUI = 8
MRREL_SAB = 10
MRREL_SL = 11
MRREL_RG = 12
MRREL_DIR = 13
MRREL_SUPPRESS = 14

MRSTY_CUI = 0
MRSTY_TUI = 1
MRSTY_STY = 3

MRDEF_CUI = 0
MRDEF_SAB = 4
MRDEF_DEF = 5
MRDEF_SUPPRESS = 6

MRRANK_RANK = 0
MRRANK_SAB = 1
MRRANK_TTY = 2
MRRANK_SUPPRESS = 3


def _field(parts: list[str], idx: int) -> str:
    return parts[idx].strip() if idx < len(parts) else ""


@dataclass(slots=True)
class UmlsImportSummary:
    terms_seen: int = 0
    terms_imported: int = 0
    semtypes_seen: int = 0
    semtypes_imported: int = 0
    definitions_seen: int = 0
    definitions_imported: int = 0
    relations_seen: int = 0
    relations_imported: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "terms_seen": self.terms_seen,
            "terms_imported": self.terms_imported,
            "semtypes_seen": self.semtypes_seen,
            "semtypes_imported": self.semtypes_imported,
            "definitions_seen": self.definitions_seen,
            "definitions_imported": self.definitions_imported,
            "relations_seen": self.relations_seen,
            "relations_imported": self.relations_imported,
        }


class UmlsFullImporter:
    def __init__(
        self,
        *,
        store: Neo4jGraphStore,
        source_dir: str,
        batch_size: int,
        allowed_langs: set[str] | None,
        allowed_sabs: set[str] | None,
        allowed_relations: set[str] | None,
        allowed_suppress: set[str] | None,
        skip_self_relations: bool,
        include_definitions: bool,
        progress_every: int,
    ) -> None:
        self.store = store
        self.source_dir = Path(source_dir)
        self.batch_size = batch_size
        self.allowed_langs = {item.upper() for item in (allowed_langs or set())}
        self.allowed_sabs = {item.upper() for item in (allowed_sabs or set())}
        self.allowed_relations = {item.lower() for item in (allowed_relations or set())}
        self.allowed_suppress = {item.upper() for item in (allowed_suppress or set())}
        self.skip_self_relations = skip_self_relations
        self.include_definitions = include_definitions
        self.progress_every = progress_every
        self._archive_paths = sorted(self.source_dir.rglob("*.nlm"))

    def import_all(self) -> dict[str, int]:
        if not self.source_dir.exists():
            raise FileNotFoundError(f"UMLS source dir not found: {self.source_dir}")
        if not self._archive_paths and not any(self.source_dir.rglob("MRCONSO.RRF*")):
            raise FileNotFoundError(
                f"No UMLS META archives or RRF files found under: {self.source_dir}"
            )

        rank_map = self._load_rank_map()
        summary = UmlsImportSummary()
        self._import_terms(rank_map, summary)
        self._import_semtypes(summary)
        if self.include_definitions:
            self._import_definitions(summary)
        self._import_relations(summary)
        return summary.as_dict()

    def _load_rank_map(self) -> dict[tuple[str, str], int]:
        rank_map: dict[tuple[str, str], int] = {}
        for line in self._iter_rrf_lines("MRRANK.RRF"):
            parts = line.split("|")
            sab = _field(parts, MRRANK_SAB).upper()
            tty = _field(parts, MRRANK_TTY).upper()
            suppress = _field(parts, MRRANK_SUPPRESS).upper()
            rank_text = _field(parts, MRRANK_RANK)
            if not sab or not tty or not rank_text:
                continue
            if (
                self.allowed_suppress
                and suppress
                and suppress not in self.allowed_suppress
            ):
                continue
            try:
                rank_map[(sab, tty)] = int(rank_text)
            except ValueError:
                continue
        logger.info("Loaded %s UMLS rank entries from MRRANK", len(rank_map))
        return rank_map

    def _import_terms(
        self, rank_map: dict[tuple[str, str], int], summary: UmlsImportSummary
    ) -> None:
        batch: list[dict[str, object]] = []
        for line in self._iter_rrf_lines("MRCONSO.RRF"):
            summary.terms_seen += 1
            parts = line.split("|")
            cui = _field(parts, MRCONSO_CUI)
            lat = _field(parts, MRCONSO_LAT).upper()
            lui = _field(parts, MRCONSO_LUI)
            sui = _field(parts, MRCONSO_SUI)
            ispref = _field(parts, MRCONSO_ISPREF).upper()
            aui = _field(parts, MRCONSO_AUI)
            sab = _field(parts, MRCONSO_SAB).upper()
            tty = _field(parts, MRCONSO_TTY).upper()
            code = _field(parts, MRCONSO_CODE)
            term_text = _field(parts, MRCONSO_STR)
            suppress = _field(parts, MRCONSO_SUPPRESS).upper()

            if not cui or not aui or not sab or not tty or not term_text:
                continue
            if self.allowed_langs and lat not in self.allowed_langs:
                continue
            if self.allowed_sabs and sab not in self.allowed_sabs:
                continue
            if self.allowed_suppress and suppress not in self.allowed_suppress:
                continue

            summary.terms_imported += 1
            batch.append(
                {
                    "cui": cui,
                    "aui": aui,
                    "lui": lui,
                    "sui": sui,
                    "lat": lat,
                    "sab": sab,
                    "tty": tty,
                    "code": code,
                    "ispref": ispref,
                    "suppress": suppress,
                    "term_text": term_text,
                    "term_text_lc": term_text.lower(),
                    "rank": rank_map.get((sab, tty), 0),
                }
            )
            if len(batch) >= self.batch_size:
                self.store.batch_upsert_umls_terms(batch)
                batch.clear()
            if self.progress_every and summary.terms_seen % self.progress_every == 0:
                logger.info(
                    "UMLS MRCONSO progress: seen=%s imported=%s",
                    summary.terms_seen,
                    summary.terms_imported,
                )

        if batch:
            self.store.batch_upsert_umls_terms(batch)

    def _import_semtypes(self, summary: UmlsImportSummary) -> None:
        batch: list[dict[str, object]] = []
        for line in self._iter_rrf_lines("MRSTY.RRF"):
            summary.semtypes_seen += 1
            parts = line.split("|")
            cui = _field(parts, MRSTY_CUI)
            tui = _field(parts, MRSTY_TUI).upper()
            semantic_type_name = _field(parts, MRSTY_STY)
            if not cui or not tui:
                continue
            summary.semtypes_imported += 1
            batch.append(
                {
                    "cui": cui,
                    "tui": tui,
                    "semantic_type_name": semantic_type_name or None,
                }
            )
            if len(batch) >= self.batch_size:
                self.store.batch_upsert_umls_semtypes(batch)
                batch.clear()
            if self.progress_every and summary.semtypes_seen % self.progress_every == 0:
                logger.info(
                    "UMLS MRSTY progress: seen=%s imported=%s",
                    summary.semtypes_seen,
                    summary.semtypes_imported,
                )

        if batch:
            self.store.batch_upsert_umls_semtypes(batch)

    def _import_definitions(self, summary: UmlsImportSummary) -> None:
        batch: list[dict[str, object]] = []
        for line in self._iter_rrf_lines("MRDEF.RRF"):
            summary.definitions_seen += 1
            parts = line.split("|")
            cui = _field(parts, MRDEF_CUI)
            sab = _field(parts, MRDEF_SAB).upper()
            definition_text = _field(parts, MRDEF_DEF)
            suppress = _field(parts, MRDEF_SUPPRESS).upper()

            if not cui or not sab or not definition_text:
                continue
            if self.allowed_sabs and sab not in self.allowed_sabs:
                continue
            if self.allowed_suppress and suppress not in self.allowed_suppress:
                continue

            summary.definitions_imported += 1
            batch.append(
                {
                    "cui": cui,
                    "sab": sab,
                    "definition_text": definition_text,
                }
            )
            if len(batch) >= self.batch_size:
                self.store.batch_upsert_umls_definitions(batch)
                batch.clear()
            if (
                self.progress_every
                and summary.definitions_seen % self.progress_every == 0
            ):
                logger.info(
                    "UMLS MRDEF progress: seen=%s imported=%s",
                    summary.definitions_seen,
                    summary.definitions_imported,
                )

        if batch:
            self.store.batch_upsert_umls_definitions(batch)

    def _import_relations(self, summary: UmlsImportSummary) -> None:
        batch: list[dict[str, object]] = []
        for line in self._iter_rrf_lines("MRREL.RRF"):
            summary.relations_seen += 1
            parts = line.split("|")
            cui1 = _field(parts, MRREL_CUI1)
            aui1 = _field(parts, MRREL_AUI1)
            stype1 = _field(parts, MRREL_STYPE1)
            rel = _field(parts, MRREL_REL)
            cui2 = _field(parts, MRREL_CUI2)
            aui2 = _field(parts, MRREL_AUI2)
            stype2 = _field(parts, MRREL_STYPE2)
            rela = _field(parts, MRREL_RELA)
            rui = _field(parts, MRREL_RUI)
            sab = _field(parts, MRREL_SAB).upper()
            sl = _field(parts, MRREL_SL)
            rg = _field(parts, MRREL_RG)
            direction = _field(parts, MRREL_DIR)
            suppress = _field(parts, MRREL_SUPPRESS).upper()

            if not cui1 or not cui2 or not rel:
                continue
            if self.skip_self_relations and cui1 == cui2:
                continue
            if self.allowed_sabs and sab not in self.allowed_sabs:
                continue
            if self.allowed_suppress and suppress not in self.allowed_suppress:
                continue
            if self.allowed_relations:
                relation_tokens = {rel.lower()}
                if rela:
                    relation_tokens.add(rela.lower())
                if not relation_tokens.intersection(self.allowed_relations):
                    continue

            summary.relations_imported += 1
            batch.append(
                {
                    "cui1": cui1,
                    "aui1": aui1,
                    "stype1": stype1,
                    "rel": rel,
                    "cui2": cui2,
                    "aui2": aui2,
                    "stype2": stype2,
                    "rela": rela,
                    "rui": rui,
                    "sab": sab,
                    "sl": sl,
                    "rg": rg,
                    "dir": direction,
                    "suppress": suppress,
                    "relation_key": rui
                    or f"{cui1}|{aui1}|{rel}|{cui2}|{aui2}|{rela}|{sab}",
                }
            )
            if len(batch) >= self.batch_size:
                self.store.batch_upsert_umls_relations(batch)
                batch.clear()
            if (
                self.progress_every
                and summary.relations_seen % self.progress_every == 0
            ):
                logger.info(
                    "UMLS MRREL progress: seen=%s imported=%s",
                    summary.relations_seen,
                    summary.relations_imported,
                )

        if batch:
            self.store.batch_upsert_umls_relations(batch)

    def _iter_rrf_lines(self, stem: str) -> Iterator[str]:
        pattern = re.compile(rf"{re.escape(stem)}(?:\.[a-z]{{2}})?\.gz$", re.IGNORECASE)

        plain_files = sorted(self.source_dir.rglob(stem))
        if plain_files:
            for path in plain_files:
                with path.open("r", encoding="utf-8", errors="ignore") as handle:
                    yield from (line.rstrip("\r\n") for line in handle)
            return

        gz_files = sorted(
            path
            for path in self.source_dir.rglob(f"{stem}*.gz")
            if pattern.search(path.name)
        )
        if gz_files:
            for path in gz_files:
                with gzip.open(path, "rt", encoding="utf-8", errors="ignore") as handle:
                    yield from (line.rstrip("\r\n") for line in handle)
            return

        found_archive_members = False
        for archive_path in self._archive_paths:
            with zipfile.ZipFile(archive_path) as archive:
                member_names = sorted(
                    name for name in archive.namelist() if pattern.search(name)
                )
                for member_name in member_names:
                    found_archive_members = True
                    with archive.open(member_name) as member_stream:
                        with gzip.GzipFile(fileobj=member_stream) as gz_stream:
                            text_stream = io.TextIOWrapper(
                                gz_stream, encoding="utf-8", errors="ignore"
                            )
                            try:
                                for line in text_stream:
                                    yield line.rstrip("\r\n")
                            finally:
                                text_stream.detach()

        if not found_archive_members:
            raise FileNotFoundError(f"Could not locate {stem} under {self.source_dir}")
