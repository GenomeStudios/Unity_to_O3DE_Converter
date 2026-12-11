---
name: multi-collider-working-doc
description: Working doc of the multi_collider plan - the log of its increments, proofs and fixes, newest first.
metadata:
  type: working_doc
---

# multi_collider - working doc

Plan: `.serena/memories/multi_collider/plan.md`.

IDs: P plan, D decision, Q open question, I stage (increments I.na), T proof, F fix. Report words: verified (the person ran it and confirmed), ran (executed with logs), built (compiles only).

## Log (newest first)

## 2026-12-10 - F.6: ConverterTest's office levels empty after the person's copy (ran)

Symptom: after copying ConverterTest's office assets into the game project, the person opened ConverterTest: OfficePack_Example held its lights and little else; `PrefabLoader::LoadTemplate - Loading nested instance 'Instance_[...]' ... failed` for each placement, after `Failed to open '...\ConverterTest\Assets\OfficePack\Prefabs\Couch_2seat.prefab'`. The person suspected the engine's performance work.
Cause: the folders were dragged between two folders of drive D:, which Windows Explorer does as a move. ConverterTest's flat-layout files left it: `Prefabs/*.prefab` (222), `Meshes/*.fbx` with their sidecars (464) and one texture sidecar. Files the game project already held at the same paths (textures, materials, the built-in cube; byte-identical) were skipped and stayed in both.
Fix: the 687 files moved back by rename, never overwriting (`office_restore.py` in the session's scratch; every move in `office_restore_log.json`). Whose file is whose came from the runs' records (ConverterTest's 222 prefab paths are flat, the game run's 222 are in subfolders, no overlap) and from time (every moved file older than the game run of 16:26). The cube stays in both: both projects' Showcase uses it.
- Every nested prefab path resolves again: ConverterTest's OfficePack_Example (192 prefab files), Showcase (216), Bench_Parity_Office (222); the game project's OfficePack_Example, Showcase and DelLagoLobby.
- `AssetProcessorBatch` on ConverterTest processed the restored files: 458 jobs, 0 failed (5 min).

## 2026-12-10 - F.5: couches turned and desks moved in the game project; it did not read FBX root transforms (ran)

Symptom: in the game project the OfficePack furniture stood wrong (couches turned around, desks moved) where the same converter output stood right in ConverterTest; unchanged after the I.4c conversion and after the person copied ConverterTest's office assets in. The game project's Editor log had no transform patch failing (160 warnings, all the material default slot).
Cause: ConverterTest has `Registry/assimp_settings.setreg` (`/O3DE/Preferences/SceneAPI/AssImpReadRootTransform` true, from O3DE's project template). The game project, made 2026-01-27, never had it, and the engine's default is false (`AssImpSceneWrapper.cpp`). With it false, `SceneSystem::Set` gives a Z-up FBX no turn where the converter's rules (`assetinfo_writer._RAW_FROM_PIPELINE`, measured in ConverterTest) expect a half turn about Z. 108 of the 168 office props (every couch and desk) and 3 of the 51 building meshes are Z-up 3ds Max files (UpAxis 2, FrontAxis 1, sign -1); all 256 GentlemansClub files are Y-up (FrontAxis 2, sign +1), which both paths turn alike. Neither the engine's performance work nor the converter's output is involved.
Correction to I.4c and the report below: the nested overrides explain why some cabinets and drawers differ from ConverterTest's 2026-11-26 OfficePack_Example; the turned couches and moved desks were this setting.
Fix, with the person's go-ahead ("I'd like to get the project up to normal standards"):
- O3DE's template file copied into the game project's `Registry/` (byte-identical to the template and to ConverterTest's).
- The setting is not part of a scene job's fingerprint, so `AssetProcessorBatch --reprocessFileList` with the 521 model sources of the game project's asset database (494 of its Assets, 27 of engine gems): all 521 processed, 983 jobs, 3 failed (two Script Canvas files and a dialogue database of GS_Play gems, failing in every earlier session too), 9 min. It also removed the products of the files moved back to ConverterTest, except 7 prefabs that nest others (Table_corner, Bookshelf_A and _B, W_3x_Elevator, Dresser_A_singlesided, Folderholder, Storage_metalbox): their sources stayed in the asset database, likely queued again for their nested prefabs' removal. A second plain pass removed them (0 flat prefab sources left).
- After: the processed position and normal buffers of every office mesh are byte-identical between the game project and ConverterTest (122 meshes of Z-up files, 138 of Y-up files).
- The converter warns: `targets/o3de/import_settings.py` (`reads_root_transform`, `root_transform_warning`) reads the project's `Registry/` and `user/Registry/` .setreg files in merge order; `stage_runner.run_asset_processor` checks the O3DE project above the asset output, logs `[Warning] ...` and keeps it in the run's coverage. It looks above the output, not at `o3de_project_root`, which is stale in the game project's pack files (they name ConverterTest while their stages write into the game project). Proof: `tests/unit/test_import_settings.py` 7/7, with a Stage 1 run into a temporary project with and without the file; suite 76/76 (ran).

## 2026-12-10 - I.4c: the game project converted with the collider components (ran)

The person: "No need to back them up. Please update those assets freely". Run by `game_convert.cmd` in the session's scratch: `converter_cli.py run <AssetConvert>/<file> --seed 1234 --quiet`, office then tirgames each with `--project-out` back into its own file (the dellago file lists them as references and reads their prefab records from there), then dellago (its bookkeeping to the scratch, the file kept as written). office 61 s, tirgames 40 s, dellago 5 min; every exit 0.
- Packs: OfficePack 222 prefabs (402 Primitive, 21 Mesh Colliders, 253 static bodies), GentlemansClub 263 (254, 68, 275); no collider entity, no shape collider; both records in the new entity map.
- Levels, nested prefabs expanded, by script (before: the 2026-12-03 files):

| Level | Before | After | Fewer |
|---|---|---|---|
| DelLagoLobby | 88,680 | 60,513 | 28,167 (31.8 %) |
| MedRoom | 7,068 | 4,341 | 2,727 (38.6 %) |
| LobbyDecoyDemoFinal | 5,153 | 4,372 | 781 (15.2 %) |
| DelLagoRoof | 1,820 | 1,452 | 368 (20.2 %) |
| DecoyBusScene / IntroScene | 822 / 828 | same | 0 |
| OfficePack_Example | 5,866 | 4,468 | 1,398 (23.8 %) |
| Showcase | 1,025 | 701 | 324 (31.6 %) |
| GentlemensClubScene | 5,555 | 5,369 | 186 (3.3 %) |
| nine levels | 116,817 | 82,866 | 33,951 (29.1 %) |

  Collider shapes per level unchanged; the lobby file 145.3 to 96.7 MB.
- Placements: the new lobby against ConverterTest's (the bed, measured against Unity: 21,891 placements pass): 60,508 of 60,637 entities the same within 1 cm and turn; the rest are the placements of 30 prefabs the game project's dellago selection leaves out (22 memos, Interact Field, CameraProfileField, RTVoice, Klattersynth, UniStorm, the player controller, UI and dialogue managers; it selects 28 others instead). The run reports them as 63 missing references; the 2026-12-03 lobby held the same 18,891 placements.
- Correction to the report below: the 2026-12-03 files differ from ConverterTest's OfficePack_Example where the Unity scene moves parts of nested prefabs (27 placed prefabs: Table_corner x7, Bookshelf_A x7, W_3x_Elevator x4, dressers, Desk_metal, Cell) and turns locker doors (13). ConverterTest's OfficePack_Example is the conversion of 2026-11-26, before nested overrides were carried, so it shows the prefabs' own layout. The first script missed this (it applied no patch into a nested instance). Checked by hand on `Table_corner (4)`: the scene sets `Table_cabinet_B`'s root (transform 2153978242168259595, the nested record's `root_transform`) to local (-0.003, 0, 1.774) turned; its world position (-6.774, 1, 33.834) in Unity is (-6.774, 33.834, 1.0) in O3DE, where the new conversion places it.
- The model import settings carry new ids (seeded), so the first open re-processes the packs' FBX files once.

## 2026-12-10 - Report: placements wrong in the Del Lago Layover game project (investigated; not this work's output)

The person saw couches turned and desks moved in the game project `D:/OffLocalDev/del-lago-layover-2026` (its OfficePack_Example and lobby) and read it as this work's. My report had said "the Del Lago project" for the Del Lago bed inside ConverterTest.
- This work wrote only to ConverterTest (the bed: `Levels/DelLago`, `Assets/DelLago`). The game project still holds the conversion of 2026-12-03 (lobby 17:01, 145 MB, `_Collider_N` entities; OfficePack_Example 14:45), made from its own project files in `AssetConvert/` (office, tirgames, dellago; the last references the other two).
- Its files place everything as ConverterTest's do (ran: scripts that expand templates and nested instances and apply the patches as O3DE holds them). OfficePack_Example: 4,468 entities compared; the same but the spot lights (light placement option) and a few nested overrides (locker doors, pipe holders, two lamps). Lobby: 60,508 of ConverterTest's 60,637 entities have a same-named entity within 1 cm with the same turn; the rest are scene-only objects (interact fields, voices, UniStorm).
- The Editor runs an engine rebuilt 2026-12-10 03:23 with uncommitted changes since 2026-12-09 (prefab loader paths behind `ed_prefab*` cvars, one listener for sort components, transform dirty marking, shape collider body moves, runtime Crc in JSON lookups, perf traces). Read: none of them changes where an entity or a mesh is placed. ConverterTest's lobby, converted today, looks right on the same build (the person).
- The 616 to 777 "patches couldn't be applied" warnings are the converter's material patches (`add .../EditorMaterialComponent/Controller/Configuration/materials/{}`): O3DE holds `materials` as a list, so the add fails and the instance loses that material (288 `Floor_10x10` in the lobby). The instance's other patches still apply (O3DE turns the halt into a skip). ConverterTest's new lobby has them too (616). Older than this work; a converter defect of its own.
- Open: why the Editor shows the 2026-12-03 data away from where its files put it.

## 2026-12-10 - F.4: a collider a placement removes is not moved first (ran)

F.4 A placement that stretches or mirrors its prefab and also removes or switches off one of its colliders: the scale's layout moved that collider to the container (removed from its entity, added on the container) and the removal patch then removed it from its entity again. Applying the patches fails on the second removal, and the container keeps a collider Unity has removed. Found reading the code during the chain; no level of the six beds holds the case (no repeated removal in any instance's patches, counted by script). Fix: `prefab_writer.taken_away` (the removals and switches `removed_component_patches` already read) gives `instance_scale_patches` the colliders a placement takes away, and `placement_scale.collider_layout` leaves them out of both sides: the removal alone takes them from where the prefab holds them. Test `test_a_mirrored_placement_that_removes_a_collider_takes_it_away_once` (`test_placement_scale` 20/20); without the fix the same scenario removes the box twice and applying the patches fails (checked by script). Suite 75/75. The six beds' output does not change.

## 2026-12-10 - I.4: the beds converted again (ran)

Chain (`chain_beds.cmd` in the session's scratch): `convert` for the six beds, then `cycle` for each, the Del Lago bed first. The cook in the Del Lago cycle was the full re-cook after the engine rebuild (F.3): ok in 749 s, 0 failed jobs; every prefab and level cooked with the new components.

Del Lago, entities per level from the probe (cycle 4, then now):

| Level | Before | After | Fewer | Collider shapes before / after | Entities holding shapes now |
|---|---|---|---|---|---|
| DelLagoLobby | 88,804 | 60,637 | 28,167 (31.7 %) | 44,795 / 44,795 | 27,356 |
| MedRoom | 7,164 | 4,436 | 2,728 (38.1 %) | 4,692 / 4,692 | 1,995 |
| LobbyDecoyDemoFinal | 5,243 | 4,462 | 781 (14.9 %) | 1,992 / 1,992 | 1,166 |
| DelLagoRoof | 1,909 | 1,541 | 368 (19.3 %) | 781 / 781 | 485 |
| DecoyBusScene | 891 | 891 | 0 | 267 / 267 | 203 |
| IntroScene | 897 | 897 | 0 | 267 / 267 | 203 |
| (baked prefab level) | 3,624 | 2,976 | 648 (17.9 %) | 1,773 / 1,773 | 1,088 |

The six levels: 104,908 to 72,864 entities, 32,044 fewer (30.5 %); no `_Collider_N` entity is left anywhere, and every level holds exactly the collider shapes it held. The lobby's probe session took 115 s (cycles 1 to 4: 193 to 207 s); from opening the level to probing it, 36 s (115 s at cycle 4). One sample each, both after a cook.

Del Lago report against the previous one (the I.1 compare of the cycle-4 records): 2 fixed, 0 regressions, 1 cluster closed ("collider Box: no shape in O3DE", 2 elements), 0 opened. Prefabs 554 pass, 4 fail, 17 unmatched, 1 unmeasured; colliders 1,856 pass, 1 fail (the ice bucket's extra shape, I.1), 2 unmeasured. Every scene's placement and structure rows as before.

Office: prefabs 221 pass, 1 unmeasured, colliders 688 pass, "no change"; cook 229 s, 0 failed jobs.

The other beds (same chain, every cook ok with 0 failed jobs, every cycle exit 0):

| Bed | Prefabs | Against its last run | Its levels |
|---|---|---|---|
| tirgames | 262 pass, 1 fail | 0 regressions, 1 cluster opened | club: the 19 mirrored mesh colliders as before (production_port Q.3) |
| nature | 262 pass, 4 fail, 790 dropped levels | 0 regressions, 1 opened | as before |
| alchemist | 149 pass, 6 fail, 2 unmeasured | 0 regressions, 1 opened | the 39 collider rows as before (Q.8 and two older rows) |
| alienforest | 2 pass, 1 unmeasured, 82 dropped levels | no change | Demo1, Update_1_2 as before |

Each opened cluster is "collider: more shapes in O3DE than in Unity" on prefabs that were unmeasured: a mesh collider Unity gives no shape to measure (Tirgames' ice bucket; Nature's two dry beech boughs and a river stone; Alchemist's five interior walls, a mesh collider with no mesh assigned, Q.8), whose O3DE shape the old pairing filed under it by order (I.1). No scene row that passed fails but the lighting rows.

The lighting row (the level's Gradient GI read back by the probe) fails in every scene of every bed: the probe's property read-back now finds no "Gradient GI (IBL)" component (scrub 0 entities; 1 at cycle 4), though the entity and its component are in the level and the probe's record lists the entity. Not this work's: the office's Showcase, which this change leaves alone there, fails the same way. The engine SDK was rebuilt on 2026-12-09 on o3de `0e3bc3e558`, "EditorPythonBindings: structured method calls with explicit errors (#20330)", which the probe session's `EditorComponentAPIBus` calls go through (`parity/o3de/session.py` `scrub_components`). Left for its own look.

## 2026-12-10 - I.2a, I.3a: collider components in both stages and through placements (ran)

The person approved I.1 and D.2 ("Yes please I'd like to see the working project actually carry the reduced number of entities due to this significant upgrade"). Q.1 and Q.2 resolved into D.12 and D.13 (plan).

What changed:
- `platforms/unity/components/colliders.py` (new, WEIGHT 100) replaces `box_collider.py`, `sphere_collider.py`, `capsule_collider.py`, `mesh_collider.py` (deleted). One processor parses the four Unity colliders and writes each as a component on its host: `EditorColliderComponent` (ShapeType 0 sphere, 1 box, 2 capsule; offset and turn in the ColliderConfiguration) or `EditorMeshColliderComponent`, key `<type>_[<Unity collider file id>]`, plus one `EditorStaticRigidBodyComponent` per host without a dynamic body. Pure parts shared with the placement patches: `primitive_shape` (Unity's scale rule), `without_stretch`, `carried` (through each entity's move, turn and even scale), `scaled`, `primitive_component`, `mesh_collider_component`, `component_key`.
- The host (`host_of`): the object's entity; when it carries a scale by axis, the nearest entity above with none (an object, the root, the container); not when the object starts switched off or has a dynamic body; a mesh collider always on its own entity. `collider["emitted"]` = `{entity, components, static_body}`.
- `rigidbody.py`: dynamic bodies only.
- `base.py`: `ProcessingContext.container`, `inactive_ids`.
- `matrix3.o3de_euler_matrix`: the inverse of `prefab_writer.quaternion_to_euler`.
- `prefab_writer.py` and `scene_converter.py`: an entity goes into the file's entities before its children are written (a child's collider may go on it); the container rides in the context. Entity map: `static_body_entities` (was `static_body_objects`), `root_refuses_non_uniform_scale` dropped. `removed_component_patches` removes a collider's component from its host (`entity_path`: `/ContainerEntity` or `/Entities/<alias>`) and the host's static body with its last collider; an older map's own collider entity is still removed whole (D.11). `instance_scale_patches` hands the placement's `m_IsActive` switches on (D.12).
- `placement_scale.py`: `collider_layout` lays the prefab's colliders out by the writer's rules for the scale before and after; `_collider_patches` patches the differences as components (add, remove) and the static bodies; a collider hosted on the container makes even a uniform rescale patch it. `_shapes_written`, `_fresh_aliases` and the shape-component constants are gone. An entity map without `static_body_entities` gets no collider patches and a warning (D.11).

Proofs:
- T.2 / T.4 unit tests (ran): `test_collider_placement` 14/14 (rewritten: the shape per kind, Unity's scale rule, the Euler inverse, carrying, keys; in a prefab an upright and a lying capsule on the pole itself, a stretched pole's capsule on the stand with Unity's height), `test_collider_scale` 7/7 (rewritten: a desk's six boxes on one entity with one static body, mirrored, mirrored and stretched, two boxes of a stretched board, a stretched root handing its colliders to the container, a switched-off object and a dynamic body keeping theirs), `test_placement_scale` 19/19 (the equivalence holds with colliders on the container: stretch, mirror, mirror and scale, uniform, transforms inside, nested prefabs), `test_placement_removals` 17/17, `test_collision_stamping` 8/8, and the others that named the old components (`test_mesh_stretch`, `test_scene_fidelity`, `test_instance_overrides`, `test_component_order`, `test_conversion_trace`, the two reference integration tests).
- Full suite: 75/75 modules after the last fix (`QT_QPA_PLATFORM=offscreen python tests/run_all.py`) (ran).
- Del Lago before the change (cycle 4 probe, kept in the session's scratch `dellago_before_counts.json`): baked prefab level 3,624 entities (648 `_Collider_N`), lobby 88,804 (28,167), MedRoom 7,164 (2,728), LobbyDecoyDemoFinal 5,243 (781), DelLagoRoof 1,909 (368), DecoyBusScene 891 (0), IntroScene 897 (0).
- The office bed converted with the new processor: 222 prefabs, 281 entities, 402 Primitive Colliders, 21 Mesh Colliders, 253 static bodies, no collider entity, no shape collider; 417 colliders on their object's entity, 7 on an entity above (objects with a scale by axis in the prefab itself) (ran).

- The six beds converted again (chain, 02:40 to 02:52, every convert exit 0). The Del Lago output by script: 576 prefabs hold 1,119 entities (cycle 4: 212 more, the collider entities), 723 Primitive Colliders, 89 Mesh Colliders, 548 static bodies, 4 containers hosting colliders (a root with a scale by axis). Levels: the lobby 97.1 MB (cycle 4: 145.6 MB), 292,889 patches, no collider entity added; its stretched and mirrored placements move 14,036 colliders onto their containers and keep 8,058 containers in the game. MedRoom 6.9 MB (11.2), LobbyDecoyDemoFinal 3.2 (3.4), DelLagoRoof 1.3 (1.6). Two scene objects found no entity above without a scale by axis and kept their collider (logged) (ran).

F.2 A prefab's container is written editor-only by default (`create_container_entity`, the Meshes tab's `prefab_wrapper_editor_only`), and the game leaves an editor-only entity out with everything on it: colliders hosted on a container would stand in the Editor and the probe and be missing in the game. Found reading the module again during the office cycle. Fix: `colliders.keep_in_game` writes `IsEditorOnly` false on a container that hosts colliders; the entity map keeps `container_editor_only` (the setting); `placement_scale._collider_patches` patches the flag when a placement's container gains or loses its colliders. A level's container is no editor-only entity. Tests: `test_collider_scale` (a hosting container is kept, a plain one stays as set), `test_placement_scale` (the flag patched, and compared in the equivalence). Suite 75/75 (ran).

F.3 The engine SDK was rebuilt on 2026-12-09 (15:56), so the first cook re-cooks the whole ConverterTest project (14,082 files, engine assets included). The office cycle was stopped in its cook (its own processes, by id) so that every bed is converted before the one long cook: chain `convert` x6, then `cycle` with the Del Lago bed first.

## 2026-12-10 - I.1a: the harness pairs shapes by where they stand (ran)

What changed:
- `parity/report.py`: `collider_pairs` replaces `o3de_shapes`. Over one placed prefab, every Unity collider is paired with an O3DE shape found on its object's entity, on an older conversion's collider entity below it (`<object>_Collider_<n>`, paired by that name as before), or on any entity above it up to the prefab's container; nearest bounds first, each shape once. What is left on an object's entity stands for its switched-off colliders first, then counts as left over on that object (the container's on the root object). `compare_prefab` resolves every object's entity before it builds elements; `collider_elements` takes the pairing. `Cycle.by_id` added.
- `parity/README.md`: where a collider's shape is looked for.
- Scene rows needed nothing: a placement's count of collider shapes takes every entity with an instance path below it, its container and the nested ones included.

Proofs:
- T.1 unit tests: `tests/unit/test_parity_compare.py` 52/52 (four new: shapes on one entity in another order, a collider hosted above its object, the container's shapes and a stray one, an older collider entity and a switched-off collider) (ran).
- T.1 `python parity/parity.py compare parity/configs/dellago.json` on the cycle-4 records (185 s for the prefabs): against cycle 4, 0 fixed, 0 regressions, 0 clusters closed, 1 opened. Every scene row as at cycle 4. Prefabs 553 pass, 5 fail, 17 unmatched, 1 unmeasured (cycle 4: 553, 4, 17, 2) (ran).
  - The one change: `TirgamesAssets/PBRBarProps/Prefabs/IceBucket01_1_1` goes from unmeasured to fail, "1 more shape(s) in O3DE than colliders in Unity". Unity gives its mesh collider no shape to measure (the ice buckets of the Tirgames bed, production_port T.4); the old pairing filed O3DE's shape under that unmeasured collider by order and hid it. The scene rows counted the same difference already. Kept: it is the truer verdict.

F.1 The edited files came out with CRLF line ends while the index holds LF, so git showed every line changed (report.py: 3,054 lines). Cause: the editing tools on this machine write CRLF (and Python's `write_text` translates line ends on Windows). Fix: the files turned back to LF by bytes; after every edit, check `git diff --stat` against `git diff --ignore-cr-at-eol --stat`.

## 2026-12-10 - plan written

The person asked for the collider system rebuilt on PhysX Primitive and Mesh Colliders, several per entity, with no collider entities, and the Del Lago bed converted again.

Survey of the current output (cycle 4 of the Del Lago bed, by script):
- Collider entities in the converted prefab files: 187 extra boxes, 20 extra capsules, 5 lying capsules. Object entities holding a collider: 540 unscaled, 60 with a scale by axis, none mirrored.
- The lobby, nested placements expanded: 21,932 collider entities come from the placed prefabs' files (12,239 extra boxes, 4,850 extra capsules, 4,843 lying capsules); its placement patches add or rewrite 12,109 more (12,013 boxes, 96 capsules) on 4,805 stretched or mirrored placements, none switched off. MedRoom: 2,697 from files, 1,306 from patches. LobbyDecoyDemoFinal: 859 and 1. DelLagoRoof: 312 and 56. The two bus scenes: 4 each.

Engine facts the design stands on are in the plan's Design section: any number of Primitive and Mesh Colliders per entity; a primitive on an entity with a scale by axis is turned into a convex hull, exact for a box, a stretched hull for a sphere or a capsule, and no shape under a mirror (PhysX refuses a negative scale on a convex mesh).
