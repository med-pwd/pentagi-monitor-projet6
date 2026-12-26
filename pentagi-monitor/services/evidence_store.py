"""Coffre de preuves : stockage des FICHIERS hors base, intégrité SHA-256.

Garanties
* Le fichier d'origine n'est jamais modifié : le coffre en garde une COPIE.
* Création EXCLUSIVE (``open(..., "xb")``) : un fichier existant n'est jamais
  écrasé, même en cas de collision ou d'appel concurrent.
* Empreinte calculée PENDANT la copie (lecture par blocs, fichiers volumineux
  supportés), puis RE-CALCULÉE sur le fichier écrit (contre-vérification
  d'écriture) ; ``fsync`` avant fermeture.
* Copie passée en LECTURE SEULE. C'est une protection contre les écritures
  accidentelles, pas une frontière de sécurité : le contrôle réel est la
  vérification d'empreinte, rejouable à tout moment.
* Chemins RELATIFS au coffre ; tout chemin qui en sortirait (``..``, absolu,
  lien) est refusé avant toute lecture ou écriture.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PurePath
from typing import BinaryIO

from database.errors import EvidenceIntegrityError, EvidenceStoreError

CHUNK_SIZE = 1024 * 1024
MAX_EVIDENCE_BYTES = 4 * 1024 ** 3  # 4 Gio
_SAFE_SUFFIX = re.compile(r"^\.[A-Za-z0-9]{1,10}$")


@dataclass(frozen=True)
class StoredFile:
    relative_path: str
    sha256: str
    size: int


@dataclass(frozen=True)
class FileCheck:
    """Résultat d'une vérification d'intégrité de fichier."""

    status: str  # ok | mismatch | missing | outside_vault | unreadable
    expected: str
    observed: str | None = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def sha256_stream(stream: BinaryIO, *, limit: int | None = None) -> tuple[str, int]:
    hasher = hashlib.sha256()
    size = 0
    while chunk := stream.read(CHUNK_SIZE):
        size += len(chunk)
        if limit is not None and size > limit:
            raise EvidenceStoreError(f"Fichier trop volumineux (> {limit} octets).")
        hasher.update(chunk)
    return hasher.hexdigest(), size


def sha256_file(path: Path) -> tuple[str, int]:
    with open(path, "rb") as handle:
        return sha256_stream(handle)


def _real_path(path: Path) -> Path:
    """``resolve()`` (liens suivis) sans le préfixe Windows « \\\\?\\ ».

    Sous Windows, ``Path.resolve()`` renvoie parfois la forme étendue
    ``\\\\?\\C:\\…`` quand un dossier du chemin est créé au même moment par un
    autre fil (constaté : ~10 % des courses à 4 fils). Sans normalisation, le
    contrôle d'appartenance au coffre échouerait à tort.
    """
    text = str(path.resolve())
    if text.startswith("\\\\?\\UNC\\"):
        text = "\\\\" + text[8:]
    elif text.startswith("\\\\?\\"):
        text = text[4:]
    return Path(text)


def _make_read_only(path: Path) -> None:
    os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)


def _make_writable(path: Path) -> None:
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


class EvidenceStore:
    """Coffre de fichiers de preuves enraciné dans ``root`` (Settings.evidence_dir)."""

    def __init__(self, root: Path) -> None:
        self.root = _real_path(Path(root))

    # -- chemins -----------------------------------------------------------------------

    @staticmethod
    def relative_path_for(intervention_id: str, evidence_id: str, original_name: str) -> str:
        """Chemin de stockage : <intervention>/<preuve><extension sûre>. Le nom
        d'origine n'est PAS utilisé tel quel (il est conservé en base)."""
        suffix = PurePath(original_name).suffix
        suffix = suffix.lower() if _SAFE_SUFFIX.match(suffix) else ".bin"
        return f"{intervention_id}/{evidence_id}{suffix}"

    def resolve(self, relative_path: str) -> Path:
        """Chemin absolu DANS le coffre, ou EvidenceStoreError."""
        if not relative_path or not isinstance(relative_path, str):
            raise EvidenceStoreError("Chemin de preuve vide.")
        pure = PurePosixPath(relative_path.replace("\\", "/"))
        if pure.is_absolute() or ".." in pure.parts or ":" in relative_path:
            raise EvidenceStoreError(f"Chemin hors du coffre de preuves refusé : {relative_path!r}")
        candidate = _real_path(self.root / Path(*pure.parts))
        if not candidate.is_relative_to(self.root):
            raise EvidenceStoreError(f"Chemin hors du coffre de preuves refusé : {relative_path!r}")
        return candidate

    # -- écriture ------------------------------------------------------------------------

    def store_stream(self, source: BinaryIO, relative_path: str) -> StoredFile:
        destination = self.resolve(relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        hasher = hashlib.sha256()
        size = 0
        try:
            handle = open(destination, "xb")  # exclusif : jamais d'écrasement
        except FileExistsError:
            raise EvidenceStoreError(f"Un fichier existe déjà dans le coffre : {relative_path}") from None
        try:
            with handle:
                while chunk := source.read(CHUNK_SIZE):
                    size += len(chunk)
                    if size > MAX_EVIDENCE_BYTES:
                        raise EvidenceStoreError(f"Preuve trop volumineuse (> {MAX_EVIDENCE_BYTES} octets).")
                    hasher.update(chunk)
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            digest = hasher.hexdigest()
            written_digest, written_size = sha256_file(destination)
            if (written_digest, written_size) != (digest, size):
                raise EvidenceIntegrityError(
                    "Contre-vérification d'écriture échouée : la copie dans le coffre "
                    "ne correspond pas aux octets lus.", expected=digest, observed=written_digest)
        except BaseException:
            destination.unlink(missing_ok=True)  # fichier créé par CET appel uniquement
            raise
        _make_read_only(destination)
        return StoredFile(relative_path, digest, size)

    def store_file(self, source_path: Path, relative_path: str) -> StoredFile:
        with open(source_path, "rb") as source:
            return self.store_stream(source, relative_path)

    def store_bytes(self, data: bytes, relative_path: str) -> StoredFile:
        return self.store_stream(io.BytesIO(data), relative_path)

    def discard_new(self, relative_path: str) -> None:
        """Compensation : retire un fichier stocké par l'opération EN COURS dont
        l'enregistrement en base a échoué (jamais une preuve enregistrée)."""
        path = self.resolve(relative_path)
        if path.exists():
            _make_writable(path)
            path.unlink()

    # -- vérification et export ------------------------------------------------------------

    def check(self, relative_path: str, expected_sha256: str) -> FileCheck:
        expected = expected_sha256.lower()
        try:
            path = self.resolve(relative_path)
        except EvidenceStoreError as exc:
            return FileCheck("outside_vault", expected, message=str(exc))
        if not path.is_file():
            return FileCheck("missing", expected, message=f"Fichier absent du coffre : {relative_path}")
        try:
            observed, _ = sha256_file(path)
        except OSError as exc:
            return FileCheck("unreadable", expected, message=f"Lecture impossible : {exc}")
        if observed != expected:
            return FileCheck("mismatch", expected, observed,
                             "Empreinte différente : le fichier a été modifié ou remplacé.")
        return FileCheck("ok", expected, observed, "Empreinte conforme.")

    def export(self, relative_path: str, destination_dir: Path, expected_sha256: str,
               file_name: str) -> tuple[Path, str]:
        """Copie vérifiée hors du coffre (création exclusive, empreinte contrôlée)."""
        source = self.resolve(relative_path)
        destination_dir = Path(destination_dir)
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / PurePath(file_name).name
        try:
            out = open(destination, "xb")
        except FileExistsError:
            raise EvidenceStoreError(f"Destination déjà existante (jamais écrasée) : {destination}") from None
        hasher = hashlib.sha256()
        try:
            with out, open(source, "rb") as src:
                while chunk := src.read(CHUNK_SIZE):
                    hasher.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            copied, _ = sha256_file(destination)
            if hasher.hexdigest() != expected_sha256.lower() or copied != expected_sha256.lower():
                raise EvidenceIntegrityError(
                    "Export refusé : l'empreinte de la copie ne correspond pas à la preuve.",
                    expected=expected_sha256.lower(), observed=copied)
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return destination, copied
