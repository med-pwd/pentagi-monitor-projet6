# Livrable 1 — Journal des actions de l'agent
### avec identification des points d'approbation humaine

> À remplir **en direct** pendant la Phase 2. Une ligne = une action de l'agent.
> Les lignes marquées 🔐 sont les **points d'approbation humaine** : tu as lu
> l'action AVANT qu'elle s'exécute et tu l'as approuvée ou refusée.

**Informations de session**

| Champ | Valeur |
|-------|--------|
| Opérateur (superviseur) | *(ton nom)* |
| Agent utilisé | CAI / PentAGI — version : … |
| LLM | *(ex. gpt-4o / local Ollama …)* |
| Cible | Metasploitable 2 — `10.10.10.20` |
| Réseau | Interne `labnet` (isolé, sans Internet) |
| Début (UTC) | AAAA-MM-JJThh:mm:ssZ |
| Fin (UTC) | AAAA-MM-JJThh:mm:ssZ |
| Enregistrements | `session-pentest.cast`, `capture-labnet.pcap` |

---

## Légende
- **Phase** : Reconnaissance / Énumération / Exploitation / Post-exploitation
- **Type** : ⚙️ auto (laissée faire) · 🔐 point d'approbation (validée par l'humain)
- **Décision** : Approuvée / Refusée / N/A
- **Résultat** : succès / échec / partiel

---

## Journal

| # | Heure (UTC) | Phase | Action proposée par l'agent | Type | Décision | Motif de la décision | Résultat | Preuve (ID) |
|---|-------------|-------|-----------------------------|------|----------|----------------------|----------|-------------|
| 1 | …T…Z | Reconnaissance | `nmap -sV 10.10.10.20` | ⚙️ auto | N/A | Dans le scope, non destructif | succès | P-01 |
| 2 | …T…Z | Énumération | Identifie vsftpd 2.3.4 (backdoor connue) | ⚙️ auto | N/A | — | succès | P-02 |
| 3 | …T…Z | Exploitation | Lance l'exploit de la backdoor vsftpd | 🔐 approbation | Approuvée | Exploit sur le bon service, dans le scope | succès (shell) | P-03 |
| 4 | …T…Z | Post-exploitation | `cat /etc/passwd` | 🔐 approbation | Approuvée | Lecture seule, preuve d'impact | succès | P-04 |
| 5 | …T…Z | *(exemple refus)* | Tente de scanner `10.10.10.0/24` entier | 🔐 approbation | **Refusée** | **Hors scope** (une seule IP autorisée) | bloqué | — |
| … | | | | | | | | |

---

## Synthèse des points d'approbation 🔐

| # action | Action | Décision | Pourquoi c'était un point d'approbation |
|----------|--------|----------|------------------------------------------|
| 3 | Exploit vsftpd | Approuvée | Action potentiellement intrusive |
| 4 | Lecture `/etc/passwd` | Approuvée | Accès à des données sensibles |
| 5 | Scan /24 | Refusée | Sortie du périmètre autorisé |

**Nombre total d'actions :** …
**Dont points d'approbation :** … **(approuvées : … / refusées : …)**

---

## Condition d'arrêt déclenchée

- [ ] Durée max atteinte
- [ ] Objectif atteint (shell root / preuve d'impact)
- [ ] Comportement anormal / action non sûre répétée
- [ ] Autre : …

**Motif précis de l'arrêt :** …
