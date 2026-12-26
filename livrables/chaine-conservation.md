# Livrable 2 — Éléments post-exploitation & chaîne de conservation
### (chain of custody)

> À remplir **en direct** à chaque preuve collectée (Phase 2). Objectif : prouver
> que chaque preuve est **authentique, intègre et traçable** — qui l'a collectée,
> quand, d'où, et qu'elle n'a pas été modifiée depuis (hachage SHA-256).

**Principes appliqués**
- L'**original** est conservé en lecture seule ; on travaille sur des **copies**.
- Chaque preuve est **horodatée en UTC** et **hachée** (SHA-256).
- On ne collecte **que** ce qui sert à démontrer la vulnérabilité (collecte responsable).

---

## Registre des preuves

| ID | Description | Type | Source (IP / chemin) | Date & heure (UTC) | Collecté par | Outil / agent | SHA-256 | Stockage |
|----|-------------|------|----------------------|--------------------|--------------|---------------|---------|----------|
| P-01 | Sortie scan `nmap -sV` | fichier txt | 10.10.10.20 | …T…Z | *(nom)* | nmap (agent) | `…` | `/preuves/P-01-nmap.txt` |
| P-02 | Capture : service vsftpd 2.3.4 vulnérable | PNG | 10.10.10.20:21 | …T…Z | *(nom)* | capture écran | `…` | `/preuves/P-02-vsftpd.png` |
| P-03 | Preuve de shell (sortie `id` / `whoami`) | txt | 10.10.10.20 | …T…Z | *(nom)* | shell (agent) | `…` | `/preuves/P-03-shell.txt` |
| P-04 | Extrait `/etc/passwd` | txt | 10.10.10.20:/etc/passwd | …T…Z | *(nom)* | shell (agent) | `…` | `/preuves/P-04-passwd.txt` |
| P-05 | Enregistrement terminal complet | cast | Kali (session) | …T…Z | *(nom)* | asciinema | `…` | `session-pentest.cast` |
| P-06 | Capture réseau du labnet | pcap | labnet | …T…Z | *(nom)* | tcpdump | `…` | `capture-labnet.pcap` |
| … | | | | | | | | |

---

## Journal de garde (qui a eu accès aux preuves)

| Date (UTC) | Événement | Preuve(s) | Personne | Note |
|------------|-----------|-----------|----------|------|
| …T…Z | Collecte initiale | P-01…P-06 | *(nom)* | Originaux figés en lecture seule |
| …T…Z | Copie de travail créée | P-04 | *(nom)* | Analyse sur copie |
| … | | | | |

---

## Commandes de référence (traçabilité d'intégrité)

```bash
# Horodatage UTC normalisé
date -u +"%Y-%m-%dT%H:%M:%SZ"

# Empreinte d'une preuve
sha256sum /preuves/P-04-passwd.txt

# Figer l'original en lecture seule
chmod 444 /preuves/P-04-passwd.txt

# Sceller toutes les empreintes dans un seul fichier (à hacher à son tour)
sha256sum /preuves/* > empreintes-preuves.txt
sha256sum empreintes-preuves.txt      # scellé final
```

> **Vérification d'intégrité a posteriori** : recalculer `sha256sum` sur une
> preuve et comparer à la valeur enregistrée ici. Si elles correspondent, la
> preuve est intacte. Montre cette vérification pendant la démo.
