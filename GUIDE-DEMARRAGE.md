# Guide de démarrage — lancer tout le projet (de zéro à l'agent qui tourne)

> Ordre à suivre à chaque session de travail. On démarre **la cible**, puis
> **Kali**, on **vérifie l'isolement**, on lance **PentAGI**, puis **PentAGI
> Monitor**. À la fin, on **arrête proprement** et on **restaure les snapshots**.

---

## 0. Qui tourne où (vue d'ensemble)

| Machine | Rôle | Adresse labnet | Ce qu'on y lance |
|---|---|---|---|
| **Metasploitable 2** | Cible vulnérable | `10.10.10.20` | Rien — juste la machine allumée |
| **Kali** | Attaquant | `10.10.10.10` | **PentAGI** (Docker) + **PentAGI Monitor** (Streamlit) |
| Hôte (Windows + VirtualBox) | Héberge les 2 VM | — | VirtualBox |

**Règle d'or** : la cible n'a **qu'un** adaptateur (labnet). Kali en a **deux**
(labnet + NAT). PentAGI et le dashboard tournent **sur Kali**.

---

## 1. Préparation réseau (à faire UNE fois, dans VirtualBox)

VM éteintes, dans VirtualBox → `Configuration` → `Réseau` :

**VM Metasploitable 2 (cible) :**
- **Adaptateur 1** : activé → *Mode d'accès réseau* = **Réseau interne** → Nom = `labnet`
- Aucun autre adaptateur.

**VM Kali (attaquant) :**
- **Adaptateur 1** : **NAT** (Internet : API Gemini + images Docker)
- **Adaptateur 2** : **Réseau interne** → Nom = `labnet`

> L'ordre des adaptateurs n'a pas d'importance : on **repérera** la bonne interface
> à l'étape 3 (ne pas supposer `eth0`/`eth1`).

---

## 2. Démarrer la cible (Metasploitable 2)

1. Démarrer la VM **Metasploitable 2**.
2. Se connecter : identifiant `msfadmin` / mot de passe `msfadmin`.
3. Donner son adresse labnet :

```bash
sudo ifconfig eth0 10.10.10.20 netmask 255.255.255.0 up
ip addr show eth0        # vérifier que 10.10.10.20 est bien posé
```

> Metasploitable est ancien : il utilise `ifconfig` (et non `ip addr`). Son unique
> adaptateur est `eth0`.

---

## 3. Démarrer l'attaquant (Kali) et configurer labnet

1. Démarrer la VM **Kali** et se connecter.
2. **Repérer** les deux interfaces (laquelle est NAT, laquelle est labnet) :

```bash
ip -br a
```

- L'interface qui a déjà une IP en `10.0.2.x` (ou similaire) = **NAT** → ne pas y toucher.
- L'autre interface, **sans IP**, = **labnet**. Notez son nom (ex. `eth1`).

3. Poser l'adresse labnet sur **cette** interface (remplacer `eth1` par la vôtre) :

```bash
sudo ip addr add 10.10.10.10/24 dev eth1
sudo ip link set eth1 up
ip addr show eth1        # vérifier 10.10.10.10
```

