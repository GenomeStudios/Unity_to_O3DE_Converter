---
name: multi-collider-plan
description: PIT plan for writing every Unity collider as a PhysX collider component on one entity (Primitive Collider for box, sphere, capsule; Mesh Collider for mesh), never a collider entity, and converting the Del Lago bed again to cut its entity count. Engine-source-verified.
metadata:
  type: plan
---

Feature: `multi_collider`. Working doc: `.serena/memories/multi_collider/working_doc.md`. IDs: P plan, D decision, Q open question, I stage (increments I.na), T proof, F fix.

Starts from `mem:production_port/plan` (the Del Lago bed; D.3 to D.9: removals, switches, placement scale, active state), `mem:physx_mesh_collider/physx_mesh_collider_plan` (one pxmesh per sub-mesh) and `mem:collision_processor/collision_processor_plan` (layer and group stamping). Brief: GitLab `gs/del-lago-layover/del-lago-layover-2026` work item 13, the person's PhysX evaluation of 2026-12-09 (read only; nothing is written there).

## P - Deliverable
The person asked on 2026-12-10: "We need to completely stop using shape colliders and instead use primitive and mesh colliders, that allows us to use many primitives in one entity", "make it utilize the multi collider and completely stop using multi-entity options", then "re-process the del lago layover conversion to drastically remove the number of entities in place."

So:
- Every Unity collider is written as a component: a box, a sphere or a capsule as a PhysX Primitive Collider (`EditorColliderComponent`), a mesh collider as a PhysX Mesh Collider (`EditorMeshColliderComponent`). One entity holds as many as its object has, beside one rigid body.
- No stage writes an entity for a collider: not the prefab stage, not the scene stage, not a placement's patches. No PhysX Shape Collider and no LmbrCentral shape is written for a collider.
- Colliders stand where Unity's do: the collider rows pass as before on all six beds.
- The Del Lago bed is converted again. Its levels hold far fewer entities (the lobby had 88,804 at cycle 4; the brief counts 28,169 collider-only leaves of 88,680), and no row regresses on the six beds.

For: the person. The bed reports, the entity counts and the levels are the evidence.

