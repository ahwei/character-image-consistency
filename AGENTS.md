# Character image consistency

This skill has two parts: pose image generation (identity, clothing and body cards, a pose library, skeleton sketches, and prepare/fuse/final jobs) and multi-view (perspective cameras, player viewpoints, pose views, and camera and pose text).

## Code map

- [3D pipeline design](docs/3d-pipeline.md) / [3D 流程設計](docs/3d-pipeline.zh-TW.md): geometry, cameras, rasterization and prompt text.

- `scripts/character_assets.py`: argparse and CLI dispatch; documented commands keep this entry point.

Modules in `scripts/character_image/`:

- `common.py`: repository root, JSON, SHA-256, image inspection, IDs, shared number/text validators and pose ranges.
- `body.py`: default body spec, validation, blueprint drawing and shared palette.
- `poses.py`: pose library constants, validation, loading, selection, listing and contacts.
- `skeleton.py`: 3D math, pose body and scene, shape builders and foot geometry.
- `mesh.py`: hulls, surface meshes, z-buffer rasterization and clipping.
- `camera.py`: camera ranges, presets, player viewpoints, validation, resolution, basis and world-fixed light parsing.
- `describe.py`: camera, gaze, body-axis, foot, light, pose and support text built from geometry.
- `render.py`: orthographic and perspective pose rendering and floor grids.
- `sketches.py`: pose reference views, sketches, multi-view outputs and contact sheets.
- `group.py`: group scenes with 2 to 16 people: layout sketch, group mannequin and group final jobs in passes of 4.
- `jobs.py`: stages, roles, aspects, workspace creation, job preparation and asset registration.
- `backends.py`: the `render` command's API and CLI backends.

## Verification and style

Use Python 3.10+, stdlib and Pillow only. Keep code compact and add no code comments.

Run `.venv/bin/python -m unittest discover -s tests -q`. CI runs `python -m unittest discover -s tests -q` with the same test discovery. Tests must never call networks; mock every network and backend subprocess call.

The `render` backends read API keys only from environment variables or `--env-file`. Never log or print keys. Outputs must never overwrite existing files. Reference images and jobs are checked with SHA-256.

## Documentation and data

Write `SKILL.md` and `README.zh-TW.md` in Traditional Chinese with Taiwan usage, and `README.md` in English. Keep both READMEs in sync. Prompt text in `references/prompts.json` and generated prompts must never name an image provider.

Pose presets live in `references/poses/*.json` and are validated on load. `project/` is a gitignored scratch area. Never commit `.env`.
