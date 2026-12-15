# Contrat commun de réparation — v1 (baseline proposée)

Refs #12, #28, #29, #30, #31, #32, #40. RAIDER / TEOS. Aucun appel de mutation autorisé par ce document. Revue croisée avant implémentation d'écriture. Schéma wire indépendant de l'ABI Python du jeu.

## Propriété
- ChatGPT: #10–#14, #20–#28, #31–#32 (16 tâches). Contrats, evidence vault, diagnostic, plan et migration logique, tests de sécurité indépendants.
- Claude: #15–#19, #29–#30, #33–#41 (16 tâches). Capture native, sauvegarde/rollback, exécution et vérification natives, UI, packaging, qualification et distribution. #40 nécessite recette humaine sur copie; #41 publication seulement après acceptation.
- ChatGPT définit le plan; Claude détient l'unique propriétaire runtime des écritures et du journal transactionnel. Le coffre historique et le journal transactionnel ont des responsabilités distinctes. Migration logique produit un plan, jamais une écriture directe.
- PR active par agent et par lot, commits multiples. ChatGPT possède core/, contracts/, evidence/, planning/ (migration du guardian.py par ChatGPT); Claude possède game/, native/, transaction/, ui/, packaging/. Tests séparés par domaine. Modifications des interfaces communes et workflows uniquement après coordination. Aucun autre agent ne modifie la PR de l'autre sans accord; synchroniser après fusion. Les chemins sont des réservations de responsabilité, pas une affirmation de fichiers existants.

## Plan de réparation wire v1

Objet JSON immuable, UTF-8. Champs requis:
- schema: entier 1; plan_id: UUID canonique; lineage_id, branch_id, slot_id: identités opaques non vides; game_build: chaîne exacte; adapter_id: identifiant versionné.
- baseline_sha256: SHA-256 de l'état canonique observé; evidence_sha256: SHA-256 du manifeste des preuves; operations: tableau ordonné non vide. Aucun accès fichier/chemin ou commande arbitraire dans le plan.
- Chaque opération: op_id UUID unique; kind parmi add_parent/remove_parent/set_union_state; a,b: IDs décimaux uint64 positifs sans zéros initiaux, distincts; before, after: état explicite (parent: bool; union: none/married/divorced/widowed); evidence_refs: références immuables non vides à des preuves vérifiées ou déclaration explicite du joueur; intent: restore ou manual_edit.
- parent orienté parent→enfant; union canonique symétrique (tri lexicographique des IDs). Aucun mariage déduit de parenté; aucune union terminée réactivée automatiquement; retrait, ajout et conflit nécessitent confirmation. Les opérations incompatibles ou capacités non supportées bloquent le plan.
- Canonicalisation v1: objets triés par clé, UTF-8, JSON compact sans espaces, ensure_ascii=true, allow_nan=false, valeurs limitées à chaînes ASCII, entiers, bool et tableaux/objets, aucune clé dupliquée. Digest SHA-256 sur les octets canoniques du plan; digest et consentement sont externes au plan. Aucun changement de plan après consentement.
- Le consentement local doit lier digest, identité de partie, baseline et session; aucun consentement réutilisé après modification. Le format interne de preuve, et la projection canonique du jeu, sont à qualifier dans #12; aucun adaptateur ne peut déclarer la capacité d'écriture avant leur stabilisation.

## Protocole d'exécution / single writer

1. PREVIEWED : plan validé syntaxiquement et sémantiquement; preuve et capacités vérifiées, diff affiché.
2. APPROVED : confirmation explicite du joueur du digest exact.
3. PREPARED : acquérir verrou local par partie (refuser si concurrence), relire build/slot/branche/baseline, vérifier jeu en état sûr; créer copie préopération durable et manifeste (identité, hash, taille, chemin local sûr, état du journal) puis vérifier copie. Si impossible, abandon sans écriture.
4. APPLYING : revalider état et consentement, journal durable avant chaque action; exécuteur natif unique. Si état change, panne, écriture partielle ou résultat inattendu, arrêter. Pas de rejeu automatique d'une action à résultat inconnu.
5. VERIFYING : relire invariants, état attendu, sauvegarder via chemin autorisé puis vérifier après rechargement sur copie; pas de déclaration de succès avant preuve.
6. COMMITTED : seulement après vérification complète. Journal conserve plan, preuve, manifeste et résultats. Idempotence par plan_id/digest et état final vérifié, pas par répétition d'écritures.
7. ROLLBACK_REQUIRED : résultat inconnu, échec de vérification ou crash; bloquer nouvelles mutations, lire journal et état, ne jamais écraser une sauvegarde modifiée ailleurs.
8. ROLLED_BACK : restauration de la copie préopération seulement dans un contexte sûr, jeu fermé ou API explicitement qualifiée, validation du digest et de la lignée, vérification après reload. En cas d'échec, RECOVERY_REQUIRED et instructions de restauration manuelle, sans prétendre au succès.
9. ABORTED : refus avant écriture. Si une mutation a pu avoir lieu, utiliser ROLLBACK_REQUIRED plutôt que ABORTED.

Le protocole ne promet pas d'atomicité du jeu, ni de restauration fidèle d'un Sim purgé sans données. En alpha, uniquement sur copies de partie. Le rollback natif est la responsabilité du même propriétaire que Repair Engine. Contrat d'adaptateur à tester sur simulateurs et vrais builds; recette indépendante humaine obligatoire.

## Gate de livraison commun
Tests de contrat : digest stable, changement d'état/consentement, version inconnue, doublon d'opération, lignée incorrecte, cycle, preuve absente, interruption avant et après action, sauvegarde non vérifiée, échec reload, restauration et conflit externe. Aucun test synthétique n'est une preuve de qualification in-game. Les deux agents doivent partager la révision exacte du contrat, puis coordonner les tests croisés avant toute activation de mutation.
