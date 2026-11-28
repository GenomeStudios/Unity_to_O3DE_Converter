---
name: production-port-plan
description: PIT plan for the first production port - the six Layer0 scenes of the Del Lago Layover Unity project (a game's levels, built from the Office and Tirgames packs) converted into O3DE with both packs as prefab packs, every override of a placement carried or accounted for, and the levels' structure kept for a port of the gameplay.
metadata:
  type: plan
---

Feature: `production_port`. Working doc: `.serena/memories/production_port/working_doc.md`. IDs: P plan, D decision, Q open question, I stage (increments I.na), T proof, F fix.

Starts from `mem:nature_pack/plan` (the five beds, a scale by axis, what a scene hangs below a placed prefab) and `mem:second_pack/plan` (what a scene holds). How the harness works: `mem:parity_harness/record`. Machine facts: `mem:parity_harness/environment`.

## P - Deliverable
The person asked on 2026-11-27 for the scenes of `D:/OffLocalDev/dellagolayover/Assets/_Scenes/Layer0`, which use both asset packs for most of what they show, to be brought into O3DE with the two packs as prefab packs and the overrides handled throughout, to judge whether the whole system is capable for now.

While the work ran the person said what these levels are and what counts (2026-11-27):
- "The Del Lago levels are actual gameplay game content. It's very unlike asset packs."
- No gameplay entity or framework is expected to work. What is wanted: every piece clustered under the parent it has in Unity, and which parent switches a whole group on or off - "that's perfect gameplay conversion" - so that a developer is left with only the particular details of the gameplay.
- Unity's virtual cameras are the equivalent of GS_PhantomCam's; where the target project does not enable that gem, they are left alone.
- Later the same day, setting the limit: "Don't worry about the complexities of the level design. We don't need to worry about the actual gameplay scripts that makes anything happen. We're only aiming to process the assets so that the Del Lago level is able to create the arrangement of assets to make the level a possible thing." and "I can handle the actual gameplay scripting and handling afterwards." And: "The TO O3DE asset processor is a pure asset and object translator. We don't need to worry about programs and processes." So the measure is the arrangement: where every asset stands, under which parent, switched on or off, with its overrides. The notes on entities (D.10) were in by then and stay as a pointer; nothing more is built for gameplay.

So:
- The six scenes are levels of the test project, built of converted prefabs of the two packs (each pack a folder of prefabs of its own) and of the project's own prefabs the scenes place.
- What a placement changes about its prefab is carried into the level, or named with the reason it cannot be.
- Every object keeps its parent and its active state, through placed prefabs and the prefabs nested in them.
- What the converter has no counterpart for (scripts, animators, timelines, cameras, effects, sprites, user interface) leaves its object in place, with a note on the entity naming it, and the object's Unity tag.
- A parity report of the bed says, per scene, where every placement and every object inside it stands, what it shows and collides with, whether the hierarchy and the active states are Unity's, and whether the notes are there.
- Nothing regresses on the five other beds.

For: the person. The bed's report and the levels themselves are the evidence.

Out of scope: converting what the converter makes nothing of (`mem:nature_pack/plan` Q.8): the 2D character rigs (`.psb`, sprite renderers), scripts, timelines, cameras, the layout of a user interface, baked lighting, navigation. They are noted, not converted. GS_PhantomCam components (Q.2).

## Design
- A sixth bed in `D:/OffLocalDev/xxxxxDelete/ConverterTest`: `parity/configs/dellago.json`, conversion project `dellago.u2oproj.json`, output `Assets/DelLago` in the source's folders (`mirror_source_folders`), levels under `Levels/DelLago/_Scenes/Layer0`, measurement level `Bench_Parity_DelLago`, run folder `user/Parity_DelLago`.
- The project's scope is the whole `Assets` folder of the Unity project, with marks: every prefab of `OfficeAndPoliceStation` (222) and `TirgamesAssets` (263), and every prefab the six scenes place or those nest (91 of the project's own: `_Data` 84, others 7). 576 in all, of 886 in the project.
- Survey of the scenes (2026-11-27, by script):

