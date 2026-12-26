"""CLI de gestion des preuves (M4), utilisable pendant l'expérimentation et la démo.

    python -m services.evidence_cli list      --intervention ID
    python -m services.evidence_cli register  --intervention ID --file CHEMIN
           --description TXT --source-ref TXT --collected-at ISO8601 --collected-by NOM
           --registered-by NOM [--tool OUTIL] [--expected-sha256 HEX] [--event EVENT_ID ...]
    python -m services.evidence_cli verify    --intervention ID --actor NOM [--evidence ID|P-xx]
    python -m services.evidence_cli chain     --intervention ID --evidence ID|P-xx
    python -m services.evidence_cli export    --intervention ID --evidence ID|P-xx --to DOSSIER
           --actor NOM --purpose TXT
    python -m services.evidence_cli register-md --intervention ID [--output FICHIER]

La base est celle de la configuration. Une base existante en retard de version
n'est JAMAIS migrée ici (« python -m database.migrate apply --confirm »).
Codes retour : 0 succès, 1 intégrité NON confirmée, 2 erreur.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.config import get_settings
from database.connection import Database
from database.errors import DatabaseError
from services.evidence_service import ACTION_LABELS, EvidenceService


def _resolve(service: EvidenceService, intervention_id: str, key: str):
    evidence = service.resolve_reference(intervention_id, key) if key.upper().startswith("P-") else None
    evidence = evidence or service.get(key)
    if evidence.intervention_id != intervention_id:
        raise ValueError("Cette preuve appartient à une autre intervention.")
    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m services.evidence_cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="Lister les preuves d'une intervention.")
    p_list.add_argument("--intervention", required=True)

    p_reg = sub.add_parser("register", help="Déposer une preuve dans le coffre.")
    p_reg.add_argument("--intervention", required=True)
    p_reg.add_argument("--file", required=True, type=Path)
    p_reg.add_argument("--description", required=True)
    p_reg.add_argument("--source-ref", required=True)
    p_reg.add_argument("--collected-at", required=True)
    p_reg.add_argument("--collected-by", required=True)
    p_reg.add_argument("--registered-by", required=True)
    p_reg.add_argument("--tool")
    p_reg.add_argument("--expected-sha256")
    p_reg.add_argument("--event", action="append", default=[])

    p_ver = sub.add_parser("verify", help="Vérifier l'intégrité (une preuve ou toutes).")
    p_ver.add_argument("--intervention", required=True)
    p_ver.add_argument("--actor", required=True)
    p_ver.add_argument("--evidence")

    p_chain = sub.add_parser("chain", help="Afficher la chaîne de conservation d'une preuve.")
    p_chain.add_argument("--intervention", required=True)
    p_chain.add_argument("--evidence", required=True)

    p_exp = sub.add_parser("export", help="Copie vérifiée d'une preuve hors du coffre.")
    p_exp.add_argument("--intervention", required=True)
    p_exp.add_argument("--evidence", required=True)
    p_exp.add_argument("--to", required=True, type=Path)
    p_exp.add_argument("--actor", required=True)
    p_exp.add_argument("--purpose", required=True)

    p_md = sub.add_parser("register-md", help="Registre de la chaîne de conservation (Markdown).")
    p_md.add_argument("--intervention", required=True)
    p_md.add_argument("--output", type=Path)

    args = parser.parse_args(argv)
    try:
        database = Database(get_settings())
        database.initialize(allow_upgrade=False)
        service = EvidenceService(database)

        if args.command == "list":
            for e in service.list(args.intervention):
                mark = "vérifiée" if e.verified else "NON vérifiée"
                print(f"{e.reference or e.id[:8]:<6} {e.sha256}  {mark:<13} {e.description}")
            return 0

        if args.command == "register":
            evidence = service.register_file(
                args.intervention, args.file, description=args.description,
                source_ref=args.source_ref, collected_at=args.collected_at,
                collected_by=args.collected_by, registered_by=args.registered_by,
                tool=args.tool, expected_sha256=args.expected_sha256, event_ids=args.event)
            print(f"Preuve {evidence.reference} enregistrée — id {evidence.id}")
            print(f"  sha256  : {evidence.sha256}")
            print(f"  coffre  : {evidence.file_path} ({evidence.file_size} octets)")
            return 0

        if args.command == "verify":
            if args.evidence:
                reports = [service.verify(_resolve(service, args.intervention, args.evidence).id, args.actor)]
            else:
                reports = service.verify_all(args.intervention, args.actor)
            for r in reports:
                state = "OK" if r.ok else "ÉCHEC"
                print(f"{r.evidence.reference or r.evidence.id[:8]:<6} {state:<6} fichier={r.file.status} "
                      f"chaîne={'ok' if r.chain.ok else '; '.join(r.chain.problems)}")
            return 0 if all(r.ok for r in reports) else 1

        if args.command == "chain":
            evidence = _resolve(service, args.intervention, args.evidence)
            check = service.verify_chain(evidence.id)
            for c in service.chain(evidence.id):
                print(f"{c.seq:>3} {c.ts_utc} {ACTION_LABELS[c.action]:<22} {c.actor:<16} "
                      f"détenteur={c.holder or '—'} {c.entry_hash[:16]}…")
            print("Chaîne : " + ("intègre" if check.ok else "ROMPUE — " + "; ".join(check.problems)))
            return 0 if check.ok else 1

        if args.command == "export":
            evidence = _resolve(service, args.intervention, args.evidence)
            result = service.export(evidence.id, args.to, args.actor, args.purpose)
            print(f"Copie vérifiée : {result.path}\n  sha256 : {result.sha256}")
            return 0

        text = service.custody_register_markdown(args.intervention)
        if args.output:
            with open(args.output, "x", encoding="utf-8") as handle:  # jamais d'écrasement
                handle.write(text)
            print(f"Registre écrit : {args.output}")
        else:
            print(text)
        return 0
    except (DatabaseError, ValueError, OSError) as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
