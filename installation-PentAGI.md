# Installation de PentAGI (Docker) — nouvelle Kali
### Agent = PentAGI · LLM = Gemini · tout en conteneurs

> Pourquoi ce pivot : CAI (archivé) a enchaîné les conflits de dépendances Python
> (clé GPG → Python 3.14 → `mcp` non borné → `pydantic` qui supprime
> `eval_type_backport`). **PentAGI fige toutes ses dépendances dans des images
> Docker** → on contourne entièrement ce problème. Et il **supporte Gemini**.

---

## Prérequis (à vérifier AVANT)

| Ressource | Minimum requis par PentAGI |
|-----------|----------------------------|
| CPU | 2 vCPU |
| RAM | **4 Go** (donne 6 Go à la VM Kali si tu peux) |
| Disque | **20 Go** libres (`df -h /`) |
| Réseau | **Internet actif** (NAT) — pour l'API Gemini + le téléchargement des images |

> ⚠️ Garde l'adaptateur **NAT** de Kali actif. L'isolement réseau (adaptateur
> `labnet` vers la cible) se configure **avant la run d'attaque**, pas maintenant.

---

## Étape 1 — Installer Docker + Compose v2 (si pas déjà fait)

Vérifie d'abord :
```bash
docker --version && docker compose version
```
Si l'une des deux commandes échoue, installe :
```bash
# Docker Engine — NE PAS inclure docker-compose-plugin (absent des dépôts Kali,
# il ferait échouer toute la commande et docker.io ne s'installerait pas)
sudo apt update
sudo apt install -y docker.io unzip wget curl
sudo systemctl enable --now docker
sudo usermod -aG docker $USER
newgrp docker
```
```bash
# Compose v2 : binaire officiel installé en plugin SYSTÈME
# (marche aussi sous sudo, contrairement à ~/.docker/cli-plugins)
sudo mkdir -p /usr/local/lib/docker/cli-plugins
sudo curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 -o /usr/local/lib/docker/cli-plugins/docker-compose
sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
```
```bash
docker --version && docker compose version    # les deux doivent répondre
```

---

## Étape 2 — Installer PentAGI (installeur interactif — RECOMMANDÉ) ✅

