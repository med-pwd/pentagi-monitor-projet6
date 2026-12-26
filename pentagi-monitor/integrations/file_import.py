"""Import d'événements depuis un fichier au CONTRAT INTERNE (JSON ou CSV).

Aucun format natif PentAGI n'est supposé : aucun échantillon réel n'est
disponible et l'API / la base / les logs PentAGI restent « à vérifier »
(architecture-monitor.html). Un export réel devra d'abord être converti au
contrat (voir docs/M2-CONTRAT-EVENT.md).

Formats acceptés
* JSON : un TABLEAU d'objets, un objet par événement (contrat § 03).
* CSV  : une ligne d'en-têtes reprenant les noms du contrat, séparateur « , »
  ou « ; », encodage UTF-8 (BOM toléré).

Garanties
* Idempotent : réimporter le même contenu n'ajoute aucun événement
  (dédoublonnage par external_id puis par empreinte de contenu).
* Traçable : chaque tentative crée un lot ``import_batches`` immuable (nom,
  SHA-256 et taille du fichier, opérateur, compteurs, erreurs) ; chaque
  événement importé garde son lot, son numéro de ligne et l'enregistrement
  d'origine complet (``raw``).
* Atomique : lot + événements dans UNE transaction BEGIN IMMEDIATE.
* Tolérant mais transparent : une ligne invalide est rejetée et rapportée,
  les lignes valides sont importées ; rien n'est corrigé en silence.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePath
from typing import Any, Callable, Mapping

from database.connection import Database
from database.errors import InterventionNotFoundError
from database.repositories.event_repository import EventRepository
from database.repositories.import_batch_repository import ImportBatchRepository
from models.common import new_id, require_non_empty, require_uuid
from models.event import Event
from models.import_batch import ImportBatch
from services.event_service import check_duplicate
from services.normalization import (
    CONTRACT_FIELDS,
    EventValidationError,
    FieldError,
    NormalizedEvent,
    format_utc,
    normalize_event_record,
)

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
MAX_STORED_ERRORS = 500
CSV_REQUIRED_COLUMNS = ("source", "ts_utc", "type", "actor", "description")

Clock = Callable[[], datetime]


class ImportFileError(ValueError):
    """Le fichier ne peut pas être importé (format, encodage, structure, taille)."""


@dataclass
class RowResult:
    row: int
    outcome: str  # "inserted" | "duplicate" | "error"
    event_id: str | None = None
    message: str = ""
    errors: list[dict] = field(default_factory=list)


@dataclass
class ImportReport:
    batch: ImportBatch
    rows: list[RowResult]
    previous_imports: list[ImportBatch]

    @property
    def already_imported(self) -> bool:
        return bool(self.previous_imports)


# -- lecture des formats ------------------------------------------------------------------


def detect_format(file_name: str, explicit: str | None = None) -> str:
    if explicit is not None:
        fmt = explicit.strip().lower()
    else:
        fmt = PurePath(file_name).suffix.lower().lstrip(".")
    if fmt not in ImportBatch.FORMATS:
        raise ImportFileError(
            f"Format non pris en charge : {fmt or '(aucune extension)'} (attendu json ou csv)."
        )
    return fmt


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileError(f"Encodage invalide : UTF-8 attendu ({exc}).") from None


def parse_json(data: bytes) -> list[Any]:
    try:
        payload = json.loads(_decode(data))
    except json.JSONDecodeError as exc:
        raise ImportFileError(f"JSON invalide (ligne {exc.lineno}, colonne {exc.colno}) : {exc.msg}.") from None
    except RecursionError:
        raise ImportFileError("JSON trop profondément imbriqué.") from None
    if not isinstance(payload, list):
        raise ImportFileError("Le JSON doit être un TABLEAU d'objets (un objet par événement).")
    return payload


def parse_csv(data: bytes) -> list[dict[str, Any]]:
    text = _decode(data)
    if not text.strip():
        return []
    first_line = text.splitlines()[0]
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        header = [h.strip() for h in (reader.fieldnames or [])]
    except csv.Error as exc:
        raise ImportFileError(f"CSV invalide : {exc}.") from None
    if len(header) != len(set(header)):
        raise ImportFileError(f"En-têtes CSV en double : {header}.")
    missing = [c for c in CSV_REQUIRED_COLUMNS if c not in header]
    if missing:
        raise ImportFileError(f"Colonnes CSV obligatoires absentes : {missing}.")
    reader.fieldnames = header
    rows: list[dict[str, Any]] = []
    try:
        for record in reader:
            # Cellules vides -> absentes ; colonnes surnuméraires -> clé None.
            rows.append({k: (v if v != "" else None) for k, v in record.items()})
    except csv.Error as exc:
        raise ImportFileError(f"CSV invalide (ligne {reader.line_num}) : {exc}.") from None
    return rows


# -- import ------------------------------------------------------------------------------


class EventImporter:
    """Importe un fichier d'événements dans UNE intervention choisie par l'opérateur."""

    def __init__(self, db: Database, *, clock: Clock | None = None) -> None:
        self._db = db
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._events = EventRepository(db)
        self._batches = ImportBatchRepository(db)

    def import_file(self, path: Path, *, intervention_id: str, imported_by: str,
                    fmt: str | None = None) -> ImportReport:
        path = Path(path)
        size = path.stat().st_size
        if size <= MAX_FILE_BYTES:
            return self.import_bytes(path.read_bytes(), file_name=path.name,
                                     intervention_id=intervention_id,
                                     imported_by=imported_by, fmt=fmt)
        # Trop volumineux : empreinte du fichier ENTIER (par blocs), lot « failed ».
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        context = self._context(path.name, intervention_id, imported_by, fmt,
                                digest.hexdigest(), size)
        return self._record_failure(context, f"Fichier trop volumineux (> {MAX_FILE_BYTES} octets).")

    def _context(self, file_name: str, intervention_id: str, imported_by: str,
                 fmt: str | None, file_sha256: str, file_size: int) -> dict:
        """Valide les paramètres d'import et prépare les champs communs du lot."""
        require_uuid(intervention_id, "intervention_id")
        require_non_empty(imported_by, "imported_by")
        file_name = PurePath(str(file_name)).name.strip()  # jamais le chemin client
        require_non_empty(file_name, "file_name")
        fmt = detect_format(file_name, fmt)
        self._require_intervention(intervention_id)
        return dict(intervention_id=intervention_id, file_name=file_name,
                    file_sha256=file_sha256, file_size=file_size, format=fmt,
                    imported_by=imported_by.strip(), started_at=format_utc(self._clock()))

    def import_bytes(self, data: bytes, *, file_name: str, intervention_id: str,
                     imported_by: str, fmt: str | None = None) -> ImportReport:
        context = self._context(file_name, intervention_id, imported_by, fmt,
                                hashlib.sha256(data).hexdigest(), len(data))
        try:
            if len(data) > MAX_FILE_BYTES:
                raise ImportFileError(f"Fichier trop volumineux (> {MAX_FILE_BYTES} octets).")
            records = parse_json(data) if context["format"] == "json" else parse_csv(data)
            if not records:
                raise ImportFileError("Le fichier ne contient aucun événement.")
            if len(records) > MAX_ROWS:
                raise ImportFileError(f"Trop de lignes ({len(records)} > {MAX_ROWS}).")
        except ImportFileError as exc:
            return self._record_failure(context, str(exc))

        now = self._clock()
        prepared: list[tuple[int, NormalizedEvent | None, RowResult | None]] = []
        for index, record in enumerate(records, start=1):
            try:
                prepared.append((index, self._normalize_row(record, intervention_id, now), None))
            except EventValidationError as exc:
                prepared.append((index, None, RowResult(
                    index, "error", message="ligne invalide",
                    errors=[e.as_dict(index) for e in exc.errors])))
        return self._persist(context, prepared)

    # -- étapes --------------------------------------------------------------------------

    @staticmethod
    def _normalize_row(record: Any, intervention_id: str, now: datetime) -> NormalizedEvent:
        if not isinstance(record, Mapping):
            raise EventValidationError([FieldError("(ligne)", "un objet (clé -> valeur) est attendu")])
        errors: list[FieldError] = []
        if None in record:
            errors.append(FieldError("(ligne)", "plus de valeurs que de colonnes"))
        declared = record.get("intervention_id")
        if declared not in (None, "") and str(declared).strip() != intervention_id:
            errors.append(FieldError(
                "intervention_id",
                f"la ligne cible l'intervention {declared!r}, différente de l'intervention "
                "d'import choisie (aucun rattachement croisé)",
            ))
        clean = {k: v for k, v in record.items() if k is not None}
        try:
            normalized = normalize_event_record(clean, now=now, raw_original=clean)
        except EventValidationError as exc:
            errors.extend(exc.errors)
            normalized = None
        if errors:
            raise EventValidationError(errors)
        assert normalized is not None
        return normalized

    def _persist(self, context: dict, prepared: list) -> ImportReport:
        batch_id = new_id()
        results: list[RowResult] = []
        to_insert: list[Event] = []
        seen_external: dict[str, tuple[str, int]] = {}
        seen_content: dict[str, int] = {}

        with self._db.transaction(immediate=True) as conn:
            self._require_intervention(context["intervention_id"], conn)
            previous = self._batches.find_by_file_sha256(
                context["intervention_id"], context["file_sha256"], conn)

            for index, normalized, failure in prepared:
                if failure is not None:
                    results.append(failure)
                    continue
                result = self._classify(index, normalized, context["intervention_id"],
                                        seen_external, seen_content, conn)
                if result is not None:
                    results.append(result)
                    continue
                event = Event(
                    intervention_id=context["intervention_id"],
                    source=normalized.source, ts_utc=normalized.ts_utc,
                    type=normalized.type, status=normalized.status,
                    actor=normalized.actor, description=normalized.description,
                    external_id=normalized.external_id, raw=normalized.raw,
                    content_hash=normalized.content_hash,
                    import_batch_id=batch_id, import_row=index,
                )
                to_insert.append(event)
                results.append(RowResult(index, "inserted", event.id))
                if normalized.external_id is not None:
                    seen_external[normalized.external_id] = (normalized.content_hash, index)
                seen_content[normalized.content_hash] = index

            batch = self._build_batch(batch_id, context, results)
            self._batches.add(batch, conn)  # avant les événements (clé étrangère)
            for event in to_insert:
                self._events.add(event, conn)

        return ImportReport(batch, results, previous)

    def _classify(self, index, normalized, intervention_id, seen_external, seen_content,
                  conn) -> RowResult | None:
        """None si la ligne est nouvelle ; sinon un résultat doublon / erreur."""
        ext = normalized.external_id
        if ext is not None and ext in seen_external:
            other_hash, other_row = seen_external[ext]
            if other_hash == normalized.content_hash:
                return RowResult(index, "duplicate", message=f"doublon de la ligne {other_row} du fichier")
            return RowResult(index, "error", message="conflit d'external_id dans le fichier", errors=[
                {"row": index, "field": "external_id",
                 "message": f"external_id {ext!r} déjà utilisé ligne {other_row} avec un contenu différent"}])
        if normalized.content_hash in seen_content:
            return RowResult(index, "duplicate",
                             message=f"doublon de la ligne {seen_content[normalized.content_hash]} du fichier")
        check = check_duplicate(self._events, intervention_id, normalized, conn)
        if check.kind == "duplicate":
            return RowResult(index, "duplicate", check.existing.id, check.reason)
        if check.kind == "conflict":
            return RowResult(index, "error", check.existing.id, "conflit d'external_id",
                             errors=[{"row": index, "field": "external_id", "message": check.reason}])
        return None

    def _build_batch(self, batch_id: str, context: dict, results: list[RowResult]) -> ImportBatch:
        inserted = sum(r.outcome == "inserted" for r in results)
        duplicates = sum(r.outcome == "duplicate" for r in results)
        failures = sum(r.outcome == "error" for r in results)
        if failures == 0:
            status = "completed"
        elif failures == len(results):
            status = "failed"
        else:
            status = "completed_with_errors"
        errors = [e for r in results if r.outcome == "error" for e in r.errors]
        if len(errors) > MAX_STORED_ERRORS:
            dropped = len(errors) - MAX_STORED_ERRORS
            errors = errors[:MAX_STORED_ERRORS] + [
                {"row": None, "field": "(journal)", "message": f"{dropped} erreur(s) supplémentaire(s) non détaillée(s)"}]
        return ImportBatch(
            id=batch_id, status=status, total_rows=len(results),
            inserted_count=inserted, duplicate_count=duplicates, error_count=failures,
            errors=json.dumps(errors, ensure_ascii=False) if errors else None,
            finished_at=format_utc(self._clock()), **context,
        )

    def _record_failure(self, context: dict, message: str) -> ImportReport:
        """Échec au niveau du fichier : le lot est journalisé, aucun événement écrit."""
        batch = ImportBatch(
            status="failed", errors=json.dumps([{"row": None, "field": "(fichier)", "message": message}],
                                               ensure_ascii=False),
            finished_at=format_utc(self._clock()), **context,
        )
        with self._db.transaction(immediate=True) as conn:
            self._require_intervention(context["intervention_id"], conn)
            previous = self._batches.find_by_file_sha256(
                context["intervention_id"], context["file_sha256"], conn)
            self._batches.add(batch, conn)
        return ImportReport(batch, [], previous)

    def _require_intervention(self, intervention_id: str, conn=None) -> None:
        sql = "SELECT 1 FROM interventions WHERE id = ?"
        if conn is not None:
            found = conn.execute(sql, (intervention_id,)).fetchone()
        else:
            with self._db.connection() as own:
                found = own.execute(sql, (intervention_id,)).fetchone()
        if found is None:
            raise InterventionNotFoundError(intervention_id)


__all__ = [
    "CONTRACT_FIELDS", "EventImporter", "ImportFileError", "ImportReport", "RowResult",
    "detect_format", "parse_csv", "parse_json",
]
