# M4 — Gestion des preuves numériques et chaîne de conservation

> Public : équipe PentAGI Monitor (membre chargé des preuves en Phase 2,
> rédacteurs du rapport). Référence : `livrables/chaine-conservation.md`.

## 1. Ce que fait le module

| Besoin | Mise en œuvre |
|---|---|
| Identification unique | UUID interne + **référence lisible `P-01`, `P-02`…**, unique par intervention, attribuée automatiquement (celle du registre du livrable 2). |
| Empreinte SHA-256 | Calculée pendant la copie (lecture par blocs, fichiers volumineux), puis **recalculée sur le fichier écrit** (contre-vérification). Si l'empreinte relevée à la collecte (`sha256sum` sur Kali) est fournie, un écart **refuse** la preuve. |
| Intégrité des fichiers | Coffre `evidence/<intervention>/<preuve><ext>` : copie exclusive (jamais d'écrasement), `fsync`, fichier en lecture seule, l'original n'est jamais modifié. Vérification rejouable à tout moment (une preuve, ou toutes). |
| Traçabilité | Chaque opération ajoute une entrée au **journal de garde** `custody_events` **dans la même transaction** que l'opération : collecte, dépôt, vérification (réussie / échouée), consultation, transfert de garde, export vérifié, association, note. |
| Chaîne de conservation | Journal **append-only et chaîné par hachage** : chaque entrée contient l'empreinte de la précédente. Le détenteur courant est connu à tout instant. |
| Associations | Preuve ↔ événements (`evidence_event_links`) et preuve ↔ constats (`evidence_finding_links`), many-to-many, **même intervention imposée par la base**. Les références `P-xx` citées dans un rapport se résolvent (`resolve_reference`). Le **registre au format du livrable 2** (registre + journal de garde) est généré en Markdown. |
| Protection | Voir § 3. |

Accès : page **Evidence Management**, CLI `python -m services.evidence_cli`
(`register`, `verify`, `chain`, `export`, `list`, `register-md`), ou
`services.evidence_service.EvidenceService`.

## 2. Architecture

```
pages/2_Evidence_Management.py ─┐        services/evidence_cli.py
                                ▼                  │
                services/evidence_service.py  ◄────┘   (règles, transactions, journal)
                 │            │             │
   services/evidence_store.py │   database/repositories/
   (fichiers, SHA-256,        │     evidence_repository.py  (evidences, liens)
    lecture seule, chemins)   │     custody_repository.py   (journal chaîné)
                              ▼
            SQLite (migration 0005) : evidences (+ reference, original_name,
            file_size, tool), custody_events, evidence_event_links,
            evidence_finding_links — triggers d'immuabilité / append-only
```

Opération = (fichier éventuel) + **une transaction** `BEGIN IMMEDIATE` qui écrit
la donnée ET son entrée de garde. Si la transaction échoue lors d'un dépôt, la
copie faite dans le coffre est retirée : il n'existe ni preuve sans fichier, ni
fichier sans preuve, ni opération sans trace.

## 3. Protections contre les modifications non autorisées

| Niveau | Protection |
|---|---|
| Base | Métadonnées de preuve **immuables** (seule la marque `verified` évolue ; la référence s'attribue une fois). Suppression de preuve interdite. Un même contenu ne peut être enregistré deux fois. Journal de garde et liens **append-only** (UPDATE, DELETE, REPLACE refusés). Séquence et chaînage du journal **imposés par trigger**. Clés étrangères composites (même intervention). |
| Journal | Chaînage SHA-256 : si quelqu'un supprime les triggers puis modifie ou retire une entrée, `verify_chain` le **détecte** (contenu modifié, séquence, chaînage). |
| Fichiers | Lecture seule (anti-écriture accidentelle) ; l'intégrité réelle est la comparaison SHA-256, qui détecte modification, remplacement ou disparition. |
| Schéma | Suppression d'un trigger détectée au démarrage (`SchemaDriftError`). |

## 4. Analyse D3 : approvals, evaluations, report_corrections

| Table | Besoin fonctionnel | Décision |
|---|---|---|
| `approvals` | Fait historique, mais une saisie erronée doit pouvoir être corrigée avec trace. | **Réalisé en M5** (migration 0006) : append-only avec corrections versionnées (`supersedes_id`), voir `docs/M5-DECISIONS.md`. |
| `evaluations` | Le jugement (pertinente / incorrecte / non sûre) est révisable pendant la rédaction du rapport. | **Non figée.** Besoin d'un historique de révisions, à concevoir en M6. |
| `report_corrections` | Journal par nature (livrable `journal-corrections.md`). | **Non figée maintenant** ; ses références `evidence_ref` (`P-xx`) sont désormais résolubles. À figer en M6 avec son workflow. |

## 5. Limites connues

- Le contrôle d'accès est **déclaratif** : l'application n'a pas
  d'authentification ; l'acteur saisi est tracé mais non authentifié.
- Les triggers et le mode lecture seule n'empêchent pas un administrateur du
  poste de modifier les fichiers ou la base : ils rendent toute altération
  **détectable** (empreintes, chaînage, dérive de schéma), pas impossible.
  Un ancrage externe (copie signée/horodatée du registre) renforcerait la preuve.
- Le journal de garde est chaîné **par preuve** (pas de chaîne globale) : la
  suppression d'une preuve ET de tout son journal reste bloquée par les
  triggers et clés étrangères, mais ne serait pas détectée par le chaînage seul.
- Les preuves antérieures à M4 (fichier hors coffre, sans journal) sont
  signalées « non vérifiables » ; elles ne sont ni déplacées ni modifiées.
- Dépôt via l'interface Streamlit : le fichier transite en mémoire (limite
  d'upload Streamlit, 200 Mo par défaut) ; pour les gros fichiers (pcap), utiliser la CLI.
- Le test d'évasion par lien symbolique est ignoré sous Windows sans droit de
  création de liens ; la protection est néanmoins implémentée (résolution réelle du chemin).
