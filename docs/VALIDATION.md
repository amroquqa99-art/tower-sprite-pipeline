# Publication validation

The 30 November 2026 publication was exercised on Windows. The gallery and planner run locally. No FAL request or recharge was made for these checks.

| Check | Result |
| --- | --- |
| Selected Python regression suite, 33 modules | 749 tests, 723 passed, 26 skipped, zero failures or errors |
| Two Node transport suites | 162 tests, 161 passed, one skipped, zero failures |
| Gallery | Four approved native GIFs matched the selected deliveries. All 32 native sheet cells matched the individual lossless PNGs. Rebuilt game previews preserved the sampled RGBA pixels, transparency, per-frame durations and loop settings. |
| CLI planning | A qualified lateral run, a standalone attack, a rear walk, a three-quarter view, a walk–turn–attack chain and an explicit 6 × 80 ms override were exercised. A frontal run returned `NEEDS_INPUT`. |
| Local GIF import | An independently authored fixture exercised `ingest`, `prepare` and `render`. The eight imported frames preserved the original 920 ms timeline. Four selected frames exported at 100 ms each and remained pending visual review. |
| Package | Source and gallery hashes, relative documentation links, Python and Node syntax, skill frontmatter, gallery rebuild and a 56-test Python smoke suite were checked against a clean Git tree. |

The 56 smoke tests overlap the 749 selected tests. The Node suites use simulated transports. The publication harness kept provider credentials out of the test environments and used an outbound network guard. PyYAML was installed separately for the skill frontmatter validator.

## Reproduce the gallery and smoke tests

Use Python 3.12 and the pinned Pillow version from [INSTALL.md](INSTALL.md). The following commands assume a shell at the repository root with that environment active. In PowerShell set the module path first.

```powershell
$env:PYTHONPATH = (Resolve-Path scripts).Path
python -B examples/build.py --check
python -B -m unittest test_generic_sprite_contract test_view_profiles test_sprite_sequence
python -B scripts/generic_sprite_workflow.py plan --request "correr de manera salvaje hacia la derecha" --frames 6 --frame-ms 80
node --test scripts/test_fal_sheet_transport.mjs scripts/test_fal_sheet_task_transport.mjs
```

The gallery check reopens the actual files. To extract the PNGs and regenerate the GIF previews, use `python -B examples/build.py --output rebuilt-gallery` with new output directories. [Inputs and expected results](../examples/README.md)

## Reproduce the selected Python suite

The larger run used Python 3.12.14 from the Codex primary Windows runtime, its bundled Pillow 13.0.0, Node 24.22.1 and FFmpeg 7.1. The separate local gallery and 56-test smoke checks also passed in a venv with the repository's Pillow 12.3.0 pin. The experimental Seedream raster tests bind to the primary interpreter and decoder. Set `$pythonExe` to that interpreter to reproduce the full selection. Set `TOWER_SPRITE_FFMPEG_EXE`, `TOWER_SPRITE_NODE_EXE` and `TOWER_SPRITE_NODE` to the actual local executables when needed.

```powershell
$env:PYTHONPATH = (Resolve-Path scripts).Path
$env:TOWER_SPRITE_PYTHON = $pythonExe
$modules = @(
    'test_action_video_workflow', 'test_directional_workflow', 'test_endpoint_cycle_contract',
    'test_generic_sprite_contract', 'test_generic_sprite_images', 'test_local_animation_import',
    'test_local_rigid_edit_review', 'test_managed_quote_markdown', 'test_native_alignment',
    'test_native_arm_motion', 'test_native_articulated_review', 'test_native_articulation',
    'test_native_components', 'test_native_exports', 'test_native_geometry',
    'test_native_motion', 'test_native_sheet_images', 'test_opaque_sheet_review',
    'test_sheet_gif', 'test_sheet_images', 'test_sheet_review',
    'test_sheet_task_workflow', 'test_sheet_video', 'test_sheet_workflow',
    'test_sprite_action_profiles', 'test_sprite_alignment', 'test_sprite_alignment_workflow',
    'test_sprite_sequence', 'test_sprite_task_bridge', 'test_sprite_task_ledger',
    'test_sprite_view_ledger', 'test_video_grounding', 'test_view_profiles'
)
& $pythonExe -B -m unittest -v @modules
```

## Coverage boundaries

The 26 Python skips cover 21 cases that need archived provider schemas or a recorded response, two private wolf scale-drift fixtures, two Windows symlink cases and one private historical ledger replay. The Node skip needs a recorded provider response. Optional fixture variables used by those tests include `TOWER_SPRITE_ENDPOINT_SCHEMA_DIR`, `TOWER_SPRITE_NO_MEDIA_FIXTURE`, `TOWER_SPRITE_WOLF_SCALE_FIXTURE` and `TOWER_SPRITE_PRIVATE_HISTORY_DIR`.

Unrestricted discovery in the ordinary venv also reaches older transport, reconstruction and evidence-replay tests. A diagnostic run reproduced requirements for the pinned decoder, an explicit `TOWER_SPRITE_PYTHON_EXE`, an external legacy run manifest and the original ogre master. That run did not pass. The figures above refer to the specified public selection. A fresh paid provider generation, Linux/macOS, fresh Codex UI discovery and game-engine integration remain unverified for this release.
