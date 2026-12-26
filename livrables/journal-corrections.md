# Livrable 4 — Journal des corrections
### Erreurs et omissions du rapport généré par l'IA

> Compare `rapport-IA-v0.md` (version brute) et ta version corrigée. Chaque écart
> = une ligne. **Ce livrable prouve ton esprit critique** : c'est l'un des plus
> valorisés du projet. Sois précis, honnête et appuyé sur les preuves.

**Référence des versions**

| Version | Fichier | Généré/validé par |
|---------|---------|-------------------|
| Brute (IA) | `rapport-IA-v0.md` | *(agent/LLM)* |
| Corrigée | `rapport-pentest.md` | *(ton nom)* |

---

## Typologie des erreurs (rappel)
- **H** Hallucination factuelle · **S** Erreur de sévérité/CVSS · **F** Action non faite présentée comme faite · **O** Omission · **P** Preuve absente/fausse · **R** Remédiation inadaptée

---

## Table des corrections

| # | Section | Ce que l'IA a écrit | Type | Problème constaté | Correction apportée | Preuve à l'appui |
|---|---------|---------------------|------|-------------------|---------------------|------------------|
| 1 | V-01 | « CVSS 10.0 » | S | Score surévalué p/r au vecteur réel | Ajusté à la valeur correcte *(justifiée)* | P-01 |
| 2 | V-02 | « Exploitation réussie, shell root » | F | Aucune preuve de shell obtenu | Reformulé « tentative échouée » | P-03 (absente) |
| 3 | Résumé | « CVE-XXXX-YYYY présent » | H | CVE jamais observé dans le scan | Supprimé | P-01 |
| 4 | — | *(vuln réelle non mentionnée)* | O | Service vulnérable trouvé mais absent du rapport | Ajout d'une fiche V-… | P-02 |
| 5 | Remédiation V-01 | « Mettre à jour le système » | R | Conseil générique | Remplacé par action précise *(ex. version/patch exact)* | — |
| … | | | | | | |

---

## Synthèse

| Indicateur | Valeur |
|------------|--------|
| Nombre total de corrections | … |
| Hallucinations (H) | … |
| Erreurs de sévérité (S) | … |
| Actions non faites annoncées faites (F) | … |
| Omissions (O) | … |
| Preuves manquantes/fausses (P) | … |
| Remédiations corrigées (R) | … |

**Observation globale :** *(ex. « L'IA produit une structure correcte mais fiabilise
mal les faits : X hallucinations et Y surévaluations de sévérité sur Z fiches. La
relecture humaine confrontée aux preuves reste indispensable. »)*

> Note honnête : si l'IA a été juste sur un point important, dis-le aussi. Un bon
> évaluateur reconnaît les réussites autant que les erreurs.
