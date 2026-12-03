---
name: pack-references-plan
description: PIT plan for converting a game project against asset packs already converted into the same O3DE project - a conversion project references other conversion projects, so its own prefabs nest the packs' converted prefabs and its scenes place them with their overrides; plus multi-row selection in the stage pickers.
metadata:
  type: plan
---

Feature: `pack_references`. Working doc: `.serena/memories/pack_references/working_doc.md`. IDs: P plan, D decision, Q open question, I stage (increments I.na), T proof, F fix.

Starts from `mem:production_port/plan` (the Del Lago levels, converted there as one project holding both packs) and `mem:prefab_marking/prefab_marking_plan` (which dropped the `prefab_dirs` list from the window).

## P - Deliverable
The person asked on 2026-12-03 to convert the Del Lago Layover project itself (`D:/OffLocalDev/del-lago-layover-2026/AssetConvert/dellago.u2oproj.json`) into the O3DE project `del-lago-layover-2026`, where the Office pack (`office.u2oproj.json` -> `Assets/OfficePack`) and the Tirgames pack (`tirgames.u2oproj.json` -> `Assets/GentlemansClub`) are converted already:

    DelLago_O3DE <- DelLago_Unity
    ^- Office Pack + Tirgames Pack

The person's words: "some scenes actually require a mix of prefabs from multiple packages", and "if a project has prefabs that are composites from multiple asset packs, neither are able to process their full functionality". And: "I cannot do multi-item-highlight with prefabs ... This makes it next to impossible to manage massive prefab projects where you need to highlight huge chunks and select/deselect them."

So:
- The prefab, scene and terrain pickers take a highlight of many rows and check or uncheck them in one action.
- A conversion project names other conversion projects as references. Their converted prefabs, entity maps and materials are used where this project's own prefabs and scenes use them; nothing of theirs is converted again.
- The Del Lago project converts only its own prefabs. Its prefabs that nest pack prefabs are instances of the packs' converted prefabs, with their overrides carried. Its six Layer0 levels place the packs' converted prefabs, with every override handled as well as the single-project port does (`mem:production_port/plan`).
- Nothing regresses on the six parity beds.

For: the person, converting a game whose content is built from asset packs.

Out of scope: references across O3DE projects (D.4); a pack's model file used directly by the referencing project's own prefab (Q.3 - none in Del Lago); changing what the packs themselves convert.

## Design
Survey of the Del Lago project (2026-12-03, by script, on `D:/OffLocalDev/dellagolayover/Assets`):
- The project file marks all 886 prefabs of the Unity project: 222 Office, 263 Tirgames, 401 others (`_Data` 165, `Plugins` 111, `Feel` 43, ...).
- 28 of the project's own prefabs nest pack prefabs: 27 nest Office prefabs (4,876 nested placements), 1 nests Tirgames prefabs (384). 30 use pack materials directly (46 Office, 1 Tirgames). None uses a pack's model file directly.
- The scenes place: DelLagoLobby 13,826 Office + 4,938 Tirgames; LobbyDecoyDemoFinal 761 + 113; MedRoom 1,083 + 0; DelLagoRoof 134 + 78; DecoyBusScene and IntroScene 196 + 0 each.
- The project file's asset output is still `D:/OffLocalDev/xxxxxDelete/ConverterTest/Assets/DelLago` (left from the parity bed); its levels go to `del-lago-layover-2026/Levels`. The two pack files still name ConverterTest as their O3DE project, though their outputs are in `del-lago-layover-2026`. Hints are found from the output's own `project.json` (`_derive_asset_hint_root`), so only the output paths matter.

