# Game Integration — lot P02 (#15 à #19)

Refs #4, #15, #16, #17, #18, #19. Propriété : Claude (dossier `game/`, voir [contrat commun](../docs/repair-contract.md)). Python 3.7 stdlib, aucun module EA importé, **lecture seule par construction** : aucune capacité d'écriture, aucun repli d'écriture, aucun chemin de mutation.

**Rien n'est qualifié en jeu.** Les tests tournent sur un simulateur synthétique (`tests/game_sim.py`) et des fichiers DBPF synthétiques. Un test vert ne vaut pas recette : la qualification par build exact se fait sur une copie de sauvegarde, sur la machine de la propriétaire du projet.

## Modules

| Module | Issue | Rôle |
| --- | --- | --- |
| `build.py` | #17 | Build exact, famille Legacy (< 1.121.342) ou Modern (≥ 1.121.342), sinon `unknown`. La famille n'est qu'un indice. |
| `capabilities.py`, `capability-matrix.json` | #17 | Matrice par build exact (vide : aucun build qualifié), sonde, ABI CPython 3.7, décision `read_qualified` / `read_experimental` / `refuse`. Toute capacité inconnue, dont `write.*`, est refusée dans la matrice et ignorée à la sonde. |
| `source.py` | #15, #16 | Interface `ReadSource` : seule jonction avec le jeu. `ReadOnlyView` n'expose que les méthodes de lecture. |
| `adapters/legacy.py` | #15 | Parents depuis la généalogie par Sim. |
| `adapters/modern.py` | #16 | Parents depuis le graphe 2026 (hypothèse d'autorité à qualifier), écarts graphe/généalogie signalés sans arbitrage (cas B). |
| `probe.py`, `capture.py` | #17 | Détection de capacités par appels de lecture réels, puis capture avec provenance (lignée, branche, slot, build, adaptateur, mode). |
| `model.py` | #15, #16 | Document de capture canonique (canonicalisation v1 du contrat), empreinte SHA-256, projection provisoire vers le schéma 1 du core. |
| `events.py` | #18 | Événements de cycle de vie : entrée explicite (aucun hook installé), dérivation par différence, isolation par slot, déduplication, limite sans perte silencieuse. |
| `save_import.py` | #19 | Inspection non destructive d'une copie `.save` (conteneur DBPF), import d'une extraction externe liée par SHA-256. |

## Règles appliquées
- Un ancêtre purgé reste une preuve (`parent_not_loaded`), jamais un Sim recréé.
- Aucun mariage déduit de la parenté. Les bits de relation sont des jetons opaques : la table jeton → union est vide par défaut, les jetons non reconnus sont listés (`unmapped_relationship_bits`) pour aider à trouver les vrais noms en jeu.
- Union contradictoire (`union_conflict`) : non enregistrée. Union vue d'un seul côté : enregistrée et signalée.
- Plus de deux parents, auto-parenté, ID invalide, erreur de lecture : signalés; une capture partielle porte `complete: false` et ne peut pas servir de base à une différence.
- La projection vers le core utilise `lignée/branche/slot` comme lignée, pour que deux branches ou slots ne soient jamais comparés comme une seule lignée (R3).

## État par issue (maturité : conçu / implémenté / testé sur synthétique / qualifié)
- #15 Legacy : implémenté et testé sur synthétique. **Reste** : liaison `ReadSource` vers les modules EA d'un build fin 2025, jetons d'union réels, comparaison aux familles témoins sur copie. Non qualifié.
- #16 Modern : implémenté et testé sur synthétique. **Reste** : identifier la source autoritative et la synchronisation au rechargement sur 1.121.342+, liaison réelle. Non qualifié.
- #17 Compatibilité : implémenté et testé. **Reste** : remplir la matrice avec des builds exacts et leurs preuves après #15/#16.
- #18 Événements : implémenté et testé. **Reste** : points d'écoute réels (chargement, sauvegarde, naissance, adoption, union, décès, purge) après qualification; le stockage durable relève du coffre (#20).
- #19 Import : inspection et import d'extraction implémentés et testés. **Reste** : évaluer TS4 Save Data Reader (licence GPL-3.0 selon `docs/strategy.md`, non revérifiée ici) comme outil séparé produisant le JSON d'extraction; décoder le contenu de la sauvegarde n'est pas fait; le build est déclaré, pas lu dans le fichier.

## Dépendances ouvertes
- #12 : format de preuve et projection canonique du jeu. La projection vers le schéma 1 du core est provisoire; aucun adaptateur ne déclare de capacité d'écriture.
- #13 : décision licences / réutilisation (S4CL, TS4 Save Data Reader). Aucun code tiers incorporé.

## Recette in-game suggérée (sur copie, sans écriture)
1. Copier la partie, noter le build exact du jeu.
2. Écrire la liaison `ReadSource` du build (lecture seule), lancer `capture()` sur des familles témoins connues.
3. Comparer la capture aux liens visibles dans le jeu; relever les jetons de `unmapped_relationship_bits` qui correspondent au mariage, divorce, veuvage.
4. Sauvegarder, recharger, recapturer : la capture doit être identique (même SHA-256).
5. Consigner PASS / FAIL / INCONCLUSIVE et seulement alors ajouter une entrée `qualified` à la matrice, avec ses preuves.