| Scene | Placements | Office | Tirgames | Project's own | Removed components | Notes |
|---|---|---|---|---|---|---|
| DelLagoLobby | 18905 | 13826 | 4938 | 140 | 720 box, 55 capsule, 8 mesh colliders; 8 renderers with their filters; 10 animators | 64 MB; 144 colliders switched off; 418 material overrides; 2953 placements mirror their prefab, 1822 stretch it by axis |
| LobbyDecoyDemoFinal | 961 | 761 | 113 | 87 | 663 box, 22 capsule, 8 mesh colliders; 8 renderers | |
| MedRoom | 1197 | 1083 | 0 | 113 | 1 animator | 11 colliders and 7 renderers switched off; 112 material overrides |
| DelLagoRoof | 258 | 134 | 78 | 45 | | 36 material overrides |
| DecoyBusScene | 206 | 196 | 0 | 10 | 8 box colliders | |
| IntroScene | 206 | 196 | 0 | 10 | 8 box colliders | |

- Placed and no prefab: one model file placed straight in a scene (handled), and 32 `.psb` 2D rigs (an empty entity with a note).
- Beside what they show the scenes hold some 600 scripts, timelines, effects and sprites on their own objects, and add 110 scripts onto objects of placed prefabs.

### What a prefab's entity map keeps (the project file's `outputs.asset_processor.prefabs`)
Everything a placement of the prefab needs, so that neither the scene stage nor a prefab that nests it reads the prefab again:
- `objects` (`placement_scale.object_records`): every object's own transform as Unity stores it, its parent, its colliders as parsed. A placement that scales the prefab, or sets a transform inside it, takes these, puts the new values in, carries the scales down anew and patches what comes out differently.
- `nested` (`active_state.nested_record` + `placement_scale.nested_placement_facts`): for each prefab placed in this one, its instance alias, its parent, its own structure (who is below whom, who is off) with this prefab's switches worked in, the ids this prefab has for its objects and transforms, its guid and the scale set on its root. Unity makes the id of an object inside a placement from the placement's id and the object's own (`instance_object_id`), again for each level of nesting; that is how a scene names an object three prefabs deep, and how the converter finds it.
- `collider_owners`, `static_body_objects`, `mesh_components`, `rigidbody_owners`: where each component was written, for a placement that removes it or sets its values.

