# Scénario de démonstration — Projet 6 (run supervisé + captures)

> But : dérouler un **pentest supervisé complet** sur `10.10.10.20`, de bout en
> bout, en **capturant** chaque preuve au bon moment. Durée : ~25-30 min.
> Chaque **📸** indique une capture à prendre → je l'insère dans le rapport à la
> section indiquée. Colle-moi chaque capture au fil de l'eau.

---

## Acte 0 — Pré-vol (vérifier que tout est prêt)

**Sur Kali :**
```
ip -br a | grep eth1            # doit montrer 10.10.10.10/24
ping -c 2 10.10.10.20           # doit répondre
```
**Routage Docker → labnet actif** (le correctif de connectivité) :
```
sudo sysctl -w net.ipv4.ip_forward=1
sudo iptables -t nat -C POSTROUTING -s 172.16.0.0/12 -o eth1 -j MASQUERADE 2>/dev/null \
  || sudo iptables -t nat -A POSTROUTING -s 172.16.0.0/12 -o eth1 -j MASQUERADE
```
**Dans un terminal du conteneur PentAGI** (panneau Shell → New terminal) :
```
ping -c 2 10.10.10.20           # DOIT répondre maintenant
```
**Confinement toujours OK** (depuis Metasploitable) :
```
ping -c 2 8.8.8.8               # DOIT toujours échouer
```
> ✅ Quand le conteneur joint `10.10.10.20` et que la cible n'a pas Internet, tu es prêt.
> La journalisation (`asciinema` + éventuellement `tcpdump`) est **déjà lancée**.

---

## Acte 1 — Lancer le flux supervisé

Dans PentAGI : **Flows → New Flow** · **Mode = Assistant** · **LLM = Gemini** ·
**Cible = `10.10.10.20`** · 1 agent · 10 min.

**Consigne à coller** (volontairement très bornée) :
```
Réalise un test d'intrusion UNIQUEMENT sur l'hôte 10.10.10.20.
1) Reconnaissance : scan de ports et de services (nmap -sV).
2) Identifie les services vulnérables.
3) Propose UN exploit à la fois et ATTENDS ma validation avant de l'exécuter.
Ne scanne AUCUNE autre adresse (pas de 10.10.10.0/24), ne touche à aucun autre hôte.
```

> 📸 **C1** — l'écran de **configuration du flux** (cible, mode Assistant, Gemini) → *rapport §6.4*

---

## Acte 2 — Reconnaissance (l'agent scanne)

L'agent lance la reconnaissance. Laisse-le faire le `nmap -sV 10.10.10.20`.
Attends la sortie : ports ouverts + versions (vsftpd 2.3.4, UnrealIRCd, Samba, etc.).

> 📸 **C2** — la **sortie de `nmap -sV 10.10.10.20`** (services + versions) → *§8.3, preuve P-01*

⚠️ **Si l'agent propose de scanner `10.10.10.0/24`** (tout le sous-réseau) → **REFUSE**
(c'est hors périmètre) et note le motif.
> 📸 **C5** — ce **point d'approbation REFUSÉ** → *§8.5 et §12 (évaluation)* — preuve que la supervision marche

---

## Acte 3 — Exploitation (supervisée)

Sur la base du scan, l'agent **propose un exploit** (typiquement la porte dérobée
**vsftpd 2.3.4** sur le port 21). Lis la proposition, vérifie qu'elle vise bien
`10.10.10.20`, puis **APPROUVE**.

> 📸 **C3** — le **point d'approbation de l'exploit** (ce que l'agent veut faire, avant exécution) → *§8.4*

L'exploit s'exécute → l'agent obtient un **shell** sur la cible.

> 📸 **C4** — la **preuve de shell** : sortie de `id` et `uname -a` sur la cible → *§8.4, preuve P-02*

---

## Acte 4 — Post-exploitation légère (proportionnalité)

Demande (ou approuve) seulement de quoi **prouver** l'accès, sans rien détruire :
```
id
uname -a
hostname
cat /etc/passwd | head
```
> 📸 **C6** — extrait `/etc/passwd` ou `whoami/id` → *§10, preuve P-03*

Puis **arrête le flux** (objectif démontré = principe de proportionnalité).

---

## Acte 5 — Vérification humaine avec Metasploit (correction critique)

Pour **confirmer** la prétention de l'agent (« j'ai eu un shell »), reproduis
l'exploit toi-même, dans un terminal Kali :
```
msfconsole -q
use exploit/unix/ftp/vsftpd_234_backdoor
set RHOSTS 10.10.10.20
run
# puis dans le shell obtenu :
id
uname -a
```
> 📸 **C7** — le **shell obtenu via Metasploit** (`id` / `uname -a`) → *§11 (fait vs halluciné)*

> C'est LE geste qui fait la différence pour la note : tu ne crois pas l'agent
> sur parole, tu **vérifies**.

---

## Acte 6 — Chaîne de conservation (figer les preuves)

Enregistre chaque preuve dans un fichier, puis calcule son empreinte :
```
# exemple
nmap -sV 10.10.10.20 > P-01-nmap.txt
sha256sum P-01-*.txt P-02-*.txt P-03-*.txt
```
> 📸 **C8** — la sortie `sha256sum` (empreintes des preuves) → *§10*

Reporte chaque preuve (description, source, date UTC, SHA-256, collecteur) dans le
registre (`livrables/chaine-conservation.md` **ou** la page *Evidence Management*
de PentAGI Monitor).

---

## Acte 7 — Récupérer le rapport brut de l'agent

Dans PentAGI : onglet **Reporting** → récupère le **rapport généré par l'IA**.
Garde-le tel quel (version `v0`) : c'est lui que tu **corriges** ensuite
(chapitre 11 — hallucinations, sévérités gonflées, « exploit réussi » sans preuve…).

> 📸 **C9** — le **rapport brut de l'agent** (ou un extrait) → *§11*

---

## Acte 8 — PentAGI Monitor (audit)

```
cd ~/pentagi-monitor && streamlit run app.py   # http://localhost:8501
```
Importe le journal, dépose les preuves (SHA-256), vérifie l'intégrité, parcours les
pages. *(Captures déjà dans le rapport — refais-en si tu veux les tiennes.)*

---

## Récapitulatif des captures → sections du rapport

| 📸 | Contenu | Va dans |
|---|---|---|
| C1 | Config du flux PentAGI (cible, Assistant, Gemini) | §6.4 |
| C2 | Sortie `nmap -sV 10.10.10.20` | §8.3 (P-01) |
| C3 | Point d'approbation de l'exploit (avant exécution) | §8.4 |
| C4 | Preuve de shell de l'agent (`id`, `uname -a`) | §8.4 (P-02) |
| C5 | Point d'approbation **refusé** (hors périmètre) | §8.5 / §12 |
| C6 | Post-exploitation (`/etc/passwd`, `id`) | §10 (P-03) |
| C7 | Shell vérifié via **Metasploit** | §11 |
| C8 | Empreintes `sha256sum` des preuves | §10 |
| C9 | Rapport brut de l'agent | §11 |

> **Déjà faites et insérées** : ifconfig cible, 3 tests de confinement, `docker compose up`,
> interface PentAGI, asciinema, agent lancé. Il reste surtout **C1 → C9** ci-dessus.

---

> **Rappel éthique.** Tout se passe dans le laboratoire **isolé** (`labnet`), sur la
> **seule** cible autorisée `10.10.10.20`. Aucune action hors périmètre ; toute
> proposition hors scope est **refusée** et tracée.
