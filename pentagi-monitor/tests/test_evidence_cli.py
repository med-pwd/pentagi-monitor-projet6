"""CLI des preuves (M4) sur une base temporaire (garde autouse : jamais la base réelle)."""
from __future__ import annotations

import hashlib
import os
import stat

import pytest

from core.config import get_settings
from database.connection import Database
from services.evidence_cli import main
from services.evidence_service import EvidenceService
from tests.helpers import create_intervention


@pytest.fixture
def setup(tmp_path):
    database = Database(get_settings())  # pointe vers tmp_path (garde autouse)
    database.initialize()
    intervention = create_intervention(database)
    evidence_file = tmp_path / "P-01-nmap.txt"
    evidence_file.write_bytes(b"PORT 21/tcp open ftp (fictif)\n")
    return database, intervention, evidence_file


def _register(intervention, evidence_file, *extra):
    return main(["register", "--intervention", intervention, "--file", str(evidence_file),
                 "--description", "Scan nmap (fictif)", "--source-ref", "10.10.10.20",
                 "--collected-at", "2026-12-01T09:00:00Z", "--collected-by", "membre2",
                 "--registered-by", "membre3", *extra])


def test_cli_end_to_end(setup, tmp_path, capsys):
    database, intervention, evidence_file = setup
    sha = hashlib.sha256(evidence_file.read_bytes()).hexdigest()
    assert _register(intervention, evidence_file, "--expected-sha256", sha) == 0
    assert "P-01" in capsys.readouterr().out
    assert main(["list", "--intervention", intervention]) == 0
    assert sha in capsys.readouterr().out
    assert main(["verify", "--intervention", intervention, "--actor", "auditeur"]) == 0
    assert "OK" in capsys.readouterr().out
    assert main(["chain", "--intervention", intervention, "--evidence", "P-01"]) == 0
    assert "intègre" in capsys.readouterr().out
    assert main(["export", "--intervention", intervention, "--evidence", "p-01", "--to",
                 str(tmp_path / "remise"), "--actor", "membre3", "--purpose", "annexe"]) == 0
    assert (tmp_path / "remise" / "P-01_P-01-nmap.txt").exists()
    output = tmp_path / "registre.md"
    assert main(["register-md", "--intervention", intervention, "--output", str(output)]) == 0
    assert "| P-01 |" in output.read_text(encoding="utf-8")
    assert main(["register-md", "--intervention", intervention, "--output", str(output)]) == 2  # jamais écrasé


def test_cli_reports_integrity_failure_with_exit_code_1(setup, capsys):
    database, intervention, evidence_file = setup
    assert _register(intervention, evidence_file) == 0
    evidence = EvidenceService(database).list(intervention)[0]
    path = EvidenceService(database).store.resolve(evidence.file_path)
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    path.write_bytes(b"falsifie")
    capsys.readouterr()
    assert main(["verify", "--intervention", intervention, "--actor", "auditeur"]) == 1
    assert "ÉCHEC" in capsys.readouterr().out


def test_cli_refuses_wrong_collection_hash(setup, capsys):
    database, intervention, evidence_file = setup
    assert _register(intervention, evidence_file, "--expected-sha256", "0" * 64) == 2
    assert "collecte" in capsys.readouterr().err
    assert EvidenceService(database).list(intervention) == []
