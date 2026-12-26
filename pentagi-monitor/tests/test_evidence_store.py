"""Coffre de preuves (M4) : copie exclusive, SHA-256, lecture seule, chemins, export."""
from __future__ import annotations

import hashlib
import io
import os
import stat

import pytest

import services.evidence_store as store_module
from database.errors import EvidenceIntegrityError, EvidenceStoreError
from services.evidence_store import EvidenceStore, sha256_file

INTERVENTION = "11111111-1111-4111-8111-111111111111"
EVIDENCE = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def store(tmp_path):
    return EvidenceStore(tmp_path / "coffre")


def _writable(path):
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def test_store_bytes_hashes_copies_and_locks(store):
    data = b"sortie nmap fictive\n" * 10
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "P-01-nmap.txt")
    stored = store.store_bytes(data, rel)
    path = store.resolve(rel)
    assert rel == f"{INTERVENTION}/{EVIDENCE}.txt"
    assert stored.sha256 == hashlib.sha256(data).hexdigest() and stored.size == len(data)
    assert path.read_bytes() == data
    assert not os.access(path, os.W_OK)  # lecture seule
    with pytest.raises(PermissionError):
        path.write_bytes(b"x")


def test_large_file_is_hashed_by_chunks(store, tmp_path):
    source = tmp_path / "capture.pcap"
    source.write_bytes(os.urandom(3 * store_module.CHUNK_SIZE + 12345))
    before = source.read_bytes()
    stored = store.store_file(source, store.relative_path_for(INTERVENTION, EVIDENCE, "capture.pcap"))
    assert stored.sha256 == hashlib.sha256(before).hexdigest()
    assert source.read_bytes() == before  # l'original n'est pas modifié


def test_existing_file_is_never_overwritten(store):
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "a.txt")
    store.store_bytes(b"original", rel)
    with pytest.raises(EvidenceStoreError, match="existe déjà"):
        store.store_bytes(b"remplacement", rel)
    assert store.resolve(rel).read_bytes() == b"original"


@pytest.mark.parametrize("name,suffix", [
    ("preuve.TXT", ".txt"), ("archive.tar.gz", ".gz"), ("sans_extension", ".bin"),
    ("x.extensiontroplongue", ".bin"), ("../../evil.exe", ".exe"), ("a.p$p", ".bin"),
])
def test_storage_name_never_uses_the_original_name(name, suffix):
    rel = EvidenceStore.relative_path_for(INTERVENTION, EVIDENCE, name)
    assert rel == f"{INTERVENTION}/{EVIDENCE}{suffix}"


@pytest.mark.parametrize("rel", [
    "../hors.txt", "a/../../hors.txt", "/etc/passwd", "C:/Windows/win.ini", "..\\hors.txt", "",
])
def test_paths_outside_the_vault_are_refused(store, rel):
    with pytest.raises(EvidenceStoreError):
        store.resolve(rel)
    assert store.check(rel, "a" * 64).status in ("outside_vault",)


def test_check_statuses(store):
    data = b"preuve"
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "p.txt")
    stored = store.store_bytes(data, rel)
    assert store.check(rel, stored.sha256).ok
    assert store.check(rel, stored.sha256.upper()).ok  # empreinte insensible à la casse
    path = store.resolve(rel)
    _writable(path)
    path.write_bytes(b"preuve modifiee")
    altered = store.check(rel, stored.sha256)
    assert altered.status == "mismatch" and altered.observed == hashlib.sha256(b"preuve modifiee").hexdigest()
    path.unlink()
    assert store.check(rel, stored.sha256).status == "missing"


def test_size_limit_leaves_no_partial_file(store, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_EVIDENCE_BYTES", 10)
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "gros.bin")
    with pytest.raises(EvidenceStoreError, match="volumineuse"):
        store.store_bytes(b"x" * 11, rel)
    assert not store.resolve(rel).exists()


def test_write_verification_failure_leaves_no_file(store, monkeypatch):
    monkeypatch.setattr(store_module, "sha256_file", lambda path: ("0" * 64, 0))
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "p.txt")
    with pytest.raises(EvidenceIntegrityError, match="Contre-vérification"):
        store.store_bytes(b"data", rel)
    assert not store.resolve(rel).exists()


def test_failed_read_of_source_leaves_no_file(store):
    class Broken(io.RawIOBase):
        def read(self, size=-1):
            raise OSError("support illisible")

    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "p.txt")
    with pytest.raises(OSError):
        store.store_stream(Broken(), rel)
    assert not store.resolve(rel).exists()


def test_export_is_verified_and_exclusive(store, tmp_path):
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "p.txt")
    stored = store.store_bytes(b"preuve", rel)
    destination, digest = store.export(rel, tmp_path / "remise", stored.sha256, "P-01_p.txt")
    assert destination.read_bytes() == b"preuve" and digest == stored.sha256
    with pytest.raises(EvidenceStoreError, match="jamais écrasée"):
        store.export(rel, tmp_path / "remise", stored.sha256, "P-01_p.txt")
    assert destination.read_bytes() == b"preuve"


def test_export_of_tampered_file_leaves_no_copy(store, tmp_path):
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "p.txt")
    stored = store.store_bytes(b"preuve", rel)
    _writable(store.resolve(rel))
    store.resolve(rel).write_bytes(b"falsifiee")
    with pytest.raises(EvidenceIntegrityError):
        store.export(rel, tmp_path / "remise", stored.sha256, "copie.txt")
    assert not (tmp_path / "remise" / "copie.txt").exists()


def test_discard_new_removes_read_only_file(store):
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "p.txt")
    store.store_bytes(b"x", rel)
    store.discard_new(rel)
    assert not store.resolve(rel).exists()


def test_sha256_file_matches_hashlib(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"abc")
    assert sha256_file(path) == (hashlib.sha256(b"abc").hexdigest(), 3)


def test_windows_extended_prefix_is_not_a_false_refusal(store, monkeypatch):
    """Régression : sous Windows, resolve() peut renvoyer « \\\\?\\C:\\… » en cas de
    création concurrente de dossier ; le contrôle d'appartenance ne doit pas échouer."""
    from pathlib import Path

    original = Path.resolve

    def prefixed(self, strict=False):
        result = original(self, strict)
        return Path("\\\\?\\" + str(result)) if os.name == "nt" else result

    monkeypatch.setattr(Path, "resolve", prefixed)
    rel = store.relative_path_for(INTERVENTION, EVIDENCE, "p.txt")
    assert store.resolve(rel).name == f"{EVIDENCE}.txt"


def test_symlink_escaping_the_vault_is_refused(store, tmp_path):
    outside = tmp_path / "dehors"
    outside.mkdir()
    store.root.mkdir(parents=True, exist_ok=True)
    try:
        (store.root / INTERVENTION).symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("création de lien symbolique non autorisée sur ce poste")
    with pytest.raises(EvidenceStoreError, match="hors du coffre"):
        store.resolve(f"{INTERVENTION}/{EVIDENCE}.txt")