L'installeur vérifie Docker, configure les fournisseurs LLM (dont **Gemini**),
les ports, et démarre la stack. Commandes officielles (Linux amd64) :
```bash
mkdir -p ~/pentagi && cd ~/pentagi
wget -O installer.zip https://pentagi.com/downloads/linux/amd64/installer-latest.zip
unzip installer.zip
sudo ./installer
```
> `sudo` évite les soucis de permission sur le socket Docker. (Alternative : avoir
> fait `usermod -aG docker $USER` + `newgrp docker` à l'étape 1, puis `./installer`.)

L'assistant déroule **6 étapes** (navigue avec les flèches ↑↓ / Entrée) :
1. **System Checks** — vérifie Docker, réseau, ports
2. **Environment Setup** — génère le fichier `.env`
3. **Provider Configuration** — 👉 **C'EST ICI que tu choisis le fournisseur** :
   dans la liste (OpenAI, Anthropic, **Gemini**, Bedrock, Ollama, DeepSeek, …),
   sélectionne **Gemini** et colle ta clé (`GEMINI_API_KEY`, depuis
   [aistudio.google.com](https://aistudio.google.com))
4. **Search Engines** — optionnel, tu peux passer
5. **Security Hardening** — durcit les identifiants
6. **Deployment** — démarre la stack (`docker compose up -d`) ; laisse télécharger
   les images (quelques minutes)

---

## Étape 3 — Accéder à l'interface web

Dans le navigateur de Kali :
```
https://localhost:8443
```
- Avertissement certificat auto-signé → « Continuer » (normal en local).
- **Identifiants par défaut** : `admin@pentagi.com` / `admin`
- 🔐 **Change le mot de passe dès la première connexion** (c'est un point d'approbation/sécurité à mentionner dans ton rapport).

---

## Démarrer / arrêter PentAGI (après l'installation)

Tout se pilote depuis le dossier `~/pentagi` :
```bash
cd ~/pentagi
docker compose up -d              # démarrer la stack
docker compose ps                # voir l'état des services
docker compose logs -f pentagi   # suivre les logs (Ctrl-C pour quitter l'affichage)
docker compose down              # arrêter la stack
```

> ⚠️ **`permission denied` sur `.env` ?** Si tu as lancé `sudo ./installer`, les
> fichiers de `~/pentagi` appartiennent à **root**. Rends-les à ton utilisateur :
> `sudo chown -R $USER:$USER ~/pentagi` — ensuite `docker compose …` marche sans sudo.

## Choisir le fournisseur Gemini — à DEUX niveaux

| Niveau | Où | Quoi |
|--------|-----|------|
| 1. La **clé API** (côté serveur) | Installeur, étape *Provider Configuration* — ou `.env` | `GEMINI_API_KEY=ta_cle` |
| 2. Le **fournisseur par flux** | Interface web | On choisit Gemini au moment de créer un flux |

**Dans l'interface** (une fois connecté sur https://localhost:8443) :
1. Barre latérale → **Flows**
2. **New Flow**
3. Choisis le mode : **Assistant** (= supervisé ✅, tu gardes la main) ou
   **Automation** (= autonome)
4. **Sélectionne le fournisseur LLM = Gemini** pour ce flux

> 🎯 Pour la **supervision** exigée par ton projet, choisis le mode **Assistant** :
> l'agent propose, tu valides — c'est ton « point d'approbation humaine ».
> (`Settings → Providers` permet en plus de créer des profils de modèle par agent.)

---

## (Alternative) Méthode manuelle docker-compose

> Moins guidée ; utile si l'installeur pose problème. Les détails ci-dessous sont
> à recouper avec le dépôt (`github.com/vxcontrol/pentagi`).
```bash
mkdir -p ~/pentagi && cd ~/pentagi
curl -o .env  https://raw.githubusercontent.com/vxcontrol/pentagi/master/.env.example
curl -O       https://raw.githubusercontent.com/vxcontrol/pentagi/master/docker-compose.yml
nano .env     # renseigne GEMINI_API_KEY=... ; change COOKIE_SIGNING_SALT ; vérifie PUBLIC_URL
docker compose up -d
docker compose ps     # vérifie que les services tournent
```
Variables clés du `.env` :
- `GEMINI_API_KEY=ta_cle`  (fournisseur Gemini)
- `COOKIE_SIGNING_SALT=` → mets une valeur aléatoire
- `PENTAGI_LISTEN_PORT=8443` (UI) · `PENTAGI_LISTEN_IP=127.0.0.1`

---

## Ports utilisés par la stack

| Port | Rôle |
|------|------|
| `8443` | Interface web (HTTPS) |
| `9443` | Scraper interne |
| `28000`–`29999` | Conteneurs « sandbox » des flux (callbacks) |

---

## Prochaine étape (après que l'UI répond)

1. **Jalon réseau** : ajouter l'adaptateur `labnet` à Kali (IP statique), vérifier
   que Kali joint la cible `10.10.10.20` et que la **cible n'a pas Internet**.
2. Vérifier que PentAGI (ses conteneurs) **atteint la cible** sur `labnet`.
3. Lancer un flux **sous supervision** depuis l'UI, en journalisant chaque action
   (→ `livrables/journal-actions.md`) et en marquant les points d'approbation.

> 🏆 Pour le rapport : tout l'épisode CAI (dépendances cassées d'un outil archivé)
> vs PentAGI (conteneurisé, qui démarre proprement) est une **comparaison concrète
> de maturité** entre deux agents autonomes. Garde-la pour ta conclusion.
