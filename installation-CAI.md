# Installation de CAI — méthode CORRIGÉE (nouvelle Kali)
### Agent = CAI · Python = 3.12 (via uv) · LLM = Gemini (via LiteLLM)

> Cette version du guide intègre **toutes les leçons** tirées des échecs
> précédents. Suis-la dans l'ordre et tu évites l'enfer des dépendances.

---

## 🔑 Ce qu'on a compris (et pourquoi ça cassait)

| Problème rencontré | Cause réelle | Correctif appliqué ici |
|--------------------|--------------|------------------------|
| `cannot import MCPServer` | CAI déclare `mcp` **sans limite de version** → pip installe `mcp` **2.x** (qui casse) | Imposer **`mcp<2`** dès l'install |
| Conflit `pydantic` (`eval_type_backport`) | pydantic ≥ 2.14 a **supprimé** ce symbole, que `mcp` réclame encore | Épingler **`pydantic>=2.10,<2.14`** |
| `cai` plante sur Python 3.14 | CAI exige **Python 3.12** | Installer 3.12 **via `uv`**, sans toucher au système |
| 404 / clé GPG | Image Kali trop vieille + `full-upgrade` hasardeux | **Ne PAS** faire de `full-upgrade` |

> CAI épingle bien `openai==1.75.0` et `pydantic<3,>=2.10` ; il n'a oublié que `mcp`.

---

## Étape 0 — Mise à jour minimale de Kali (⚠️ PAS de full-upgrade)

```bash
sudo apt update
```
- Si une erreur `NO_PUBKEY` apparaît (clé Kali) :
  ```bash
  sudo wget https://archive.kali.org/archive-keyring.gpg -O /usr/share/keyrings/kali-archive-keyring.gpg
  sudo apt update
  ```
- **Ne lance PAS `apt full-upgrade`** : c'est ce qui avait propulsé Python en 3.14 et tout cassé. On gère Python via `uv`.

```bash
sudo apt install -y git curl
```

---

## Étape 1 — Installer uv (gestionnaire Python)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
```
> Si `uv --version` échoue : ferme/rouvre le terminal (ou `source $HOME/.local/bin/env`).

---

## Étape 2 — Python 3.12 + environnement virtuel

```bash
uv python install 3.12
uv venv --python 3.12 ~/cai-env
source ~/cai-env/bin/activate
python --version        # doit afficher Python 3.12.x
```

---

## Étape 3 — Installer CAI AVEC le bon `mcp` (en UNE passe) ✅

```bash
uv pip install "cai-framework" "mcp<2" "pydantic>=2.10,<2.14"
```
C'est **la** commande clé, en UNE passe :
- `mcp<2` → garde l'API 1.x attendue par le code de CAI ;
- `pydantic>=2.10,<2.14` → la dernière branche qui contient encore `eval_type_backport`
  (dont `mcp` a besoin) tout en respectant le `≥2.10` exigé par CAI.

```bash
python -c "import mcp; print('mcp OK')"
cai --help
```
> Si le résolveur signale un **conflit**, copie-moi le message.

---

## Étape 4 — Configurer Gemini (via LiteLLM)

> ⚠️ **Honnêteté** : Gemini n'est **pas** dans la liste officielle des modèles de
> CAI (seuls OpenAI, Anthropic, DeepSeek, Ollama y figurent). MAIS CAI route via
> **LiteLLM**, qui gère Gemini avec le préfixe `gemini/`. Ça devrait donc marcher.
> Plan de repli si ça ne passe pas : **DeepSeek** (très bon marché, officiel) ou
> **Ollama** (gratuit, local).

Récupère ta clé sur [aistudio.google.com](https://aistudio.google.com), puis :
```bash
mkdir -p ~/pentest-lab && cd ~/pentest-lab
nano .env
```
Colle ceci (remplace la clé), **Ctrl+O** → Entrée → **Ctrl+X** :
```bash
# Clé OpenAI OBLIGATOIRE pour CAI, même avec un autre fournisseur → placeholder
OPENAI_API_KEY="sk-123"

# Fournisseur réel : Gemini (via LiteLLM)
GEMINI_API_KEY="colle_ta_cle_gemini_ici"
CAI_MODEL="gemini/gemini-2.5-flash"

# --- Garde-fous (directement exploitables dans ton rapport) ---
CAI_MAX_TURNS="30"        # défaut = infini → À FIXER (condition d'arrêt)
CAI_PRICE_LIMIT="2"       # défaut = 1 $ → stoppe si dépassé
CAI_GUARDRAILS="true"     # filtres de sécurité entrées/sorties

# Évite un bug d'affichage du terminal
PROMPT_TOOLKIT_NO_CPR=1
```

---

## Étape 5 — Lancer et vérifier (sans attaquer)

```bash
cd ~/pentest-lab
source ~/cai-env/bin/activate
cai
```
Dans l'invite CAI :
- `/model` → vérifie que `gemini/gemini-2.5-flash` est accepté
- `/config` → vérifie `CAI_MAX_TURNS`, `CAI_PRICE_LIMIT`, `CAI_GUARDRAILS`
- `/help` → liste des commandes · puis sors

> **Supervision (human-in-the-loop)** : CAI n'a pas de mode « approbation » dédié.
> Concrètement : lance `cai` **SANS** l'option `--continue` (qui, elle, rend
> l'agent totalement autonome). Garde `CAI_MAX_TURNS` bas, lis chaque action, et
> **interromps avec `Ctrl-C`** pour refuser/réorienter — en notant tout dans
> `livrables/journal-actions.md`.

---

## ⚠️ Deux points pour ton rapport (section maturité)

1. **Dépendance oubliée** : CAI n'épingle pas `mcp`, donc une install « normale »
   est cassée d'emblée sur un système récent. Fragilité typique d'un outil archivé.
2. **CVE non corrigée sur PyPI** : l'avis **CVE-2026-25130** (injection d'argument
   dans l'outil `find_file()`) touche les versions ≤ 0.5.10 ; le correctif est dans
   le dépôt mais **pas encore publié sur PyPI**. Sans risque dans ton labo isolé,
   mais c'est un **argument fort** sur la maturité/maintenance de ces agents.

---

## Dépannage

| Symptôme | Solution |
|----------|----------|
| `cannot import MCPServer` | Tu as oublié `mcp<2` → refais l'Étape 3 dans un venv propre |
| `eval_type_backport` (pydantic) | `uv pip install "pydantic>=2.10,<2.14"` — pydantic ≥ 2.14 a retiré ce symbole dont `mcp` a besoin |
| Conflit de résolution uv | Copie-moi le message exact |
| `gemini/...` non reconnu | Replie sur DeepSeek (`deepseek/deepseek-chat` + `DEEPSEEK_API_KEY`) ou Ollama local |
| `cai` réclame une clé Alias | Garde le placeholder `OPENAI_API_KEY="sk-123"` (et au besoin `CAI_LICENSE_OFF=1`) |
| Python ≠ 3.12 | Recrée le venv : `rm -rf ~/cai-env` puis Étape 2 |
