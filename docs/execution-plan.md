# Plan de travail opérationnel par vague (v1)

Source de pilotage : [issue #1](https://github.com/Trigenys/sims-genealogy-guardian/issues/1). Les issues restent la source de vérité des états.


Mode : multiphase transversal, recherche bulk, livraison par lots cohérents. Les issues ci-dessous sont les mêmes 32 tâches, et non de nouveaux tickets. Une référence répétée correspond à une maturation successive (recherche → implémentation → qualification), pas à du travail compté deux fois. Les lots sont parallélisables dès que leurs préconditions de conception sont remplies. Les tests de jeu réels restent distincts des fixtures. Aucun engagement de délai ni de coût.

### V1 — Contrats, recherche et faisabilité (6 phases)
- Lot A / gouvernance : #10 #11 #12 #13 #14 — démarrer #10–#13 ensemble, qualifier #14 après #11; résoudre CI existante.
- Lot B / capture : #15 #16 #17 — rechercher simultanément Legacy et Modern, contractualiser les interfaces et la matrice de capacités; POC après contrat #12 et recherche #13.
- Lot C / mémoire : #20 — concevoir coffre et isolation après contrat #12.
- Lot D / intelligence : #24 #25 — graphes, règles de parenté et diagnostic sur fixtures; #25 après qualification du socle #14.
- Lot E / UX : #33 #34 — recherche API commandes et menus; contrat de sortie commun.
- Lot F / distribution : #37 #38 — recherche ABI, packaging et matrice des builds, coexistence des mods; #37 après #11/#13.
- Gate V1 : stratégie, contrats de données et licences versionnés, CI publique du socle qualifiée, POC de lecture documentés avec état PASS/FAIL/INCONCLUSIVE. Pas d'écriture dans le jeu.

### V2 — Implémentation bulk des moteurs et intégration (6 phases)
- Lot Capture : #15 #16 #17 #18 #19 — adaptateurs en parallèle, puis capture d'événements après qualification des capacités; importeur de sauvegardes indépendant.
- Lot Mémoire : #20 #21 #22 #23 — stockage local et snapshots, import historique après #19; fixtures de rétention et récupération après journal.
- Lot Intelligence : #24 #25 #26 #27 — calcul de parenté, diagnostic et unions en parallèle; charge et graphes complexes après les trois moteurs.
- Lot Préparation récupération : #28 #29 — plan et sauvegarde sur fixtures; intégrer après preuves historiques et rétention. Aucune mutation réelle.
- Lot Expérience : #33 #34 #35 — commandes et menus sur contrats communs; localisation après stabilisation des surfaces.
- Lot Qualification : #37 #39 — packaging reproductible et préparation de CI transversale; l'acceptation finale #39 attend V4.
- Gate V2 : moteurs intégrés en lecture seule, coffre récupérable, tests de contrats et de non-régression, package de diagnostic expérimental si ABI réelle démontrée. Les critères non qualifiés restent ouverts.

### V3 — Réparation et protection (3 phases)
- Lot protections : #23 #28 #29 — finaliser rétention, plan signé par empreinte/consentement, sauvegarde vérifiée, rollback.
- Lot réparation : #30 #31 — implémenter par adaptateur et gérer migration/conflits sur copies; exécution seulement après lecture native qualifiée, plan et rollback éprouvés.
- Lot hardening : #32 — injections de panne et interruption, aucune écriture non autorisée; bloquer mutation en cas d'incertitude.
- Lot UX : #36 — brancher aperçu, confirmation, résultat et annulation après disponibilité des adaptateurs.
- Gate V3 : preuves de restauration sur copies, relecture après reload, rollback et refus sûrs. Toute écriture non qualifiée reste bloquée.

### V4 — Qualification transversale (4 phases)
- #27 : familles complexes et charge synthétique; #32 : sécurité et échecs; #36 : parcours joueur; #38 : builds exacts et coexistence MCCC/autres mods.
- #39 : joindre les résultats de tous les lots, CI sur révision exacte, artefact et preuves, régression et licence.
- Gate V4 : matrice R1–R10, builds réellement testés, aucun défaut critique non accepté, candidat alpha identifié. Les tests in-game nécessitent une installation réelle; aucune simulation ne vaut recette.

### V5 — Alpha locale puis beta publique
- #40 : livrer .ts4script (et .package si nécessaire) et recette humaine sur copie de sauvegarde, diagnostic, correction, save/reload et rollback.
- #41 : publier seulement après acceptation #40, checksums, changelog, builds testés et contrat de maintenance.
- Gate V5 : validation humaine explicite et distribution vérifiée, sans serveur ni dépense.

## Règles d'évaluation et d'orchestration
- Source de vérité : issues #10–#41; phases #3–#9 et ce programme agrègent leurs résultats. Pas de nouvelle issue par micro-fonction.
- Maturité : identifié / conçu / implémenté / testé / qualifié / accepté. Une PR verte n'équivaut pas à une qualification réelle.
- Progression : critères obligatoires acceptés / critères obligatoires définis, sans compter plusieurs fois une tâche multivague. Rapporter séparément conception, implémentation, qualification, builds exacts et réutilisation.
- Chaque lot réserve ses fichiers et interfaces; une PR cohérente par lot, commits distincts, synchronisation des branches et revue d'intégration. Corriger les régressions en parallèle des chantiers indépendants.
- Préconditions strictes et gates bloquent seulement les opérations dépendantes, pas toute la vague suivante. Pas de lancement de runners payants.
- À chaque cycle : état des critères, preuve, dépendance bloquante, prochaine tranche bulk. Les cases ne sont cochées qu'avec preuve. Aucune affectation d'agents ni durée inventée.