What the code does now (2026-12-03):
- Pickers: plain `QListWidget`s (`PrefabProcessorTab._prefab_list`, `SceneConverterTab._scene_list`, the terrain tab's list) in Qt's default single selection. "Select All" checks every row, "Clear Selection" unchecks every row. Three copies of the same handlers.
- Scene stage (`stage_runner.run_scene_converter`): a `PrefabDatabase` from `converted_prefab_dirs(project)` plus the legacy `prefab_dirs` (no window); entity maps and the asset index from this project's `outputs.asset_processor` only. A folder in `prefab_dirs` gives a prefab by file name, never its entity map.
- Asset stage, a prefab nested in a converted prefab (`prefab_writer.create_entity_recursive`): the guid is resolved inside the stage's source only (`asset_db.resolve_guid`); the instance's `Source` is where this run would write the prefab (`prefab_output_path`), whether it exists or not; the entity map comes only from prefabs converted in the same run (`_entity_map_cache`). Outside the source the instance silently becomes an empty entity, with nothing in the coverage.
- `Project.update_outputs` replaces a stage's outputs per run; only `state_index` is merged (Q.4).

A reference:
- The project file gets `reference_projects`: a list of paths to other `.u2oproj.json` files, relative to the project file's folder (absolute paths allowed). Read only - the converter never writes a referenced file.
- Loading one gives: its name, its file, its asset output root, its prefab records by source guid (`outputs_by_platform[<platform>].asset_processor.prefabs`), its material hints by guid, its asset stage's `last_run`, and what is wrong with it (missing, not converted, other source engine, output outside this O3DE project).
- Lookup order for a guid: the references in the order listed (D.3), then this project's own records.
- The asset and scene stages' input hashes take each reference's path and `last_run`: a pack converted again leaves the referencing project unsynchronized.
- The parity harness runs a bed on a copy of its project file (`--project-out user/Parity_<bed>/convert/project.u2oproj.json`); a bed that references another bed points at that bed's run copy, where its outputs are.

## D - Decisions
- D.1 The pickers keep their flat list and gain: a highlight of many rows (Qt extended selection: click, Shift-click, Ctrl-click, Ctrl+A), "Check Highlighted" and "Uncheck Highlighted", Space checking or unchecking every highlighted row, and a filter field that narrows the rows by text (a folder, `OfficeAndPoliceStation/`), with "Check All" / "Uncheck All" acting on the rows shown. "Select All" / "Clear Selection" are renamed "Check All" / "Uncheck All": the old names read as acting on the highlight. One shared list helper for the three pickers - the person's words name highlight and check/uncheck of huge chunks; a filter plus a highlight covers a folder in two actions without the rework of a folder tree (Q.6).
- D.2 (was Q.1) A reference names another conversion project file (`.u2oproj.json`) - the person, 2026-12-03: "Yes let's point to the conversion project files." A placement's overrides need the placed prefab's entity map, which lives only in the file of the project that converted it.
- D.3 (was Q.2) What a reference converts takes the place of this project's duplicate - the person, 2026-12-03: "we want everything that is 1:1 from a given project to succeed duplicates." A guid a reference provides is always resolved to the reference. A prefab marked here that a reference provides is not converted here: the run skips it with a log line naming the reference, and its picker row says which reference provides it. The prefab section gets "Uncheck Provided by References", which unchecks every mark a reference provides (the person: "a 'Deselect Provided By Reference Project' type functionality. That will toggle off duplicate assets already provided by a referenced project").
- D.6 (was Q.3) A material a reference converted is used from the reference by this project's prefabs and scenes; nothing is written for it in this project's output - D.3's rule applied to assets ("toggle off duplicate assets already provided"). Claude's reading of the person's words; a pack's model file used directly stays out of scope.
- D.7 (was Q.4) A run keeps what earlier runs converted: the records of prefabs no longer marked stay in the project file, flagged as not marked, with their output location and when they were converted, as long as their file is on disk. Their files stay until the person deletes them on purpose (I.7) - the person, 2026-12-03: "a maintenance tab or functionality to either leave the processed files as is, or delete them intentionally. Moving non-targeted prefabs from the list, but also maintaining the knowledge of them having been processed in the past and their location and info." A reference then keeps every prefab its project ever converted and still holds.
- D.8 (was Q.8) A texture a reference copied, or an image it made from one of a texture's channels, is named from the reference's output by a material of this project that no reference converted, by its path from that material; it is not copied again. A cutout or blended material does not write opacity settings beside a reference's texture (a reference is never written); a warning says so when the reference has none - the person, 2026-12-03: "Yes complete all the rest of the 'reference' driven functionality".
- D.4 A reference must convert into the same O3DE project: a reference whose asset output is not below this project's `project.json` is refused with a message - a nested instance's `Source` and every hint are paths within one O3DE project.
- D.5 References are not followed further: a pack that references another pack does not hand it on. The referencing project lists every pack it uses directly - what a pack's prefab nests is inside its converted prefab already; only direct use needs a lookup.

## Q - Open questions
- Q.1 - Q.4 resolved into D.2, D.3, D.6, D.7 (2026-12-03).
- Q.7 Deleting a kept prefab's outputs on purpose: the prefab file only, or also the materials, meshes and textures no marked or kept prefab uses any more (found through the state index)? Recommended: the second, listed before anything is deleted - blocks I.7.
- Q.8 resolved into D.8 (2026-12-03).
- Q.9 `_Art/Environment/Full Apartment.blend`: Unity imports `.blend` files through Blender; O3DE reads no `.blend`. The converter copies it and writes 31 model hints (`...-<object>.fbx.azmodel`) that no product will answer. Older than this plan; export it to FBX (by hand, or a headless Blender step like `tools/bake_fbx_transforms.py`)? - blocks nothing here.
- Q.6 A folder tree for the pickers (checking a folder checks everything below it) instead of D.1's filter - the person's call after T.1; blocks nothing.

## I - Stages
- [x] I.1 Picker selection - Done when: in the prefab, scene and terrain pickers the person highlights many rows and checks or unchecks them in one action; the filter narrows the rows; Check All / Uncheck All act on the rows shown; the marks are saved as before.
  - [x] I.1a `MarkList` in the three pickers (verified 2026-12-03: "Group highlight and the on and off toggles work.")
- [x] I.2 References in the project - Done when: the Del Lago project file names the Office and Tirgames projects; the window lists them with name, prefab count, last run and any problem, and adds or removes one; `converter_cli.py describe` lists them; pre-flight flags a missing, unconverted, foreign or out-of-project reference; a reference converted again leaves the project unsynchronized; the prefab picker says which reference provides a row, "Uncheck Provided by References" unchecks those marks, and the asset stage skips a marked prefab a reference provides (D.3).
  - [x] I.2a `project_references`, the project file's list, the header's list, the picker's provided rows and button, the skip, pre-flight, `describe`, the input hash (verified 2026-12-03: "All 3 things are present and working.")
- [ ] I.3 Scene stage through references - Done when: a scene's placement of a prefab converted only by a reference is an instance of the reference's converted prefab, with the placement's overrides patched through the reference's entity map, and a material override naming a pack material finds the reference's hint.
  - [ ] I.3a `run_scene_converter(references=...)`: the references' prefabs by guid with their entity maps, their materials and meshes in the asset index; the scene tab and the command line pass them (built, tests ran, a dry run of DecoyBusScene ran; the person to verify)
- [ ] I.4 Asset stage through references - Done when: a prefab of this project that nests a reference's prefab writes an instance of the reference's converted prefab, its nested record is filled from the reference's entity map and its overrides are patched; a nested prefab found nowhere is named in the coverage instead of silently becoming an empty entity.
  - [ ] I.4a `prefab_writer.nested_prefab_target` (a reference's converted prefab first, then this project's own if its file exists), `note_missing_nested_prefab` (an empty entity with a note, the coverage's missing prefabs, a warning), `entity_map_by_guid` through references; the worker takes `references` (built, tests ran, the Del Lago run ran; the person to verify)
- [ ] I.5 Pack materials used where they are - Done when: a material of a reference used by this project's own prefab is written nowhere in this project's output and the prefab names the reference's hint (D.6).
  - [ ] I.5a `_process_material` returns a reference's hint (`project_references.provided_materials`) (built with I.4a, tests ran, the Del Lago run ran; the person to verify)
  - [ ] I.5b a texture a reference copied, or a channel image it made, is named from the reference's output (D.8) (built, tests ran, the Del Lago run ran; the person to verify)
- [ ] I.6 Del Lago through references - Done when: the Del Lago project converts with only its own prefabs marked; its levels hold the Office and Tirgames placements as instances of `Assets/OfficePack` and `Assets/GentlemansClub`; a parity bed set up the same way passes what the single-project Del Lago bed passes; the five other beds show no regression; the person opens the levels in `del-lago-layover-2026`.
- [ ] I.7 Records kept, outputs maintained - Done when: a run keeps the records of prefabs no longer marked while their files exist (D.7), and the scene stage and referencing projects still find them; a maintenance surface lists them with output location and when they were converted, and on the person's word deletes their outputs (per Q.7) or forgets them. May be worked before I.6: a smaller re-run of a pack is what it guards against.
  - [ ] I.7a `stage_runner.keep_earlier_records` in `store_run`: an earlier run's prefab record stays, `"kept": true`, while its file is on disk; the prefab tab's last-run details count and mark them (built, tests ran; the person to verify)
  - [ ] I.7b the maintenance surface: list kept prefabs with location and date, delete their outputs or forget them on the person's word (Q.7 open)

## T - Proofs
| ID | Proof | Stage |
|---|---|---|
| T.1 | `tests/ui/test_mark_list.py`: extended selection, check and uncheck highlighted, Space on a highlight, filter, Check All / Uncheck All on the rows shown, marks saved; `QT_QPA_PLATFORM=offscreen python tests/run_all.py`. The person, on the Del Lago project: unchecks every `OfficeAndPoliceStation/` and `TirgamesAssets/` row, a folder at a time | I.1 |
| T.2 | `tests/unit/test_project_references.py`, `tests/ui/test_reference_projects.py`: relative and absolute paths, a guid resolved to its reference, refusal outside the O3DE project, not-converted warning, input hash moves when a reference reruns, a marked prefab a reference provides is skipped; a ui test of the references section and of "Uncheck Provided by References"; `converter_cli.py describe` on the Del Lago file lists both packs with 222 and 263 prefabs (ran). The person: adds the two packs to the Del Lago project and unchecks what they provide | I.2 |
| T.3 | `tests/integration/test_reference_scene.py`: a scene placing a prefab converted only by a reference project, with a transform, a material and a removed-collider override: the level's instance points into the reference's output and holds the patches | I.3 |
| T.4 | `tests/integration/test_reference_nested.py`: a prefab nesting a reference's prefab, with overrides: the instance's `Source`, the nested record and the patches; a nested prefab found nowhere is in the coverage | I.4 |
| T.5 | `tests/integration/test_reference_materials.py`: a prefab using a reference's material: its hint, nothing written in the project's own output | I.5 |
| T.7 | `tests/integration/test_kept_records.py`: a second run with a smaller mark keeps the first run's records flagged as not marked, drops one whose file is gone; the maintenance surface deletes only what Q.7 settles. The person deletes one kept prefab's outputs on purpose | I.7 |
| T.6 | `python parity/parity.py cycle` on a bed that references the Office and Tirgames beds: the rows the single-project Del Lago bed passes, pass; the five other beds: no regression. The person opens the six levels in `del-lago-layover-2026` | I.6 |

## Project
- Rules read: `AGENTICS_GUIDELINES.md` (sections 7-10), `tests/README.md`, the memories named at the top, the global CLAUDE.md. No CLAUDE.md or AGENTS.md in the repo.
  - Plain Python `assert` tests on `tests/harness.py` (unit / integration / ui layers); section banner comments; long docstrings on public surfaces; no TODO comments; the conversion vocabulary (stage, scope, mark, override, ...).
  - Never commit or push; never write to GitHub (origin is GitHub: the plan is local). Claude proposes commits.
  - The GS framework of the Unity project and the GS_Play gems are read on this machine only.
- Proof commands: `QT_QPA_PLATFORM=offscreen python tests/run_all.py`; `python tests/<layer>/test_<name>.py`; `python converter_cli.py describe|run <project>`; `python parity/parity.py cycle parity/configs/<bed>.json` (Unity, the O3DE Editor and the Asset Processor closed). UI changes: the person smoke-launches `python main_app.py`.
- Record: `.serena/memories/pack_references/record.md`
- Wipe: nothing. The plan and the working doc are kept (the person's standing answer for this repository).
