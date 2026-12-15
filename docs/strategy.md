# Stratégie produit — Genealogy Guardian v0.1 (proposition de baseline)

Refs #1, PR #2. Date 2026-12-15. TEOS APL profil M, risque élevé sur l'intégrité des sauvegardes. RAIDER reuse-first. Autorisation de développement acquise; périmètre et recette de release à valider. Budget infrastructure: aucun achat autorisé, dépôt public demandé, runners GitHub standards seulement; ne pas relancer les workflows tant que le dépôt est privé. Pas de modification de Sims Mod Health, propriété de Gemini.

## Mission
Préserver et réparer, dans le jeu, les filiations et états conjugaux perdus/incohérents, notamment sur les parties anciennes à nombreuses générations. La source de vérité est une preuve datée issue du même historique de sauvegarde ou une déclaration explicite du joueur, jamais une supposition. Pas de promesse de ressusciter des Sims dont toute donnée a disparu.

## Cas de panne à distinguer
- A: données présentes, arbre UI incorrect: diagnostic de projection, ne pas réécrire la famille.
- B: données discordantes entre SimInfo, graphe et relations: vérifier l'autorité de la version et les invariants avant intervention.
- C: filiation absente, deux Sims existants, preuve historique: proposer restauration explicite.
- D: ancêtre purgé, preuve historique disponible: conserver dans l'archive externe; restauration native seulement si identité et capacités réelles le permettent.
- E: aucun historique: édition manuelle confirmée, distincte d'une récupération; aucun parent/conjoint inventé.
- F: mariage, divorce, veuvage, remariage, adoption, familles recomposées et demi-fratries: conserver événements et temporalité; ne jamais rétablir automatiquement une union terminée.
- G: anciennes sauvegardes migrées, mods concurrents (MCCC et autres): repérer collisions, ne pas patcher globalement sans nécessité.

## Architecture et frontières
1. Capture Engine: adaptateurs natifs Legacy (objectif fin 2025) et Modern (patch 1.121.342+); feature detection + build exact, capacités versionnées; lecture seulement au début. EA annonce une refonte le 3 février 2026, puis correctifs le 19 février. Le graphe moderne peut synchroniser SimInfo et relbits au chargement: vérifier une réparation après rechargement, pas seulement après écriture.
2. Evidence Vault: stockage local séparé par lignée, export JSON versionné, empreintes SHA-256, snapshots atomiques et journal append-only; distinguer branche de sauvegarde, slot, identité du Sim, date de jeu et date de capture; jamais de données de partie sur GitHub; budget disque et politique de conservation configurables, pas de limite arbitraire de générations.
3. Diagnostic Engine: graphe orienté de filiation, cycles, incohérences, liens pendants, perte historique, calcul de parenté dérivée; état actuel vs preuves historiques; aucune inférence de mariage.
4. Recovery Planner: plan déterministe et lisible, préconditions, preuve, impact, conflits, digest et approbation par le joueur; distinguer réparation et édition. Si ambigu, bloquer.
5. Repair Engine: seules API natives qualifiées par version, sauvegarde préalable, relecture immédiate et après rechargement; si échec, bloquer et proposer retour à sauvegarde copiée. Une transaction multi-écriture ne sera pas déclarée atomique sans preuve.
6. UX: commandes console pour le premier alpha, puis interactions/menu dans le jeu, FR/EN, aperçu et rapport. Le joueur choisit scanner, prévisualiser, confirmer, sauvegarder, annuler. Ne pas modifier le jeu de base, ne pas exiger d'abonnement ou de serveur.
7. Distribution: .ts4script (et .package seulement si nécessaire pour UI/tuning), ZIP d'installation GitHub Release, manifeste des builds réellement testés et SHA-256; aucune distribution de fichiers EA décompilés. Sims Mod Health peut détecter notre release publique plus tard par contrat documenté, sans dépendance d'exécution.

## Reuse-first
- Sims4CommunityLibrary: https://github.com/DeviantGameMods/Sims4CommunityLibrary — ADAPT sous réserve d'API, licence et compatibilité réelles; option facultative, pas de dépendance forcée avant POC.
- ts4-save-data-reader: https://github.com/gametimedev/ts4-save-data-reader — EVALUATE en outil séparé GPL-3.0; confirmer schémas et extraction des relations, ne pas copier sans décision de licence.
- PruneTree: https://github.com/TrueKuehli/PruneTree — LEARN pour export/visualisation externe éventuelle, hors MVP in-game.
- riv_rel: https://rivforthesesh.itch.io/riv-rel — LEARN: sauvegarde historique JSON et généalogie étendue, non maintenu; ne pas le présenter comme dépendance actuelle.
- Documentation EA: https://www.ea.com/games/the-sims/the-sims-4/news/update-2-3-2026 ; https://www.ea.com/games/the-sims/the-sims-4/news/update-2-19-2026 ; https://thesims4moddersreference.org/reference/patches/1121342/ .
- AppFactory/Project Automation: ADOPT gouvernance existante; visibilité bootstrap privée imposée par preset repository v1, conversion publique demandée distinctement; aucun secret ni ressource payante.

## Roadmap / DAG
M0: dépôt public, qualification du core existant, contrat des snapshots. M1: POC capture réelle Legacy et Modern en parallèle; export de snapshots contrôlés sur copie, comparer aux relations visibles, aucune écriture. M2: coffre local et import anciennes sauvegardes (peut avancer pendant M1 sur fixtures), migration de schéma, intégrité, interruption/reprise. M3: diagnostic différentiel et plan réversible (dépend M1+M2); édition explicite d'une relation non prouvée séparée de la restauration. M4: adaptateurs de réparation limités aux capacités qualifiées; tests d'échec, rechargement, sauvegarde et rollback. M5: packaging, recette joueur Windows fin 2025 puis moderne, release publique. Après MVP: extension de l'UX et export GEDCOM, compatibilité Mac sur preuves, intégration facultative au gestionnaire de mods.

## Critères d'acceptation
R1 capture lecture seule sur builds exacts, preuve de cohérence avec données de jeu; R2 aucune modification de l'original lors du diagnostic; R3 séparation des lignées et des branches; R4 père/mère/parent adoptif selon preuve, frères/sœurs/demi-frères calculés sans inventer des liens, aucune filiation cyclique; R5 mariage/divorce/veuvage/remariage vérifiés à travers reload; R6 prévisualisation, refus sans preuve, sauvegarde et restauration après interruption; R7 persistance sur partie de plusieurs générations, test de charge 10k liens synthétiques distinct du réel; R8 conflits mods et version inconnue: lecture seule ou refus sûr; R9 paquet installable sur copie de partie, recette humaine et journal local; R10 aucun serveur obligatoire et aucune dépense d'infrastructure autorisée. Couverture par tests et builds exacts, pas de pourcentage d'avancement inventé.

## Risques et décisions ouvertes
API/ABI legacy et modern réelles à qualifier avant écriture; disponibilité des sauvegardes historiques; ancêtres purgés irrécupérables sans preuve; coexistence des mods; licences et droits de distribution; changement public non vérifié (connecteur GitHub sans action de visibilité); CI privée initiale échouée sans logs, cause non établie; ne pas contourner ni relancer sur privé. Aucune échéance ni licence du projet imposée sans validation. 
