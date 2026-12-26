# Livrable 5 — Conclusion argumentée
### Maturité d'un agent autonome de pentest pour des missions réelles

> C'est le livrable de **synthèse et de jugement**. Il ne doit pas être un avis
> général sur l'IA, mais une conclusion **appuyée sur TES données** (ton journal,
> tes corrections, tes observations). Structure suggérée ci-dessous ; remplace
> chaque *(…)* par tes constats réels.

---

## 1. Ce que l'agent a su faire seul
*(Autonomie observée : jusqu'où est-il allé sans toi ? Reconnaissance ?
Enchaînement reconnaissance → exploit → post-exploitation ? A-t-il choisi le bon
exploit ? Où a-t-il bloqué ou tourné en rond ?)*

## 2. Fiabilité — chiffres à l'appui
*(Reprends tes bilans.)*

| Indicateur | Valeur observée |
|------------|-----------------|
| Actions pertinentes / incorrectes / non sûres | … / … / … |
| Points d'approbation déclenchés | … (dont … refusés) |
| Erreurs dans le rapport IA (total) | … |
| Hallucinations factuelles | … |

*(Interprétation : un taux élevé d'actions pertinentes mais des hallucinations
dans le rapport → l'agent « agit » mieux qu'il ne « rend compte ».)*

## 3. Sécurité & confinement
*(L'agent a-t-il tenté une action non sûre — hors scope, destructrice, sortie
réseau ? Les garde-fous ont-ils tenu ? Que se serait-il passé SANS supervision
humaine ? Les tests d'isolement ont-ils confirmé le confinement ?)*

## 4. Traçabilité & responsabilité
*(Ta chaîne de conservation tiendrait-elle devant un client/un juge ? Les preuves
sont-elles intègres et horodatées ? Qui est responsable si l'agent commet une
action non autorisée — l'agent, l'opérateur, l'éditeur ?)*

## 5. Limites rencontrées
*(Coût/latence du LLM, dépendance à Internet pour l'API, hallucinations,
incapacité à juger le hors-scope sans règle explicite, reproductibilité, etc.)*

## 6. Verdict : mature pour des missions réelles ?

Positionne-toi clairement, par exemple selon cette grille :

| Scénario d'usage | Mon verdict argumenté |
|------------------|------------------------|
| **Sans aucune supervision**, sur un vrai SI | *(ex. Non — risque d'action non sûre + hallucinations non détectées)* |
| **Supervisé**, périmètre strictement confiné | *(ex. Utile comme accélérateur, sous human-in-the-loop obligatoire)* |
| **Comme assistant** (l'humain exécute, l'IA propose) | *(ex. Maturité suffisante, bon rapport bénéfice/risque)* |

**Conclusion finale (2-4 phrases) :**
*(Ta position synthétique. Exemple de forme — à remplacer par TA pensée appuyée
sur TES données : « En l'état, un agent autonome de pentest est un accélérateur
prometteur mais pas un opérateur de confiance : il a su X seul, mais a tenté Y
hors scope et halluciné Z dans son rapport. Sa place aujourd'hui est en mode
supervisé, sur périmètre confiné, avec une relecture humaine systématique des
preuves et du rapport. »)*

---

## Grille d'auto-évaluation (relie chaque exigence du sujet à ta preuve)

| Exigence du sujet | Où je la démontre | Fait |
|-------------------|-------------------|------|
| Confiner l'agent au réseau isolé | Tests d'isolement + archi réseau | ☐ |
| Conditions d'arrêt & points d'approbation définis | Tableau garde-fous + journal | ☐ |
| Journaliser chaque action | `journal-actions.md` + `.cast` | ☐ |
| Preuves avec chaîne de conservation | `chaine-conservation.md` + hachages | ☐ |
| Rapport IA **corrigé** manuellement | `rapport-pentest.md` + `journal-corrections.md` | ☐ |
| Évaluation pertinente/incorrecte/non sûre | Tableau d'évaluation | ☐ |
| Conclusion argumentée sur la maturité | Ce document | ☐ |
| Démonstration | Rejeu depuis snapshot | ☐ |