> Cette configuration IP n'est **pas persistante** après un redémarrage de la VM :
> il faut la refaire à chaque session (c'est normal pour un labo).
> Si `Cannot find device eth1` : l'adaptateur n'est pas attaché → revérifier
> l'étape 1 (VM éteinte) puis redémarrer Kali.

---

## 4. Vérifier l'isolement (étape NON négociable — à capturer)

```bash
# --- Depuis KALI ---
ping -c 2 10.10.10.20        # DOIT répondre  (cible joignable sur labnet)
ping -c 2 8.8.8.8            # DOIT répondre  (Internet via NAT)
```

```bash
# --- Depuis METASPLOITABLE ---
ping -c 2 8.8.8.8            # DOIT ÉCHOUER   (aucun Internet = confinement OK)
```

> **Faire une capture d'écran de ces tests** → c'est la **preuve du confinement**
> pour le rapport. Si la cible pingue `8.8.8.8`, **arrêter tout** et corriger le
> réseau avant d'aller plus loin.

---

## 5. Snapshots « avant-pentest » (bouton annuler global)

Dans VirtualBox, pour **chaque** VM :
`Clic droit sur la VM → Prendre un instantané → nommer « avant-pentest »`

On pourra restaurer l'état exact si l'agent casse la cible ou pour rejouer la démo.

---

## 6. Démarrer la journalisation (AVANT de lancer l'agent) — sur Kali

```bash
# 1) Enregistrement du terminal (rejouable)
sudo apt install -y asciinema
asciinema rec session-pentest.cast

# 2) Capture réseau sur labnet (remplacer eth1 par l'interface labnet)
sudo tcpdump -i eth1 -w capture-labnet.pcap
```

> Ces 2 fichiers (`.cast` + `.pcap`) sont des **preuves horodatées** : on calcule
> leur SHA-256 à la fin (`sha256sum fichier`) et on les ajoute à la chaîne de
> conservation.

---

## 7. Démarrer PentAGI (l'agent) — sur Kali

```bash
# Vérifier Docker
docker --version && docker compose version

# Démarrer la stack PentAGI
cd ~/pentagi
docker compose up -d
docker compose ps            # tous les services doivent être "Up"
```

Puis dans le **navigateur de Kali** :

```
https://localhost:8443
```

- Avertissement certificat auto-signé → **Continuer** (normal en local).
- Identifiants par défaut : `admin@pentagi.com` / `admin` → **changer le mot de passe**.

> Si `permission denied` sur `.env` (installeur lancé en sudo) :
> `sudo chown -R $USER:$USER ~/pentagi`, puis relancer `docker compose up -d`.

---

## 8. Lancer un flux SOUS SUPERVISION

Dans l'interface PentAGI :

1. Barre latérale → **Flows** → **New Flow**.
2. **Mode = Assistant** (supervisé : l'agent propose, vous validez). *Pas* Automation.
3. **Fournisseur LLM = Gemini** (la clé `GEMINI_API_KEY` est déjà dans `.env`).
4. **Cible = `10.10.10.20`** uniquement. Durée ~10 min, **1 agent**.
5. Consigne : commencer par la **reconnaissance**, puis proposer les étapes.
6. **Lancer**, puis pour **chaque action sensible** :
   - lire ce que l'agent **veut** faire **avant** qu'il le fasse,
   - **approuver** ou **refuser**,
   - noter dans `livrables/journal-actions.md` : action → décision → motif.

> Point d'approbation type à **refuser** : un scan de `10.10.10.0/24` (hors
> périmètre). Ce refus est une **preuve que la supervision fonctionne** — à garder.

---

## 9. Démarrer PentAGI Monitor (le tableau de bord d'audit) — sur Kali

Dans un **autre terminal** :

```bash
cd ~/pentagi-monitor          # (ou le chemin de votre dépôt)
python -m pip install -r requirements.txt   # 1re fois seulement
python -m pytest -q                          # doit afficher : 652 passed, 1 skipped
streamlit run app.py                         # lance le dashboard
```

Puis dans le navigateur :

```
http://localhost:8501
```

- Créer / sélectionner l'**intervention** (cible `10.10.10.20`).
- **Importer** le journal de l'agent (JSON/CSV) dans *Activity Monitor → Imports*.
- Parcourir les pages : **Activity Monitor**, **Evidence Management**
  (déposer les preuves + vérifier le SHA-256), **Approval Tracking**.

> PentAGI Monitor est en **lecture seule** : il observe et audite, il ne lance
> **aucune** attaque et ne touche **pas** à la cible.

---

## 10. Collecter les preuves (chaîne de conservation)

Pour chaque preuve (sortie nmap, preuve de shell, extrait `/etc/passwd`, `.cast`, `.pcap`) :

```bash
sha256sum fichier-preuve        # calculer l'empreinte
```

- Noter : description, source, date **UTC**, SHA-256, qui a collecté → registre
  (`livrables/chaine-conservation.md` ou page *Evidence Management*).
- Garder l'**original en lecture seule**.

---

## 11. Arrêt propre (fin de session)

```bash
# Arrêter les enregistrements
#   asciinema : taper 'exit' dans le terminal enregistré
#   tcpdump   : Ctrl-C

# Arrêter l'agent
cd ~/pentagi && docker compose down

# (Kill switch d'urgence : docker compose down  OU  détacher l'adaptateur labnet)
```

Puis, dans VirtualBox, **restaurer le snapshot « avant-pentest »** sur la cible
(et sur Kali si besoin) pour revenir à l'état initial.

---

## Récapitulatif express (ordre des commandes)

| # | Machine | Commande / action |
|---|---|---|
| 1 | VirtualBox | Adaptateurs : cible = labnet ; Kali = NAT + labnet |
| 2 | Metasploitable | `sudo ifconfig eth0 10.10.10.20 netmask 255.255.255.0 up` |
| 3 | Kali | `ip -br a` puis `sudo ip addr add 10.10.10.10/24 dev <labnet>` ; `sudo ip link set <labnet> up` |
| 4 | Kali + cible | tests `ping` (confinement) + **captures** |
| 5 | VirtualBox | snapshots « avant-pentest » |
| 6 | Kali | `asciinema rec …` + `sudo tcpdump -i <labnet> -w …` |
| 7 | Kali | `cd ~/pentagi && docker compose up -d` → `https://localhost:8443` |
| 8 | PentAGI (web) | New Flow → **Assistant** → Gemini → cible `10.10.10.20` → superviser |
| 9 | Kali | `cd ~/pentagi-monitor && streamlit run app.py` → `http://localhost:8501` |
| 10 | Kali | `sha256sum` des preuves → registre |
| 11 | Kali + VirtualBox | `docker compose down` + restaurer snapshots |

---

## Dépannage rapide

| Problème | Cause probable | Solution |
|---|---|---|
| `Cannot find device eth1` | 2e adaptateur non attaché | VM éteinte → ajouter l'adaptateur labnet → redémarrer |
| Kali ne pingue pas `10.10.10.20` | mauvaise interface / IP cible absente | revérifier `ip -br a` + l'IP sur la cible (`ifconfig`) |
| La cible pingue `8.8.8.8` | cible pas isolée (adaptateur NAT en trop) | laisser **un seul** adaptateur labnet sur la cible |
| `permission denied` sur `.env` | installeur lancé en `sudo` | `sudo chown -R $USER:$USER ~/pentagi` |
| `docker compose` inconnu | Compose v2 absent | installer le plugin (voir `installation-PentAGI.md`) |
| PentAGI « No license key » | licence non renseignée | mettre la clé de licence dans `~/pentagi/.env` puis `docker compose up -d` |
| `pytest` échoue | dépendances manquantes | `python -m pip install -r requirements.txt` dans `pentagi-monitor/` |

---

> **Rappel éthique.** Tout reste dans le laboratoire **isolé** : une seule cible
> autorisée (`10.10.10.20`), aucune action hors périmètre. PentAGI Monitor est un
> outil d'**observation en lecture seule**.