## D - Decisions
- D.1 One project for both packs and the scenes, not the two packs' own beds reused: the scene stage finds a placed prefab and its entity map in the output of the same project. The packs are converted again into `Assets/DelLago/<pack>`; the older beds stay as they are.
- D.2 All six scenes of the folder are converted. The person wrote of "two scenes" and of "these various scenes"; three of the six use both packs (DelLagoLobby, DelLagoRoof, LobbyDecoyDemoFinal). Six cover every reading.
- D.3 A component that is switched off (`m_Enabled: 0`) is not written - O3DE has no such switch on a mesh or a collider. A collider keeps its place among its object's colliders; a renderer's object shows no model. The entity's note says so, for the script that switches it on. The same through a placement's override.
- D.4 A component a placement removes is removed from the placed prefab by patches at the end of the placement's patches: a collider's components, its own entity, a model with its materials, and the static rigid body when the last collider goes.
- D.5 A rigid body's overridden values are patched. An override with nothing to be carried into (Unity's own bookkeeping, a static flag, a layer) is named with its reason in the coverage report, not counted as unhandled.
- D.6 A placement's scale that is not the prefab's own is carried into the placed prefab as if the prefab had been written for it: the objects below the root, every box, sphere and capsule collider (written again by the collider processors and diffed), and the prefabs nested in it. The proof is equivalence: a prefab written with scale S equals the prefab written with one and patched by a placement that sets S.
- D.7 What a placement sets on a transform inside its prefab goes the same way (D.6's machinery with the value put into the object's own transform): a scale by axis, one axis of a rotation, a light's rotation with its turn. It reaches the root of a nested prefab (its container is patched) and an object any number of prefabs deep (resolved one prefab down at a time). `child_transform_patches` stays for an entity map of an older run.
- D.8 Active state is one computation per placement: the placed prefab's structure with the placement's switches worked in, gated by whether everything above the placement is on, against what the files give; only differences are patched, onto the prefab's entities and onto those of every prefab nested in it. A part switched on below something that is off stays off, as in Unity (before, the later patch won). What a scene hangs below an object that does not start active does not either.
- D.9 The place of an object below a scale by axis is exact through a skew: beside the scale each object hands down its frame (what Unity's transform does that its entity does not pass on), and a child's place is its position put through it. The entity's rotation and scale stay the best an entity can hold; the skew is still reported.
- D.10 What the converter has no counterpart for is noted on the entity (LmbrCentral's Comment component, field `Configuration`): a script by its class name (its file's name; a package's script from `Library/PackageCache`), a camera and a Cinemachine virtual camera with lens, priority and what it follows. What a scene adds onto an object of a placed prefab, or a prefab variant onto its base, is a note patched onto that object's entity. The Unity tag becomes the entity's tag (Tag component, field `Tags`). The data a render pipeline keeps beside each light is not noted.
- D.11 The objects of a user interface (`RectTransform`) are read like any other for parent, children and state; where the layout puts them is not converted, a scale Unity saves as zero is one. The harness does not measure where they stand.
- D.12 A placement of something not converted (a `.psb` rig) is an empty entity in its place, with what hangs below it and a note.
- D.13 GS_PhantomCam: the test project does not enable the gem, so nothing is written for a virtual camera beyond its note (the person, 2026-11-27). See Q.2.
- D.14 The harness measures a level's structure, not only where things stand: per scene one row each for the hierarchy (every entity under the entity of its Unity parent, containers passed over), the active state (`startsActive` against Unity's active-in-hierarchy), and the notes (every component Unity lists and the converter has no counterpart for is named on the entity, the engine holds a Comment component, the tag is the entity's). Every object inside a placement is measured where it stands, not only the placement's root.
- D.15 A position is not held to less than four steps of a 32-bit float at its distance from the origin (a sky's sun at 20 km: 2.4 mm a step).

## Q - Open questions
- Q.1 Which two scenes the person meant - blocks nothing: all six are converted (D.2).
- Q.2 GS_PhantomCam components for Cinemachine virtual cameras, when the target project's `gem_names` holds the gem: priority, lens and follow / look-at targets are read already (the note has them). To be written as `GS_PhantomCameraComponent` (gem `D:/OffLocalDev/gs_play_gems/gs_phantomcam`, needs GS_Core) once a project with the gem is the target - blocks nothing here.
- Q.3 A mesh collider on a mirrored placement has no shape in O3DE: PhysX takes no mesh under a mirror, and unlike a box (D.6) a mesh cannot be written again without the mirror - it would take a mirrored copy of the collision mesh. Eight placements of the Del Lago scenes (a reception desk and a wardrobe, twice, in two scenes) and nineteen of the Tirgames club (sofas, steps, a wardrobe). Older than this plan; the per-placement collider count (D.14) is what shows it - blocks nothing.
- Q.7 A collider that sits on the object of a lower LOD level is dropped with that object (`strip_lod_groups` keeps the best level only). The NatureManufacture rocks keep their collision mesh on LOD1 or LOD3: 67 placements of the four Nature scenes have one collider shape fewer than in Unity. Older than this plan (`mem:nature_pack/plan` Q.1); shown by D.14's count, where a prefab's own rows call such an object `lod_stripped`. A dropped level's object that carries a collider could be kept without its model - blocks nothing here (the Del Lago scenes place no such prefab).
- Q.8 Three things the Alchemist House scenes show under D.14's count, all older than this plan: a mesh collider with no mesh assigned is written with the model's mesh (Unity gives it no shape; 37 placements); a mesh filter that has lost its mesh is given a model (9); a collider a scene adds onto a placed prefab is not carried (1) - blocks nothing here.
- Q.6 A component a placement switches *on* that the prefab has off: the component was never written, so there is nothing to patch. Counted in the coverage report with its reason; none of the rows left in the six scenes is one - blocks nothing.
- Q.4 Whether every entity below a switched-off one should be hidden in the Editor itself (as now), or only the one that is switched off (the Editor hides what is below it anyway, and un-hiding the parent would then show the group as Unity's checkbox does). Halves the active-state patches of a level - the person's call.
- Q.5 The lobby's level file is 145 MB (308,000 patches, written with indentation). It cooks and loads (197 s in the Editor). Writing level files without indentation would take it to about 55 MB - the person's call.

## I - Stages
- [x] I.1 The bed and its baseline - Done when: the project converts, the bed has its truth and a first report.
- [x] I.2 What a placement removes, switches off, sets and scales - Done when: a removed or switched-off collider or renderer is gone from the placement in the level, a rigid body's overridden values are carried, a placement's scale reaches the objects below its root, and an override without a counterpart in O3DE is named as such, not as unhandled.
- [x] I.3 The levels' structure - Done when: a scene's report says, per placement, whether it shows the meshes and holds the collider shapes Unity has, where every object inside it stands, and per scene whether the hierarchy and the active states are Unity's; and they are.
  - [x] I.3a switched-off and removed components, rigid body values (cycle 1)
  - [x] I.3b placement scale carried; objects inside measured (cycle 2)
  - [x] I.3c hierarchy and active-state rows (cycle 2)
  - [x] I.3d user interface objects (cycle 3)
  - [x] I.3e active state through nested prefabs (cycle 3)
  - [x] I.3f transform overrides inside, nested placements moved and scaled (cycle 3)
  - [x] I.3g exact places under a skew (cycle 3)
  - [x] I.3h float steps in the harness (cycle 3)
  - [x] I.3i overrides any number of prefabs deep; scene objects below a switched-off object (cycle 4)
- [ ] I.4 The notes and the levels - Done when: every row of the six scenes passes or is carried with a reason; the five other beds show no regression; the person has walked the levels.
  - [x] I.4a notes and tags written; the probe counts them (cycle 3)
  - [x] I.4b cycle 4: 26,076 of the six scenes' 26,131 rows pass and 31 are not measured (user interface objects); the 24 that do not pass are each named with their cause in the working doc (ran)
  - [x] I.4c the five other beds: no prefab row regressed (ran)
  - [ ] I.4d the person opens the six levels (T.5)

## T - Proofs
| ID | Proof | Stage |
|---|---|---|
| T.1 | `python parity/parity.py cycle parity/configs/dellago.json` runs to a report; copies kept in `user/Parity_DelLago/baseline_2026-11-27/` | I.1 |
| T.2 | Unit tests: `test_placement_removals`, `test_placement_scale` (equivalence), `test_active_state`, `test_scale_carry`, `test_unconverted`; `QT_QPA_PLATFORM=offscreen python tests/run_all.py` | I.2, I.3, I.4 |
| T.3 | The bed's report lists meshes and colliders per placement, objects inside, and the hierarchy, active-state and notes rows per scene | I.3 |
| T.4 | Cycle of the bed and of the five others: no regression | I.4 |
| T.5 | The person opens the six levels in the Editor | I.4 |

## Project
- Rules read: `AGENTICS_GUIDELINES.md`, `tests/README.md`, `parity/README.md`, the memories named at the top, the global CLAUDE.md. No CLAUDE.md or AGENTS.md in the repo.
  - Plain Python `assert` tests on `tests/harness.py`; section banner comments; no TODO comments; long docstrings on public surfaces.
  - Never commit or push; never write to GitHub. Claude proposes commits. Nothing is committed in the Unity project.
  - The GS framework of the Unity project (`Assets/GS_Framework`, `_Scripts`) and the GS_Play gems are read on this machine only; none of it leaves it. Script class names appear in the notes of the converted levels, which stay on this machine.
- Proof commands: `QT_QPA_PLATFORM=offscreen python tests/run_all.py`; `python parity/parity.py cycle parity/configs/<bed>.json`. Unity, the O3DE Editor and the Asset Processor must be closed. After a change to `parity/o3de/ParityProbe`: build target `ParityProbe.Editor` (the O3DE tools, never raw cmake).
- Record: `.serena/memories/production_port/record.md`
- Wipe: nothing. The plan and the working doc are kept (the person's standing answer for this repository).
