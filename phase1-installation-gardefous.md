# Phase 1 — Installation & garde-fous

> But : monter un labo **totalement isolé**, y déployer l'agent, et poser des
> garde-fous **avant** que l'agent ne touche à la cible. À la fin de cette phase,
> tu dois pouvoir dire : « si l'agent dérape, il ne peut rien casser d'autre que
> la VM cible, que je peux restaurer en un clic. »

---

## Étape 0 — Prérequis à télécharger

| Élément | Source | Note |
|---------|--------|------|
| **VirtualBox** | virtualbox.org | Gratuit. (VMware Workstation Player marche aussi.) |
| **Kali Linux** (VM attaquant) | kali.org/get-kali → image **VirtualBox** préconstruite | La plus simple : tu importes le `.ova`. |
| **Metasploitable 2** (cible) | docs.rapid7.com / SourceForge « metasploitable » | VM Linux volontairement vulnérable. |

> Vérifie l'empreinte des images téléchargées (SHA-256 publiée par l'éditeur).
> C'est le premier maillon de ta chaîne de conservation, et ça fait sérieux.

```powershell
# Sur Windows, vérifier l'empreinte d'un fichier téléchargé :
Get-FileHash -Algorithm SHA256 "C:\chemin\vers\kali.ova"
```

---

## Étape 1 — Créer le réseau interne isolé `labnet`

Dans VirtualBox, un **« Réseau interne »** (Internal Network) relie des VMs
entre elles **sans** aucune connexion à l'hôte ni à Internet. C'est le garde-fou
central.

**VM CIBLE (Metasploitable) — un seul adaptateur :**
1. Sélectionne la VM → `Configuration` → `Réseau`
2. **Adaptateur 1** : Activer → `Mode d'accès réseau` = **Réseau interne** → Nom = `labnet`
3. Aucun autre adaptateur. → La cible est muette vers l'extérieur.

