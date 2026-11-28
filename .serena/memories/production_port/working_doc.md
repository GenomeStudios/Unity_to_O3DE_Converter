---
name: production-port-working-doc
description: Working doc of the production_port plan - the log of its increments, proofs and fixes, newest first.
metadata:
  type: working_doc
---

# production_port - working doc

Plan: `.serena/memories/production_port/plan.md`.

IDs: P plan, D decision, Q open question, I stage (increments I.na), T proof, F fix. Report words: verified (the person ran it and confirmed), ran (executed with logs), built (compiles only).

## Log (newest first)

## 2026-11-27 - T.4: the five other beds (ran)

One unattended chain after cycle 4, on the same code (suite 69/69 before it): `user/<run folder>/port_regress.log`.

| Bed | Prefabs | Against its last run | Its levels |
|---|---|---|---|
| office | 221 pass, 1 unmeasured | no change | Showcase 225 pass |
| tirgames | 262 pass, 1 unmeasured | 6 fixed, 0 regressions | club 2017 pass, 19 fail |
| nature | 262 pass, 1 fail, 3 unmeasured, 790 dropped levels | no change | four scenes: 659 pass, 67 fail |
| alchemist | 149 pass, 1 fail, 7 unmeasured | no change | three scenes: 1321 pass, 49 fail, 4 unmeasured |
| alienforest | 2 pass, 1 unmeasured, 82 dropped levels | no change | Demo1 7007 pass, Update_1_2 17 pass |