Out of scope:
- A mesh collider on a mirrored object (`mem:production_port/plan` Q.3): PhysX takes no convex mesh under a mirror. Unchanged.
- Unity GameObjects that hold only colliders: they are Unity's objects and stay entities (D.6).
- Child colliders of a dynamic rigid body (Unity's compound colliders): written as today, a static body per object.
- What gameplay does with a hit or a trigger (production_port P: a pure asset and object translator).

## Design

### What the engine allows
Source: o3de `0e3bc3e558` (`D:/OffLocalDev/o3de_sourcedev`, the commit of the brief), `Gems/PhysX/Core/Code/Source`; PhysX 5.1.1 headers of the 3rdParty package.
- `EditorColliderComponent` and `EditorMeshColliderComponent` declare no incompatible service: any number per entity. The entity's rigid body gathers every collider component into one actor (`StaticRigidBodyComponent.cpp:79`, `RigidBodyComponent.cpp:337`).
- Primitive Collider as the engine's own test levels serialize it (`AutomatedTesting/Levels/**`, `EditorColliderComponent::Reflect`):
  ```
  {"$type": "EditorColliderComponent", "Id": <n>,
   "ColliderConfiguration": {"Position": [x, y, z], "Rotation": [x, y, z, w], "Trigger": true,
       "MaterialSlots": {"Slots": [{"Name": "Entire object"}]},
       "CollisionLayer": {"Index": <i>}, "CollisionGroupId": {"GroupId": "<uuid>"}},
   "ShapeConfiguration": {"ShapeType": 1, "Box": {"Configuration": [dx, dy, dz]}},
   "DebugDrawSettings": {"LocallyEnabled": false}}
  ```
  `ShapeType` is an integer: 0 sphere (`"Sphere": {"Radius": r}`), 1 box, 2 capsule (`"Capsule": {"Height": h, "Radius": r}`, standing along the collider's own Z). A field left out keeps the engine default.
- Scale. The entity's world uniform scale scales the shape and its offset exactly. On an entity with a scale by axis (`EditorNonUniformScaleComponent`) the engine replaces the primitive by a convex mesh of its points, with the scale as mesh scale (`Utils::CreateConvexFromPrimitive`): a box comes out exact, a sphere or a capsule as a stretched hull where Unity keeps them round, and under a mirror there is no shape at all (`PxMeshScale::isValidForConvexMesh` refuses a negative scale; a triangle mesh takes one). For export (`EditorInfoRemover`: initialized, not activated) that path reads the serialized `HasNonUniformScale` and shape `Scale`.
- In the Editor each collider component builds a static body of its own (`CreateStaticEditorCollider`); the probe enumerates every body of an entity already.

### Where a collider goes: its host
- On its object's entity, unless that entity carries a scale by axis: then on the nearest entity above that carries none. Under a placement that stretches or mirrors its prefab that is the placement's container (the converter writes no scale by axis on a container: `instance_scale_patches`). In a prefab as written it is an object above, the prefab's root entity, or the prefab's container.
- Unity's own rule for a scaled collider is worked into the primitive, as `own_entity_placement` does today: a box's sides by the magnitude of the scale, a sphere's radius by the largest, a capsule's height by the scale along it and its radius by the larger across. The offset and the turn come through the entities between, each a move, a turn and a uniform scale (the engine hands no scale by axis down). A model's own stretch (`mesh_stretch`) is not the object's and is left out.
- A collider is not lifted past a switched-off entity, nor away from a dynamic rigid body: then it stays on its object's entity (D.4, D.5).
- One `EditorStaticRigidBodyComponent` per host that holds a collider and no dynamic body.
- A prefab's container that hosts colliders is kept in the game (`IsEditorOnly` false): it is editor-only by default, and the game leaves an editor-only entity out with its components (F.2).
- One component key per Unity collider, unique on any host (from the collider's file id).
- The target project must read FBX root transforms (`/O3DE/Preferences/SceneAPI/AssImpReadRootTransform`, O3DE's template `Registry/assimp_settings.setreg`): the meshes' import rules were measured with it, and without it a Z-up FBX comes out turned half a turn. Stage 1 warns when the project above its output does not (F.5).

### What the entity map keeps
`collider_owners` gives each Unity collider its host and its component key (was: entity, own, components), and each host its static body. A placement's removals and switches (production_port D.3, D.4) become component patches only. A placement that stretches or mirrors moves components onto its container and back, never entities.

### The harness
A Unity collider's shape is looked for on its object's entity, the entities above it and its placement's container; Unity's colliders are paired with the shapes found by geometry, not by the order of the components. A placement's count of collider shapes takes its container in.

## D - Decisions
- D.1 A box, sphere or capsule is a PhysX Primitive Collider, a mesh collider a PhysX Mesh Collider; several on one entity; one rigid body per entity. No PhysX Shape Collider, no LmbrCentral shape, no entity made for a collider, in any stage - the person, 2026-12-10.
- D.2 A collider whose object's entity carries a scale by axis goes on the nearest entity above that carries none (for a stretched or mirrored placement: its container), its shape worked out to Unity's. - The person ruled out entities made for colliders. On the scaled entity itself PhysX gives a mirrored object no collision at all (the lobby: 2,953 mirrored placements) and a stretched sphere or capsule another shape than Unity's. The cost: such a collider sits on another entity than its object, so a hit names that entity.
- D.3 A capsule lying along Unity's X or Z is turned by the collider's own rotation. - The Primitive Collider has one; today such a capsule gets an entity (4,843 in the lobby).
- D.4 A collider is not lifted past a switched-off entity: an object that starts switched off keeps its colliders on its own entity. - A group that is switched off must not collide; in the lobby none of the 12,109 collider entities that placements add today is switched off.
- D.5 An object with a dynamic rigid body keeps its colliders on its own entity, whatever its scale. - They are the body's shapes.
- D.6 A Unity GameObject that holds only colliders stays an entity. - It is Unity's object: hierarchy, active state, overrides and notes are kept per object (production_port D.8, D.10, D.14). Only the converter's own collider entities go.
- D.7 Triggers go like any collider: the trigger flag is per collider component. - Unity's trigger sits on its object too.
- D.8 Nothing depends on the collider entities. - They are the converter's own (`<object>_Collider_<n>`); Unity never had them, and no gameplay is ported.
- D.9 Debug draw stays off on every collider component (`DebugDrawSettings.LocallyEnabled: false`). - The engine's default is on (the brief, point 3).
- D.10 The harness changes first, proven on the cycle-4 records of the Del Lago bed before any converter change. - Shapes on one entity come in an order the components do not fix, and a host above the object is a new place to look; the pairing has to stand before the converter moves anything.
- D.11 An entity map of an older run keeps working for removals and switches (an entity of its own is removed whole), but a placement's scale does not touch its colliders and says to convert that pack again. - The old form is not written any more; a referenced pack converted before this change is the only one that still has it.
- D.12 Under a placement the hosting follows the placement's own active states (its `m_IsActive` switches worked into the prefab's structure); a nested prefab's inside follows its own file's. - D.4 applied to what the level shows: an object the placement switches off must not collide from the container, one it switches on must not keep a collider PhysX refuses. Resolves Q.1 (Claude, 2026-12-10, on the person's go-ahead to carry the work through).
- D.13 No EditorBench run: the probe's entity count per level, before and after, and the level files are the evidence. - The person asked to see the working project carry fewer entities; EditorBench is theirs to run on the result. Resolves Q.2.

## Q - Open questions
- Q.1 Resolved into D.12.
- Q.2 Resolved into D.13.

## I - Stages
- [x] I.1 The harness finds a collider's shape on its host - Done when: shapes are paired with Unity's colliders by geometry over the object's entity, the entities above it and its placement's container; a placement's count takes the container in; `compare` on the cycle-4 records of the Del Lago bed gives no row that passed a failure.
  - [x] I.1a pairing by where the shapes stand, over the object's entity, its old collider entities and every entity above it up to the container (ran: T.1)
- [ ] I.2 Collider components in the prefab and scene stages - Done when: every collider of a converted prefab or level is a Primitive or Mesh Collider component on its host (D.1 to D.7); no collider entity is written; the entity map records host and key; removed and switched-off colliders are component patches; the office bed passes its collider rows with fewer entities.
  - [ ] I.2a `colliders.py` replaces the four shape-collider processors; hosts, static bodies, entity map, removal patches; tests rewritten (ran: suite 75/75)
- [ ] I.3 Placements that stretch, mirror or move what they place - Done when: `placement_scale` moves the colliders of objects that gain or lose a scale by axis between their entity and their host, with the static bodies; a nested placement's container hosts its own prefab's; a prefab written for scale S equals the prefab written plain and patched by a placement that sets S; the Tirgames and Del Lago cycles pass their collider rows as at cycle 4 or better.
  - [ ] I.3a `placement_scale.collider_layout` and component patches; the placement's switches (D.12); equivalence tests (ran: 19/19)
- [ ] I.4 The beds converted again - Done when: the six beds are cycled with no regression; each level's entity count is reported before and after; the person opens the six Del Lago levels.
  - [ ] I.4a the chain: six beds converted, cooked (0 failed jobs), probed and compared; Del Lago's six levels 104,908 to 72,864 entities, the collider shapes unchanged; no regression (ran: T.3, T.4, T.5 but the person's look)
  - [ ] I.4b F.4, a removed collider not moved first; F.2, a hosting container kept in the game (ran: suite 75/75)
  - [ ] I.4c the game project `D:/OffLocalDev/del-lago-layover-2026` converted again from its own `AssetConvert` files (office, tirgames writing their records back, then dellago), the person's go-ahead without a backup; its nine levels 116,817 to 82,866 entities, the collider shapes unchanged, no collider entity (ran); its models stand right only with I.4d
  - [ ] I.4d F.5 the game project reads FBX root transforms (O3DE's template `Registry/assimp_settings.setreg`, the person's go-ahead), its 521 models reprocessed; every office mesh's processed positions and normals byte-identical to ConverterTest's; Stage 1 warns for a target project that does not (`targets/o3de/import_settings.py`) (ran: tests 7/7, suite 76/76)
  - [ ] I.4e F.6 ConverterTest's office files, moved into the game project by the person's drag, moved back (687 files) and processed (458 jobs, 0 failed); the office levels of both projects resolve every nested prefab (ran)

## T - Proofs
| ID | Proof | Stage |
|---|---|---|
| T.1 | Unit tests of the pairing (`tests/unit/test_parity_compare.py`); `python parity/parity.py compare parity/configs/dellago.json` on the cycle-4 records: no row that passed fails | I.1 |
| T.2 | Unit tests: the component per shape (ShapeType 0/1/2, offset, a lying capsule's turn, trigger, layer and group), a desk's boxes on one entity with one static body, the host of a stretched and of a mirrored object, a switched-off object, a dynamic body, the removal patches; `QT_QPA_PLATFORM=offscreen python tests/run_all.py` | I.2 |
| T.3 | `python parity/parity.py cycle parity/configs/office.json`: collider rows pass, no regression, fewer entities | I.2 |
| T.4 | Unit tests: placement equivalence under stretch and mirror (`tests/unit/test_placement_scale.py`), nested containers, static bodies moved; cycles of `tirgames` and `dellago`: collider rows as at cycle 4 or better | I.3 |
| T.5 | The six beds cycled in one unattended chain; entity counts per level before and after; the person opens the six Del Lago levels | I.4 |

## Project
- Rules read: `AGENTICS_GUIDELINES.md`, `tests/README.md`, `parity/README.md`, the memories named at the top, `mem:parity_harness/environment`, the global CLAUDE.md. No CLAUDE.md or AGENTS.md in the repo.
  - Plain Python `assert` tests on `tests/harness.py`; section banner comments; no TODO comments; long docstrings on public surfaces; the simplest legible code, sections ordered and titled (the person's global rule).
  - Never commit or push; never write to GitHub or to the GitLab brief. Claude proposes commits; the person commits.
- Proof commands: `QT_QPA_PLATFORM=offscreen python tests/run_all.py`; `python parity/parity.py cycle|compare parity/configs/<bed>.json` (Unity, the O3DE Editor and the Asset Processor closed; long chains unattended, per the dev-environment memory). After a change to `parity/o3de/ParityProbe`: build target `ParityProbe.Editor` with the O3DE tools.
- Record: `.serena/memories/multi_collider/record.md`
- Wipe: nothing. The plan and the working doc are kept (the person's standing answer for this repository).
