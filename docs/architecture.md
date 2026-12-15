# Architecture / décision G1–G2 provisoire

Refs #1. RAIDER / TEOS APL profile M, data integrity risk high. Human acceptance and release baseline pending.

- Core: pure Python standard library, no game dependency. Schema 1; lineage explicit, positive canonical uint64 IDs as decimal strings; parent directed parent→child; marriage/divorce/widow symmetric, not inferred. Hashes of normalized input, cycle check, no save mutation.
- Legacy vs modern graph: separate read adapters, capability probe before any future write. Patch 1.121.342 changes graph semantics; see https://thesims4moddersreference.org/reference/patches/1121342/ .
- Preserve missing ancestors as evidence, not automatically recreated Sims. Historical evidence may be incomplete. Current union state is not a chronology; event provenance and remarry support require a future schema.
- Reuse-first: S4CL (https://github.com/DeviantGameMods/Sims4CommunityLibrary) adapt after license/API/version checks; ts4-save-data-reader (https://github.com/gametimedev/ts4-save-data-reader, GPL-3.0) evaluate as separate tool; Riv genealogy (https://github.com/rivforthesesh) learn. No third-party code incorporated.
- Dependency path: core → real data read adapters → durable evidence store → reviewed repair plan with backup and rollback → in-game acceptance on copied save → package. No repair capability until independently tested.
- CI tests synthetic snapshots on supported Python; no claims about game ABI or save compatibility. No paid resources. 
