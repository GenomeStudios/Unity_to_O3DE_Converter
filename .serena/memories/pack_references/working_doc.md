---
name: pack-references-working-doc
description: Working doc of the pack_references plan - the journey of references between conversion projects and multi-row picker selection, newest entry first.
metadata:
  type: working_doc
---

# Pack references - working doc

Plan: `.serena/memories/pack_references/plan.md` (`mem:pack_references/plan`).

IDs: P plan, D decision, Q open question, I stage (increments I.na), T proof, F fix.

## Log (newest first)

### 2026-12-03 - I.3a: the scene stage through references (built; tests ran; dry run ran)
- I.2 verified by the person ("All 3 things are present and working."); I.2a and I.2 ticked.
- `stage_runner.run_scene_converter(references=...)`: after this project's own records, each usable reference's prefabs whose converted file is on disk go into the `PrefabDatabase` by guid (`add_converted_prefab`, so a reference's prefab takes a duplicate's place) and their records into `entity_maps_by_path` (not by stem: two packs share file names); a record whose file is gone is counted and logged. The asset index takes the references' materials, meshes and prefab sources over the project's own, the first listed reference winning. The log names each reference and "Prefabs from references: N".
- Callers: `SceneConverterTab._do_multi_conversion` and `converter_cli._run_stage_2` pass `load_references(project)`. The scene tab's inventory line adds "Plus N prefab(s) from reference projects."
- Nested pack prefabs inside a placed reference prefab need nothing more: `_entity_map_by_guid` goes through the same database, and the reference's records carry their own `nested` facts.
- Proof: `tests/integration/test_reference_scene.py` 3/3 (a placement of a pack prefab, moved, given another pack material, its collider removed: the instance's `Source` is the pack's file, the patches are a translate, the material by the pack's hint `assets/office/materials/Red.azmaterial`, the box shape, its collider and the static body removed; nothing written into the game's output; without the reference the placement is missing). `tests/run_all.py` 73/73 modules (ran).
- Dry run on real data (ran): a scratch copy of the Del Lago file with both packs referenced, outputs in the scratchpad, DecoyBusScene only: 485 prefabs from references; 206 placements, 196 resolved, all 196 instances `Assets/OfficePack/...`, 1,008 patches, no "No entity-map sidecar" warning; the 9 missing are the project's own (8 `_Data`, 1 `Plugins`), not converted yet. 50 s.

### 2026-12-03 - I.2a: references in the project (built; tests ran)
- `project_references.py` (new): `ReferenceProject` (name, asset output, prefab records by guid, material hints, meshes, last run, problem, note), `load_reference(s)` (a relative path resolves against the project file's folder; problems: unsaved project with a relative path, file missing, the project itself, unreadable, another source engine, no asset output, output in no O3DE project or in another one than `o3de_project_of(project)` (D.4); note: converted nothing yet), `provided_prefabs` (first listed wins), `meta_guid`, `listed_path_for`, `absolute_reference_paths`, `reference_fingerprint`. A referenced file is parsed once per change on disk (cache keyed by mtime and size).
- `project_manager.py`: `Project.reference_projects` (list of paths), in `to_json` / `from_json`, `set_reference_projects`.
- `stage_runner.py`: `run_asset_processor(references=...)` logs each reference and skips a marked prefab a reference provides ("skipped X: provided by 'Office'"); status `prefabs_provided`; `input_hash_for` takes `reference_fingerprint` for the asset and scene stages, only for a project that has references (every other hash unchanged).
- `converter_cli.py`: `describe` lists the references; stage 1 passes them; `--project-out` writes the copy's references absolute.
- `preflight.py`: `check_references` (category "Reference Projects": red problem, yellow note, green usable; nothing without references).
- `main_app.py`: the header's Edit form has "Reference Projects" (list, Add..., Remove; a problem in red, a note in yellow; `commit_metadata` refreshes the tabs). The prefab picker shows a provided prefab grey with "<- <reference name>" and a tooltip; "Uncheck Provided by References" unchecks those marks (`MarkList.check_keys`); `MarkRow.muted`.
- Not yet: the asset stage's nested instances and the scene stage still resolve pack prefabs the old way (I.3, I.4) - a run now would point the composites' nested Office prefabs at `DelLago_Legacy/OfficeAndPoliceStation/...`, which is not written.
- Proof: `tests/unit/test_project_references.py` 9/9, `tests/ui/test_reference_projects.py` 3/3, `tests/run_all.py` 72/72 modules (ran). `describe` on a scratch copy of the Del Lago file with both packs and a missing file listed: Office 222 prefabs / 49 materials, Tirgames 263 / 131, both usable; the missing one named (ran). The person's 89 marks are all the project's own (`_Data` 86, `_Art` 2, `_Scenes` 1): none is provided.

### 2026-12-03 - I.1 verified; Q.1 - Q.4 answered
- The person: "Group highlight and the on and off toggles work." I.1a and I.1 ticked.
- Answers: references are conversion project files (D.2); what a reference converts takes the place of duplicates, with an "Uncheck Provided by References" action in the prefab section (D.3); read onto materials (D.6); earlier runs' records kept and their outputs deleted only on purpose, from a maintenance surface (D.7, new stage I.7, open Q.7 on shared assets).
- The person moved the Del Lago asset output to `D:/OffLocalDev/del-lago-layover-2026/Assets/DelLago_Legacy` and marks 89 prefabs; nothing processed yet, waiting on references.
- Starting I.2.

### 2026-12-03 - I.1a: MarkList in the three pickers (built; tests ran)
- `main_app.py`: new section MARK LIST - `MarkRow` (key, text, tooltip, warning) and `MarkList` (filter field, a list in extended selection, Check Highlighted / Uncheck Highlighted / Check All / Uncheck All; Space on the list checks or unchecks the whole highlight; the filter keeps rows holding every word typed, key searched as well as text; Check All / Uncheck All act on the rows shown and read "... Shown" while a filter is typed; `marks_changed` fires once per action that changes a mark, never from `set_rows`). `_mark_list_section` lays it out with the tab's own buttons below.
- The prefab, scene and terrain tabs use it (`_prefab_marks`, `_scene_marks`, `_terrain_marks`); their per-tab check handlers and Select All / Clear Selection are gone (Refresh from Scope, Clear Missing and Scan for Terrains stay). `_managed_list_section` and `_list_action_block` had no other user and are removed. The prefab list's height is now 220-360 px (was 140-220).
- A row's own check box still toggles that row alone: a mouse press on it resets the highlight before the check changes, so a click cannot act on the highlight.
- Proof: `tests/ui/test_mark_list.py` 9/9; `QT_QPA_PLATFORM=offscreen python tests/run_all.py` 70/70 modules (ran). An offscreen render of the prefab tab on the Del Lago scope (886 rows) checked the layout; the filter field now takes the row's spare width.

### 2026-12-03 - Plan opened
- The person reported two problems while preparing `D:/OffLocalDev/del-lago-layover-2026/AssetConvert/dellago.u2oproj.json`: the prefab picker takes no highlight of many rows, and a project cannot use packs converted by other projects.
- Surveyed the Del Lago project and the code (numbers in the plan's Design). Open: Q.1, Q.2 (block I.2), Q.3 (blocks I.5), Q.4, Q.6 (block nothing).
- Starting I.1 (unblocked).