(Each scene has one more failing row than counted here, its notes row: a camera's flare layer, a script Unity has lost.)

No prefab row regressed on any bed. The hierarchy and active-state rows pass in every scene of every bed.

The failing level rows of the other beds are all of D.14's new count of models and collider shapes per placement, which no run before this plan made. Each was looked at in Unity's dump; none comes from this plan's changes:
- tirgames, 19: seventeen mirrored placements with a mesh collider (Q.3), and two ice buckets whose tiny convex collider Unity itself gives no shape (`mem:nature_pack/plan` Q.9). The probe of the run before this plan, read with the new count, had 48.
- nature, 67: the collider sits on a lower LOD level's object, dropped with it (Q.7).
- alchemist, 37: a mesh collider with no mesh assigned has no shape in Unity and is written here with the model's mesh; 9: a mesh filter that has lost its mesh shows nothing in Unity and a model here; 1: colliders a scene adds onto a placed prefab are not carried (Q.8); 2 more rows (a table's collider, a stair's collider object turned) were not looked into.

The Unity project of the Del Lago scenes lists the same 68 changed files in `git status` as before the work; Unity was opened on it once, for the first truth dump.

## 2026-11-27 - I.3i, I.4: cycle 4 (ran)

`baseline_2026-11-27/cycle_4_report.*`. Convert 576/576, 6/6; cook ok in 469 s, 0 failed jobs; the lobby loaded in 195 s. Against cycle 3: 28 fixed, 0 regressions.

| | pass | fail | unmatched | unmeasured |
|---|---|---|---|---|
| Prefabs (576) | 553 | 4 | 17 | 2 |
| DelLagoLobby | 21892 | 9 | 1 | 10 |
| LobbyDecoyDemoFinal | 1300 | 7 | 0 | 7 |
| MedRoom | 1429 | 2 | 1 | 4 |
| DelLagoRoof | 409 | 1 | 1 | 2 |
| DecoyBusScene | 520 | 1 | 0 | 4 |
| IntroScene | 526 | 1 | 0 | 4 |

- Hierarchy: passes in all six scenes (37,920 objects compared in the lobby, 45,448 over the six).
- Active state: passes in five; in the lobby 2 of 37,938 differ, both below a 2D rig that is not converted.
- Every row that is left, by cause:
  - 8 placements (four, in two scenes) that are mirrored and carry a mesh collider, which PhysX gives no shape under a mirror (Q.3). First taken for colliders a scene switches on; Unity's dump shows each is mirrored, with its mesh collider enabled in the prefab;
  - 3 placements of a 2D rig (`.psb`), and 5 scene objects that hang below a bone of such a rig (out of scope);
  - 1 placement turned 0.92 degrees off (`PrefabUnit-BalconyAttacker` in MedRoom), not looked into;
  - the notes row of each scene: 3 to 51 objects, the roots of the character-unit and pick-up prefabs, do not name all their scripts. Left as it is: the person set the limit at the arrangement of assets while this ran.
- Prefabs: the 17 unmatched are the character units, whose 2D rig is not converted; the 4 that fail are two user-interface prefabs (their layout is not converted, and a prefab's row has no rule for that yet) and two of the project's own with one or two elements each.

What cycle 3 left, and what was done about it:

What cycle 3 left, and what was done about it:
- The notes row failed on some 150 objects, nearly all roots of the project's character and pick-up prefabs. Those are prefab *variants*: the variant's file holds its scripts as components of a stripped object of the placed base. The prefab parser dropped them. Now `platforms.unity.unconverted.added_onto_placements` hands them to the nested placement, and the prefab writer patches a note onto the base's entity (`PREFAB_NOTE_HEADING`). An added note's component key carries its component id (`UnityNote_<id>`), so a variant's note and a scene's on one entity both stay.
- Seven objects started active where Unity has them off: scene objects and placements hanging below a placement whose root the scene switches off. `_create_objects_below_placement` now asks the placed prefab's states for the entity the object hangs under.
- Forty placements had an object inside off its place: a drawer two prefabs deep pulled open, an elevator's doors (a nested prefab) slid apart. `placement_scale.resolve_transform_overrides` sorts a placement's transform overrides into the prefab's own and the ones further inside, and the patches are worked out one prefab down at a time. The same map (`nested[...]["transforms"]`) gives a scene object its parent inside a nested prefab (`entity_of_transform`), which was three rows of MedRoom's hierarchy.

F.6 A shell heredoc collapsed the backslashes of a regular expression written into `unconverted.py` (the file did not import). Known trap of this machine (`mem` dev-environment): text with backslashes goes through the Edit or Write tool. Repaired by Edit.

## 2026-11-27 - I.3d to I.3h: cycle 3 (ran)

`user/Parity_DelLago/baseline_2026-11-27/cycle_3_report.*`. Truth from the cache; convert 576/576 prefabs, 6/6 scenes, 264 prefab entities with a note; cook ok in 547 s, 0 failed jobs; the lobby loaded in the Editor in 197 s (88,804 entities, 29,185 meshes).

| | pass | fail | unmatched | unmeasured |
|---|---|---|---|---|
| Prefabs (576) | 552 | 5 | 17 | 2 |
| DelLagoLobby | 21872 | 29 | 1 | 10 |
| LobbyDecoyDemoFinal | 1280 | 27 | 0 | 7 |
| MedRoom | 1425 | 6 | 1 | 4 |
| DelLagoRoof | 409 | 1 | 1 | 2 |
| DecoyBusScene | 520 | 1 | 0 | 4 |
| IntroScene | 526 | 1 | 0 | 4 |

Against cycle 2: 123 elements fixed, 0 regressions. The hierarchy row passes in five scenes (37,920 objects compared in the lobby); the active-state row in five (7 wrong of 37,938 in the lobby, from 3,233).

What went in:
- I.3d `prefab.transform_document`: a `RectTransform` is read as a transform. Before, the objects of a user interface stood at the top of their prefab or level.
- I.3e `targets/o3de/active_state.py`: the active states of a placement as one computation over the placed prefab's structure and the structures of the prefabs nested in it (D.8). 3,233 objects of the lobby sat in a prefab nested in the prefab that is switched.
- I.3f `placement_scale`: `overrides`, `written_scale`, `prefix`, `nested_sidecar`; a nested placement's container and root patched; `prefab_writer.root_scale_patches`, `inside_transform_overrides` (D.7).
- I.3g `scale_carry._frame_below`: the exact place under a skew (D.9). 310 rows of the lobby were 12 mm off: a floor un-scaled inside a block stretched (78.5, 27.9, 0.27) and turned 7e-7 rad inside it, which over 57 m is a skew of a five-thousandth.
- I.3h harness: float steps (D.15), user interface objects unmeasured (D.11).
- I.4 notes and tags (D.10): `platforms/unity/unconverted.py`, `components/notes.py`; the probe counts Comment and Tag components per entity (rebuilt, 0 errors).

F.5 The first design of the active-state fix patched the nested entities after the fact. Unity's rule is not sequential (a part switched on below something off stays off), so the patches became the difference between two computed states. The old `active_state_patches` is gone.

## 2026-11-27 - I.3b, I.3c: cycle 2 (ran)

`baseline_2026-11-27/cycle_2_report.*`. 551 of 576 prefabs pass. Lobby 21418 pass / 492 fail; the new rows showed what the positions of placement roots never did: 3,233 active states wrong, 163 placements with objects inside off their place, 240 placements and 70 objects 12 mm off, the user interface objects under no parent.

- Harness: `objects_inside` (every object inside a placement measured), `structure_rows` (hierarchy, active state), the probe's `startsActive`.
- Converter: `targets/o3de/placement_scale.py` (D.6) with its equivalence tests.

F.4 Cycle 1 ended without a report: `compare.prefab_frame` inverted a singular matrix (a project prefab whose root has a zero scale). Guarded.

## 2026-11-27 - I.1, I.3a: the bed, cycle 1 (ran)

Truth ok in 111 s: 886 prefabs, 559 models, 6 scenes, 59,621 objects, 0 matrix mismatches. Convert 576/576 prefabs, 6/6 scenes, 26,114 entities, 21,730 prefab references, 3 missing. Cook ok in 730 s, 0 failed jobs.

- I.3a `prefab.parse_component`, `prefab_writer.removed_component_patches`, `rigidbody_override_patches`, `NOT_CARRIED` (D.3 - D.5); `tests/unit/test_placement_removals.py`.

F.3 Unity rewrote a material of the project while it was open for the truth dump (`Assets/UniStorm Weather System/Materials/Clouds/UniStorm Volumetric Clouds.mat`); the file was modified before the run already, and `git status` of the Unity project lists the same files before and after. Nothing was committed there.
F.2 Two of six scenes failed to convert: a material in Unity 5's form (`data: first / second` repeated) broke the reader. `asset_database.saved_properties_as_lists`; one unreadable material no longer fails a scene.
F.1 `apply_overrides.py` stopped on `rigidbody.py` and `mesh.py`, which were CRLF in the working copy: brought to LF.

## 2026-11-27 - plan written

The person asked for the Layer0 scenes of the Del Lago Layover project in O3DE, with both packs as prefab packs and the overrides handled throughout. Survey by script (in the plan); bed files written by `make_dellago_project.py` of the session's scratch folder (576 marked prefabs, six scenes).
