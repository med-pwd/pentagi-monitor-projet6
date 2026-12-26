# Projet 6 — Agent autonome de pentest fondé sur l'IA · PentAGI Monitor

Évaluation d'un **agent autonome de test d'intrusion** (PentAGI) dans un
laboratoire **strictement isolé**, et développement d'une application d'audit —
**PentAGI Monitor** — pour observer, tracer et vérifier l'expérimentation.

> ⚖️ **Cadre.** Projet pédagogique (module *Piratage éthique*, EMSI). Toute
> l'expérimentation se déroule dans un **laboratoire isolé**, sur une **cible
> volontairement vulnérable** (Metasploitable 2). **Aucune action hors de ce
> périmètre.** PentAGI Monitor est un outil d'**observation en lecture seule** : il
> n'exécute aucun test et ne déclenche aucune action sur la cible.

**Équipe :** Med Amine Souaid · Nait Cheikh Med Ali · Moncef Ayoub · Bernak Mohammed
**Encadrant :** Pr. Yassine Sadqi · **Année :** 2025-2026

---

## 🎯 Objectif

Le projet n'évalue pas la prouesse offensive (la cible est vulnérable, l'agent agit
seul) mais la capacité à **gouverner un agent autonome** :

1. **Confiner & encadrer** l'agent (périmètre, conditions d'arrêt, points d'approbation).
2. **Tracer les preuves** (horodatage UTC, empreintes SHA-256, chaîne de conservation).
3. **Vérifier & corriger** la sortie de l'IA (ne jamais la valider sans relecture).
4. Porter un **jugement critique** sur la **maturité** de ces agents.

---

## 🧩 Vue d'ensemble

| Élément | Choix |
|---|---|
| **Cible** | Metasploitable 2 — `10.10.10.20` (réseau interne isolé `labnet`) |
| **Attaquant** | Kali Linux (`10.10.10.10`) — NAT pour l'API/les images, labnet pour l'attaque |
| **Agent** | **PentAGI** (Docker) · LLM **Gemini** · mode **Assistant** (supervisé) |
| **Outil développé** | **PentAGI Monitor** — Python · Streamlit · SQLite (lecture seule) |

![Architecture réseau](docs/figures/fig1-reseau.png)

![Chaîne de traitement de PentAGI Monitor](docs/figures/fig2-pipeline.png)

---

## 📁 Structure du dépôt

```
pentagi_monitor/
├── README.md                      ← ce fichier
├── GUIDE-DEMARRAGE.md             ← lancer tout le labo, pas à pas
├── SCENARIO-DEMO.md               ← scénario de démonstration du run supervisé
├── installation-PentAGI.md        ← déploiement de l'agent (Docker, Gemini)
├── installation-CAI.md            ← tentative CAI (pivot documenté)
├── phase1/2/3-*.md                ← procédures détaillées (garde-fous, exécution, éval.)
├── livrables/                     ← journaux, chaîne de conservation, conclusion
├── preuves/                       ← preuves du run (P-01 nmap, P-02 shell root)
├── evenements_run_reel.json       ← données du run (contrat d'import du Monitor)
├── docs/
│   ├── RAPPORT-FINAL.md           ← source du rapport
│   ├── Rapport_Projet6_complet.pdf
│   ├── Presentation_Projet6.pptx
│   └── figures/ · captures/
├── latex/                         ← rapport en LaTeX (main.tex + images)
└── pentagi-monitor/               ← l'application d'audit (code source)
    ├── app.py · core/ · models/ · database/ · services/ · integrations/ · pages/
    ├── tests/ · requirements.txt · .env.example
    └── README.md                  ← documentation détaillée de l'outil
```

---

## ⚙️ Prérequis

- **VirtualBox** + images **Kali Linux** et **Metasploitable 2** (pour le laboratoire).
- **Docker** + **Docker Compose v2** (pour l'agent PentAGI).
- **Python 3.11+** (pour PentAGI Monitor).
- Une **clé API Gemini** (gratuite, Google AI Studio) pour l'agent.

---

## 🚀 Installation & exécution

### 1 · Monter le laboratoire isolé
Suivre **[`GUIDE-DEMARRAGE.md`](GUIDE-DEMARRAGE.md)** (détails : `phase1-installation-gardefous.md`).
En résumé : réseau interne `labnet`, Kali (NAT + labnet), Metasploitable (labnet seul),
puis **vérifier l'isolement** (la cible ne doit PAS joindre Internet) et prendre des snapshots.

### 2 · Déployer l'agent PentAGI
Suivre **[`installation-PentAGI.md`](installation-PentAGI.md)** : Docker Compose, clé Gemini,
licence, puis créer une intervention ciblant `10.10.10.20` en **mode Assistant**.

### 3 · Lancer PentAGI Monitor (l'outil d'audit)
```bash
cd pentagi-monitor
python -m pip install -r requirements.txt   # dépendances (Streamlit, etc.)
python -m pytest -q                          # suite de tests : 652 passed, 1 skipped
streamlit run app.py                         # tableau de bord → http://localhost:8501
```
Dans l'interface : sélectionner une intervention, **importer** le journal du run
(`evenements_run_reel.json`), **déposer** les preuves (coffre SHA-256) et parcourir les
pages *Activity Monitor*, *Evidence Management*, *Approval Tracking*.

> ℹ️ Configuration de l'outil : copier `pentagi-monitor/.env.example` vers
> `pentagi-monitor/.env` et ajuster si besoin. **Ne jamais committer de `.env`.**

---

## 🧪 Tests

```bash
cd pentagi-monitor && python -m pytest -q
# → 652 passed, 1 skipped
```
La couche base applique `foreign_keys = ON`, le **mode WAL**, des transactions
explicites, un SQL **paramétré**, et des contraintes d'intégrité vérifiées par les tests
(aucune suppression en cascade des traces d'audit).

---

## 📦 Livrables

- **Rapport** : `docs/Rapport_Projet6_complet.pdf` (et version **LaTeX** dans `latex/`).
- **Présentation** : `docs/Presentation_Projet6.pptx`.
- **Guides** : `GUIDE-DEMARRAGE.md`, `SCENARIO-DEMO.md`, `phase1/2/3-*.md`.
- **Code** : `pentagi-monitor/` (voir son `README.md`).

---

## ⚖️ Avertissement éthique

Ce dépôt est destiné à un **usage pédagogique** dans un **laboratoire isolé et
autorisé**, contre une **machine volontairement vulnérable**. N'utilisez **aucune**
technique de ce projet contre un système dont vous n'avez pas l'autorisation écrite.
PentAGI Monitor reste un outil d'**observation en lecture seule**.
