# A target O3DE project must read FBX root transforms

The converter's mesh import rules (`targets/o3de/assetinfo_writer.py`, `_RAW_FROM_PIPELINE`, measured on the Office pack in ConverterTest) assume the target project sets

    /O3DE/Preferences/SceneAPI/AssImpReadRootTransform = true

O3DE's project templates set it in `Registry/assimp_settings.setreg`; the engine default is false (`Code/Tools/SceneAPI/SDKWrapper/AssImpSceneWrapper.cpp`), kept for older projects.

- With it false, `SceneSystem::Set` (SceneBuilder/SceneSystem.cpp) takes the legacy path: a Z-up FBX (3ds Max: UpAxis 2, FrontAxis 1, FrontAxisSign -1) gets no turn at all, where the rules expect a half turn about Z. Every mesh from such a file comes out turned 180 degrees about the vertical through its rule's origin, so it looks turned around and moved. Y-up files with FrontAxisSign +1 import the same either way. OBJ and glTF files differ too (no UpAxis metadata).
- Seen 2026-12-10 in the game project `D:/OffLocalDev/del-lago-layover-2026` (made 2026-01-27 without the file): couches and desks of the OfficePack (108 of 168 props and 3 of 51 building meshes are Z-up) were wrong while the same files were right in ConverterTest; GentlemansClub (all 256 Y-up) was right. Fixed by copying the template file in and reprocessing the models.
- The setting is not part of the scene builder's job fingerprint: after changing it, the Asset Processor must be told to reprocess the models. `AssetProcessorBatch.exe --project-path=<project> --reprocessFileList=<txt>` (one absolute source path or folder per line), or "Reprocess Source Asset" in the AP window.
- The converter warns at the start of Stage 1 when the O3DE project above the asset output does not set it: `targets/o3de/import_settings.py` (`reads_root_transform`, `root_transform_warning`), called from `stage_runner.run_asset_processor`; the warning also lands in the run's coverage warnings. Tests: `tests/unit/test_import_settings.py`.
- The check looks at the project the stage writes into (from the output path), not at `o3de_project_root`, which can be stale: the game project's `AssetConvert/office.u2oproj.json` and `tirgames.u2oproj.json` name ConverterTest there while their stage outputs go into the game project.
