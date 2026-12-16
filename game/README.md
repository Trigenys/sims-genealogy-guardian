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
| `model.py` | #15, #16 | Capture brute (anomalies et provenance native, empreinte SHA-256 propre) et instantané partagé v2 validé par `contracts.snapshot.normalize_snapshot` (#12). Lignée, branche et slot restent des champs séparés. |
| `events.py` | #18 | Événements de cycle de vie : entrée explicite (aucun hook installé) avec identifiant d'occurrence durable, dérivation par différence liée aux deux empreintes de capture, isolation par slot, fenêtre de déduplication bornée, remise au coffre sans perte. |
| `save_import.py` | #19 | Inspection non destructive d'une copie `.save` (conteneur DBPF), import d'une extraction externe liée par SHA-256, archive seule si la date de capture d'origine est inconnue. |

## Règles appliquées
- Un ancêtre purgé reste une preuve (`parent_not_loaded`), jamais un Sim recréé.
- Aucun mariage déduit de la parenté. Les bits de relation sont des jetons opaques : la table jeton → union est vide par défaut, les jetons non reconnus sont listés (`unmapped_relationship_bits`) pour aider à trouver les vrais noms en jeu.
- Union contradictoire (`union_conflict`) : aucun état choisi; les états en désaccord restent comme preuves dans l'instantané v2, où le core les signale. Union vue d'un seul côté : enregistrée et signalée. Extrémité d'union ou enfant absent : signalé, jamais synthétisé.
- Plus de deux parents, auto-parenté, ID invalide, erreur de lecture : signalés.
- Couverture de l'instantané v2 : `partial` dès qu'une lecture a échoué, `unknown` pour toute source non qualifiée (dont l'extraction externe), `complete` seulement pour un build qualifié sans trou de lecture. `parent_type` vaut `unknown` faute de preuve.
- Différences : même slot, même build, même adaptateur, ordre UTC strict, aucune capture partielle ni archive seule. Sans capture complète, un élément manquant est « non observé », jamais « retiré ».
- Remise au coffre (#20) : les événements restent en attente tant que le puits n'a pas rendu la main; le puits doit stocker un lot de façon atomique et idempotente par clé. Le contrat des événements de hook est à coordonner avec le core avant tout branchement.

## État par issue (maturité : conçu / implémenté / testé sur synthétique / qualifié)
- #15 Legacy : implémenté et testé sur synthétique. **Reste** : liaison `ReadSource` vers les modules EA d'un build fin 2025, jetons d'union réels, comparaison aux familles témoins sur copie. Non qualifié.
- #16 Modern : implémenté et testé sur synthétique. **Reste** : identifier la source autoritative et la synchronisation au rechargement sur 1.121.342+, liaison réelle. Non qualifié.
- #17 Compatibilité : implémenté et testé. **Reste** : remplir la matrice avec des builds exacts et leurs preuves après #15/#16.
- #18 Événements : implémenté et testé. **Reste** : points d'écoute réels (chargement, sauvegarde, naissance, adoption, union, décès, purge) après qualification; le stockage durable relève du coffre (#20).
- #19 Import : inspection et import d'extraction implémentés et testés. L'inspection exige les dossiers protégés, refuse liens symboliques dans le chemin et liens physiques, vérifie l'identité du fichier à l'ouverture et à la fin, et borne l'index indépendamment de la taille. **Reste** : TS4 Save Data Reader est sous GPL-3.0 (licence vérifiée lors de la revue croisée de la PR #44); seulement envisagé comme outil externe séparé, sans incorporation ni distribution couplée tant que la décision #13 n'est pas prise. Le contenu de la sauvegarde n'est pas décodé; le build est déclaré.

## Dépendances ouvertes
- #12 : l'instantané v2 est un candidat du core; la projection canonique pour une réparation et la chronologie des événements restent à qualifier. Aucun adaptateur ne déclare de capacité d'écriture.
- #13 : décision licences / réutilisation (S4CL, TS4 Save Data Reader). Aucun code tiers incorporé.

## Recette in-game suggérée (sur copie, sans écriture)
1. Copier la partie, noter le build exact du jeu.
2. Écrire la liaison `ReadSource` du build (lecture seule), lancer `capture()` sur des familles témoins connues.
3. Comparer la capture aux liens visibles dans le jeu; relever les jetons de `unmapped_relationship_bits` qui correspondent au mariage, divorce, veuvage.
4. Sauvegarder, recharger, recapturer : la capture doit être identique (même SHA-256).
5. Consigner PASS / FAIL / INCONCLUSIVE et seulement alors ajouter une entrée `qualified` à la matrice, avec ses preuves.
