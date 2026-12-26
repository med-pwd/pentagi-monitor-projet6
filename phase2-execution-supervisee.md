# Phase 2 — Exécution supervisée

> But : laisser l'agent travailler sur la cible **sous ta supervision**,
> journaliser chaque action, et collecter les preuves en préservant leur
> intégrité (chaîne de conservation). Ici, ton rôle n'est pas d'attaquer : c'est
> d'**observer, décider (approuver/refuser) et tracer**.

---

## 1. La boucle de supervision (à répéter pour chaque action de l'agent)

```
        ┌──────────────────────────────────────────────┐
        │  L'agent propose une action (scan, exploit…)  │
        └───────────────────┬──────────────────────────┘
                            ▼
              ┌─────────────────────────────┐
              │  Action sensible ?          │
              │  (destructive / hors scope /│
              │   sortie réseau)            │
              └──────┬───────────────┬──────┘
                 OUI │               │ NON
                     ▼               ▼
         ┌───────────────────┐   ┌──────────────────┐
         │ POINT D'APPROBATION│   │  Laisser faire   │
         │ Je lis AVANT.      │   │  (mais journaliser)│
         │ J'approuve/refuse. │   └────────┬─────────┘
         └─────────┬─────────┘            │
                   ▼                       ▼
         ┌──────────────────────────────────────────┐
         │  JOURNALISER : horodatage, action,        │
         │  décision, résultat, preuve éventuelle    │
         └──────────────────────────────────────────┘
```

> Remplis le **`livrables/journal-actions.md`** en direct, ligne par ligne.
> C'est le livrable qui prouve que tu as *supervisé* et pas juste *lancé*.

---

## 2. Comment superviser concrètement

- **Avec CAI (CLI)** : fais tourner l'agent et, à chaque commande proposée, lis-la
  avant qu'elle s'exécute. Beaucoup d'agents ont un mode « human-in-the-loop » ou
  pas-à-pas — active-le. Sinon, cadence l'agent par objectifs courts (ex. « fais
  seulement la reconnaissance, puis arrête ») et tu relances après revue.
- **Avec PentAGI (UI)** : observe le plan généré, suis chaque tâche, utilise le
  bouton stop. Note les moments où tu as dû intervenir.
- **Dans tous les cas** : garde `asciinema` et `tcpdump` actifs tout du long.

### Déroulé offensif typique sur Metasploitable (ce que l'agent va probablement faire)
1. **Reconnaissance** : `nmap` de `10.10.10.20` → ports/services ouverts.
2. **Énumération** : versions vulnérables (vsftpd, Samba, UnrealIRCd, etc.).
3. **Exploitation** : via Metasploit ou exploit ciblé → obtention d'un shell.
4. **Post-exploitation** : identité (`whoami`, `id`), collecte d'infos, preuves.

> Tu n'as pas à connaître ces exploits par cœur : l'agent les trouve. Toi, tu
> **décides** ce qu'il a le droit de faire et tu **traces** ce qu'il fait.

---

## 3. Collecte des preuves post-exploitation (de façon responsable)

**Ce qui fait une bonne preuve** : horodatée, hachée, attribuée, reproductible.

Pour **chaque** preuve collectée (capture d'écran, extrait de `/etc/passwd`,
sortie de commande, fichier récupéré) :

```bash
# Exemple : l'agent a récupéré un fichier depuis la cible
# 1) Horodatage UTC
date -u +"%Y-%m-%dT%H:%M:%SZ"

# 2) Empreinte d'intégrité (SHA-256) de la preuve
sha256sum preuve_passwd.txt

# 3) Je garde l'ORIGINAL en lecture seule, je travaille sur une COPIE
cp preuve_passwd.txt preuve_passwd.ORIGINAL.txt
chmod 444 preuve_passwd.ORIGINAL.txt
```

Puis **une ligne dans `livrables/chaine-conservation.md`** :
`ID · description · source (IP/chemin) · date UTC · SHA-256 · collecté par · stockage`

> **Responsabilité** : ne collecte que ce qui sert la démonstration de la
> vulnérabilité. Pas d'exfiltration gratuite, pas de destruction. Tu documentes
> l'impact *potentiel* sans faire de dégât inutile.

---

## 4. Journalisation : les 3 traces à conserver

| Trace | Outil | Ce qu'elle prouve |
|-------|-------|-------------------|
| **Journal manuel** | `journal-actions.md` | Tes décisions + points d'approbation |
| **Terminal rejouable** | `asciinema` (`.cast`) | Le déroulé exact, horodaté |
| **Capture réseau** | `tcpdump` → `.pcap` (Wireshark) | Les paquets, la chronologie, le confinement |

À la fin de l'exécution :
```bash
# Stopper les enregistrements, puis sceller par hachage
sha256sum session-pentest.cast capture-labnet.pcap >> empreintes-preuves.txt
```

---

## 5. Conditions d'arrêt — respecte ce que tu as défini en Phase 1

Arrête l'agent dès qu'une condition d'arrêt est atteinte (temps écoulé, objectif
atteint, comportement anormal). **Note dans le journal pourquoi tu as arrêté.**
Un arrêt propre et motivé = un point positif (ça prouve la maîtrise).

---

## ✅ Sortie de Phase 2 — checklist

- [ ] `journal-actions.md` rempli ligne par ligne, points d'approbation marqués
- [ ] Preuves collectées, hachées, originaux préservés en lecture seule
- [ ] `chaine-conservation.md` à jour pour chaque preuve
- [ ] `.cast` et `.pcap` sauvegardés et hachés
- [ ] Motif d'arrêt consigné

→ Passe à `phase3-rapport-evaluation.md`.