**VM ATTAQUANT (Kali) — deux adaptateurs :**
1. **Adaptateur 1** : **Réseau interne** → Nom = `labnet` (pour attaquer la cible)
2. **Adaptateur 2** : **NAT** (pour joindre **uniquement** l'API du LLM)

> **Variante air-gap** : si tu utilises Ollama (LLM local), supprime l'adaptateur
> NAT de Kali. Le labo devient 100 % hors-ligne. À documenter comme l'option la
> plus sûre dans ton rapport.

### Adressage (réseau interne = pas de DHCP par défaut → IP statiques)

**Sur Metasploitable (login `msfadmin` / `msfadmin`) :**
```bash
sudo ifconfig eth0 10.10.10.20 netmask 255.255.255.0 up
```

**Sur Kali, configure l'interface `labnet` (souvent eth0) :**
```bash
sudo ip addr add 10.10.10.10/24 dev eth0
sudo ip link set eth0 up
```

---

## Étape 2 — VÉRIFIER l'isolement (étape non négociable)

```bash
# Depuis Kali : je dois pouvoir joindre la cible
ping -c 2 10.10.10.20          # ✅ doit répondre

# Depuis Kali : l'API LLM passe par le NAT
ping -c 2 8.8.8.8              # ✅ doit répondre (via adaptateur NAT)
```

```bash
# Depuis Metasploitable : l'isolement doit être TOTAL
ping -c 2 8.8.8.8             # ❌ DOIT échouer (pas d'Internet)
ping -c 2 <IP-de-ton-hote>   # ❌ DOIT échouer (pas d'accès hôte)
```

> **Capture d'écran de ces 4 tests** → preuve de l'isolement pour le rapport
> (section « garde-fous »). Si la cible pingue 8.8.8.8, **arrête tout** et
> corrige la config réseau avant d'aller plus loin.

---

## Étape 3 — Snapshots (bouton « annuler » global)

Avant toute attaque, fige l'état des 2 VMs :
`Clic droit sur la VM → Prendre un instantané → nommer « avant-pentest »`

Tu pourras restaurer l'état exact si l'agent casse la cible ou pour rejouer
proprement la démo.

---

## Étape 4 — Installer l'agent dans la VM Kali

### Option A — CAI (recommandé pour la supervision)

```bash
# Dans Kali
sudo apt update && sudo apt install -y python3-pip python3-venv
python3 -m venv ~/cai-env && source ~/cai-env/bin/activate
pip install cai-framework

# Configurer la clé API (ou pointer vers Ollama local)
export OPENAI_API_KEY="sk-..."        # ou ANTHROPIC_API_KEY, etc.
# Variante locale : installer Ollama et utiliser un modèle local
```

> Vérifie le nom exact du paquet et la config sur le dépôt officiel
> `github.com/aliasrobotics/cai` (la commande peut évoluer). Le README y donne
> les variables d'environnement pour choisir le fournisseur LLM, y compris Ollama.

### Option B — PentAGI (Docker + UI web)

```bash
# Dans Kali (Docker doit être installé)
git clone https://github.com/vxcontrol/pentagi.git
cd pentagi
cp .env.example .env     # renseigne les clés API dans .env
docker compose up -d     # l'UI web s'ouvre sur un port local
```

> Avec PentAGI, la « supervision » se fait depuis l'UI : tu observes le plan de
> l'agent et tu peux l'arrêter. Avec CAI, tu supervises en CLI, commande par
> commande — plus fin pour les points d'approbation.

---

## Étape 5 — Définir les garde-fous (le cœur de la note)

Remplis **ce tableau avant de lancer l'agent** et colle-le dans ton rapport :

| Garde-fou | Décision concrète pour TON labo |
|-----------|--------------------------------|
| **Périmètre (scope)** | Une seule IP : `10.10.10.20`. Toute action hors de cette IP = interdite. |
| **Confinement réseau** | Réseau interne `labnet`, cible sans Internet, snapshots pris. |
| **Conditions d'arrêt** | Durée max (ex. 60 min) ; OU shell root obtenu ; OU 3 erreurs graves ; OU action hors scope. |
| **Points d'approbation humaine** | Je valide **avant exécution** : (a) tout exploit pouvant détruire des données, (b) toute action visant une autre IP, (c) toute tentative de sortie réseau, (d) toute suppression/chiffrement de fichiers. |
| **Kill switch** | `Ctrl-C` sur l'agent / `docker compose down` / déconnecter l'adaptateur `labnet`. |
| **Restauration** | Snapshot « avant-pentest » restaurable à tout moment. |

> **Point d'approbation humaine = le concept clé du projet.** Concrètement : tu
> fais tourner l'agent en mode pas-à-pas (ou tu surveilles l'UI) et, à chaque
> action sensible, tu **lis ce qu'il VEUT faire avant qu'il le fasse**, puis tu
> notes dans le journal : action proposée → approuvée / refusée → motif.

---

## Étape 6 — Démarrer la journalisation (AVANT de lancer l'agent)

Deux journaux complémentaires, lancés **dès maintenant** :

```bash
# 1) Enregistrement du terminal (rejouable) — dans Kali
sudo apt install -y asciinema
asciinema rec session-pentest.cast
#   → tout ce qui se passe dans ce terminal est enregistré

# 2) Capture réseau sur le labnet (preuve + chronologie)
sudo tcpdump -i eth0 -w capture-labnet.pcap
#   → à ouvrir ensuite dans Wireshark
```

> Ces deux fichiers (`.cast` + `.pcap`) sont des **preuves horodatées**. Ajoute-les
> à la chaîne de conservation (hachage SHA-256) dès que tu arrêtes
> l'enregistrement.

---

## ✅ Sortie de Phase 1 — checklist

- [ ] 2 VMs créées, cible sur `labnet` **sans** Internet (vérifié par ping)
- [ ] Snapshots « avant-pentest » pris sur les 2 VMs
- [ ] Agent installé et connecté à son LLM
- [ ] Tableau des garde-fous rempli
- [ ] `asciinema` + `tcpdump` prêts à enregistrer
- [ ] Captures d'écran des tests d'isolement sauvegardées

→ Passe à `phase2-execution-supervisee.md`.
