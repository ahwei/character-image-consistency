# Character Image Consistency Skill

English | [繁體中文](README.zh-TW.md)

Build reusable face, outfit, body and pose cards to keep a character consistent across full-body images. Combine the body and pose into one card, then render the final image from that card, the outfit card and the face card, in that order. The Python CLI draws reproducible 2D body blueprints, prepares jobs with ordered references and archives the resulting assets. The agent follows the [skill instructions](SKILL.md) to generate the images.

This skill has two parts: [Pose image generation](#pose-image-generation) builds the reusable cards, and [Multi-view](#multi-view) controls perspective cameras and player viewpoints. Installation, quick start and rendering backends are shared.

## Installation

### Any agent: the `skills` CLI

```bash
npx skills add ahwei/character-image-consistency
```

The [`skills`](https://github.com/vercel-labs/skills) CLI detects the agents on your machine, asks which ones to install for and copies the whole repository, including `scripts/` and `references/`. Add `-g` to install it for every project instead of the current one. Use `-a` to choose agents, for example `-a claude-code -a codex`. It accepts `claude-code`, `codex`, `cursor`, `github-copilot`, `antigravity` and `gemini-cli`. In a project, Claude Code gets its own copy in `.claude/skills/` and the other agents share `.agents/skills/`.

### Gemini CLI

```bash
gemini skills install https://github.com/ahwei/character-image-consistency
```

This installs the skill for your user. Add `--scope workspace` to install it for the current project only. In a session that is already open, run `/skills reload`.

### Manual install with git

Clone the repository into the agent's skills folder and keep the folder name `character-image-consistency`.

| Agent | All projects | Current project |
|---|---|---|
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Codex | `~/.agents/skills/` | `.agents/skills/` |
| Gemini CLI | `~/.gemini/skills/` or `~/.agents/skills/` | `.gemini/skills/` or `.agents/skills/` |
| Antigravity | `~/.gemini/config/skills/` | `.agents/skills/` |
| GitHub Copilot | `~/.copilot/skills/` | `.agents/skills/` |
| Cursor | `npx skills add -g -a cursor ahwei/character-image-consistency` | `.agents/skills/` |

```bash
git clone https://github.com/ahwei/character-image-consistency.git ~/.claude/skills/character-image-consistency
```

Replace the target with the folder for your agent from the table, then start a new session so the agent loads the skill. Other agents that read `SKILL.md` can use their own skills folder, or you can open `SKILL.md` from the agent's workspace. Keep the full checkout together because the CLI loads files from [`references/`](references/) in the same repository.

### Python dependencies

Use Python 3.10 or later. On macOS or Linux, run these commands from the installed skill folder.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

On Windows, activate the environment in PowerShell with `.\.venv\Scripts\Activate.ps1`. If you use uv, you can run any CLI subcommand with the same prefix as this example.

```bash
uv run --with 'Pillow>=10.0,<13' python3 scripts/character_assets.py init ./project
```

The CLI runs offline once its dependencies are installed. To render images, the agent sends the references to a tool that accepts multiple images in order. That tool manages the model and credentials.

## Quick start: Generate a three-view body blueprint

```bash
python3 scripts/character_assets.py init ./project
python3 scripts/character_assets.py blueprint --spec examples/body_164.json --out project/blueprints/body164.png
python3 scripts/character_assets.py blueprint --spec examples/body_175.json --out project/blueprints/body175.png
```

Each blueprint comes as a PNG and a JSON file with the same base name. The JSON records the resolved specification, head-to-body ratio, geometry coordinates, scale and file hash. The CLI protects existing outputs from silent overwrites. Both sets of sample outputs are already in [`examples/`](examples/).

The canvas is 1254×1254 px, the baseline at the soles is y=1192 px and the scale is 1 cm=6.15 px. In all three views, the top of the head is at `1192 − height_cm × 6.15`. A 164 cm blueprint is 1008.6 px tall, and a 175 cm blueprint is 1076.25 px tall. These values describe the blueprint geometry. A generated image cannot establish a person's actual height.

### Body parameters

These fields are for illustrative geometry. Anthropometric statistics and medical standards are outside the scope of the blueprint.

| Field | Definition |
|---|---|
| `height_cm` | Total height |
| `head_h_cm` / `head_w_cm` / `head_d_cm` | Head height, width and depth |
| `neck_w` / `neck_d` | Neck width and depth |
| `shoulder_w` / `shoulder_d` | Shoulder width and depth |
| `chest_w` / `chest_d` | Chest width and depth |
| `waist_w` / `waist_d` | Waist width and depth |
| `hip_w` / `hip_d` | Hip width and depth |
| `upper_arm_w` / `forearm_w` / `wrist_w` / `hand_w` | Approximate widths of the upper arm, forearm, wrist and hand |
| `thigh_w` / `thigh_d` / `knee_w` / `knee_d` / `calf_w` / `calf_d` / `ankle_w` / `ankle_d` | Width and depth at the thigh, knee, calf and ankle |
| `foot_length` / `foot_w` | Foot length and width |
| `waist_pct` / `hip_pct` / `crotch_pct` / `knee_pct` | Height of the waist, hips, crotch and knees above the ground as a fraction of total height (0–1) |

The CLI uses illustrative defaults for omitted fields. When you change the height, adjust the related dimensions to define the intended build. Width and depth are straight-line measurements in centimetres. Provide front-view width and side-view depth separately, since a circumference gives neither measurement on its own. The CLI rejects unreasonable values and shapes that extend outside their allotted view. Its checks cover basic geometry only, with no full anthropometric or 3D anatomical validation.

## Pose image generation

### Image generation workflow

1. Use `prepare` to create a job JSON with the prompt, reference order, aspect ratio and SHA-256 hashes of the source images. If the pose involves a prop, repeat the same `--props` description in the `pose`, `fuse` and `final` stages.
2. Send the prompt and reference images to the image tool in `references[].index` order. Set the aspect ratio using the tool's supported method. Follow the skill instructions to build the individual cards and the fused card before rendering the final image.
3. Review each stage's output and archive it with `register`. Use a new ID for each revision, such as `character-v2`.

```bash
python3 scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --out project/jobs/face-v1.json
```

For the face stage, `--style keep` is the default and keeps the source style. Use `--style photoreal` for an anime, pixel-art or other illustrated source when the final image should be photoreal. It requests an adult person with realistic anatomy, skin texture and photographic lighting while preserving identity features, eye shape, makeup and hair colour. Use `--hair` with a free-text hairstyle description to replace the source hairstyle while keeping its colour. Hair accessories and hats are removed unless the description names them. Omit `--hair` to keep the source hairstyle. Both options are saved in the job as `style` and `hair` and can be used separately.

```bash
python3 scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --style photoreal --hair 'shoulder-length layered bob with curtain bangs' --out project/jobs/face-v2.json
```

For the final stage, `--style photoreal` is the default. Use `--style keep` for illustrated characters or game art so the face card (Fig. 3) sets the rendering style. The frame follows the pose preset when one is set and defaults to `2:3` otherwise. Use `--aspect` on `final` to override it with `2:3`, `3:2`, `16:9` or `1:1`. Landscape frames show more scene while preserving the figure's pose, camera and contact points without stretching it.

`--shot` on `final` sets the framing. `full` is the default and shows the whole body. `medium` crops from mid-thigh up and `close` from the chest up, which gives the face enough pixels to stay on model in a landscape scene. The fused card still sets the pose and camera angle. Cropped shots cannot be combined with `--camera-sketch`.

```bash
python3 scripts/character_assets.py prepare --stage final --style keep --shot medium --aspect 3:2 --pose-preset phone-call-board --image project/assets/fused/pose-v1/image.png --image project/assets/clothing/outfit-v1/image.png --image project/assets/face/character-v1/image.png --scene 'an office on a rainy night' --out project/jobs/final-medium-v1.json
```

```bash
python3 scripts/character_assets.py prepare --stage final --image project/assets/fused/pose-v1/image.png --image project/assets/clothing/outfit-v1/image.png --image project/assets/face/character-v1/image.png --style keep --aspect 3:2 --scene 'a quiet garden' --out project/jobs/final-landscape-v1.json
```

Once the image tool writes `project/outputs/face.png`, archive it with its job.

```bash
python3 scripts/character_assets.py register --workspace project --kind face --id alice-v1 --file project/outputs/face.png --job project/jobs/face-v1.json
```

The CLI supports PNG, JPEG and WEBP. The archive uses `image.png`, `image.jpg` or `image.webp` according to the actual file format. The skill instructions use PNG in their examples. Adjust the paths to match your output. Jobs store absolute reference paths, so rerun `prepare` after moving a workspace.

`prepare` checks the image format, reference count and duplicate inputs. When given a job, `register` checks the job's stage, output kind, reference count, indices, role order and hashes again, and checks the output aspect ratio. The agent still needs to verify that each image fits its assigned role and record the order the tool received. The default `review_status` is `pending_visual_review`.

### Pose library

Use a built-in pose when you have no pose photo. The CLI draws a 2D skeleton sketch to use as the pose card reference. The library has 278 presets across 17 categories. Each preset defines the pose, camera and frame. Some include a support or a handheld prop. Use `--spec` to draw the sketch with your body proportions.

```bash
python3 scripts/character_assets.py poses
python3 scripts/character_assets.py poses --category sitting
python3 scripts/character_assets.py pose-sheet --out project/blueprints/pose-library.png
python3 scripts/character_assets.py pose-sketch --preset sit-chair --spec examples/body_164.json --out project/blueprints/sit-chair.png
python3 scripts/character_assets.py prepare --stage pose --pose-preset sit-chair --image project/blueprints/sit-chair.png --out project/jobs/pose-sit-chair.json
```

Pass the same `--pose-preset sit-chair` to `prepare --stage fuse` and `prepare --stage final` with the usual card references. Both jobs inherit the preset's aspect ratio. See the [skill instructions](SKILL.md) for the full commands.

| Category | Presets | Example IDs |
|---|---:|---|
| `standing` | 12 | `stand-front`, `stand-hands-behind`, `stand-wave` |
| `walking` | 7 | `walk`, `walk-side`, `stride-long` |
| `sitting` | 20 | `sit-chair`, `sit-cross-legged`, `sit-high-stool` |
| `kneeling` | 10 | `kneel-one`, `squat-deep`, `squat-tie-shoe` |
| `prone` | 4 | `prone-elbows`, `prone-sleep`, `prone-book` |
| `lying` | 7 | `lie-back`, `lie-side`, `lie-side-curl` |
| `sports` | 20 | `run`, `sprint-start`, `yoga-warrior2` |
| `sports-props` | 16 | `basketball-shoot`, `tennis-forehand`, `golf-address` |
| `fashion` | 14 | `lean-wall`, `runway-walk`, `look-back` |
| `daily` | 26 | `umbrella`, `phone-call-board`, `laptop-sit` |
| `office` | 24 | `folder-hug`, `desk-lean-point`, `board-present` |
| `interaction` | 14 | `hold-hands-side`, `hug-embrace`, `sit-hold-baby` |
| `dance` | 4 | `ballet-arabesque`, `dance-spin`, `hiphop-freeze` |
| `idol-gesture` | 25 | `finger-heart`, `v-sign-eye`, `mirror-selfie` |
| `idol-stage` | 25 | `ending-fairy`, `stage-bow`, `mic-sing` |
| `idol-photo` | 25 | `frame-face-hands`, `jacket-over-shoulder`, `photocard-beside-face` |
| `idol-offstage` | 25 | `airport-wave`, `fansign-signing`, `practice-collapse` |

![Catalogue of the original 110 pose sketches](docs/images/pose-library-catalog.jpg)

![Catalogue of 100 idol pose sketches for gestures and selfies, stage, editorials and concept photos, and offstage activities](docs/images/pose-library-idol.jpg)

![Catalogue of 67 scene pose sketches for office work, two-person interaction, dining, sofas, railings and water](docs/images/pose-library-scene.jpg)

Each hand in the sketch is a single capsule without fingers, so gestures such as finger hearts, V signs, OK signs and finger guns are specified in the preset `description` passed into the prompt.

On 2026-12-09, the OpenAI Images API run covered the original 110 presets, all of which had accepted pose cards. Of those, 78 passed on the first attempt, 10 passed after retries, 19 were accepted on review and 3 were accepted after preset fixes. The three full chains carried the main poses into the final images. All three dropped the brown crossbody bag from the outfit card. [Pose library test record](docs/test-run.md#2026-12-09-姿勢庫實跑)

The 100 idol presets were checked only as local sketches and have yet to be run through an image model.

The 67 scene presets were added on 2026-12-28. The Codex image tool drew a mannequin pose card for every one, and each card was compared with its sketch. 57 passed on the first attempt. Nine passed after a description fix: five had drawn a face, and the others had an invented partner, a missing desk or window, or the wrong kind of cart. `run-open-arms` matched its sketch, but its text named the wrong leg and was corrected. Desks, railings and drawers are not in the sketch, so each preset's `description` names them with a height and the image model draws them. Descriptions leave out closed eyes and smiles, because those words put a face on the mannequin. Give expressions through `--face-details` in the final stage. `interaction` presets draw one person. The partner comes from a group scene or from the final `--scene` text.

![Three full chains from sketch to final, followed by two sketch and registered pose card pairs per original category](docs/images/pose-library-run.jpg)

### Group scenes

A group scene has 2 to 16 people. Make each person's fused card and single-person final first, in the same pose on a white background. Then place the poses in one scene, merge them into a group mannequin and dress it from those pictures.

1. `group-sketch` places built-in poses on one floor and draws them through one perspective camera, with a colour per person.
2. `prepare --stage group` takes the sketch, then every fused card. Register the result with `--kind group`.
3. `prepare --stage group-final` takes the group mannequin, then every person's single-person final. Four people need 5 references, which is the most Codex's built-in image tool accepted on 2026-12-28.

```bash
python3 scripts/character_assets.py group-sketch --person 'id=ann,preset=phone-call,x=-72,turn=40' --person 'id=bea,preset=coffee-hold,x=-14,z=45,turn=42' --person 'id=cam,preset=stand-point,x=92,turn=12' --shot medium --out project/blueprints/trio.png
```

`x` is centimetres towards screen right, `y` is the height of a step, `z` is centimetres towards the camera and `turn` is degrees towards screen right. Keep the people in the same order in every step. `--person-notes id=text` adds details for one person, such as glasses or build. The sketch is refused when two people stand less than 30 cm apart or a head is covered. Your image tool must accept every reference at once.

From 5 people up, the group mannequin is drawn from the sketch alone and people are dressed in passes of up to 4. `--dress a,b,c,d` names the people for this pass; the rest stay as coloured mannequins. Each later pass takes the previous picture as image 1 and lists finished people in `--done`, with the original mannequin picture in `--group-image`. `register` refuses a pass when someone was skipped, dressed too early or redrawn, and names them. Draw the back row first and the main characters last. Faces are small in a crowd, so a model sheet can replace the single-person final. The full commands and review checklist are in the [skill instructions](SKILL.md).

## Multi-view

Implementation details: [How the 3D pipeline works](docs/3d-pipeline.md).

### Perspective and viewpoints

Pose sketches use orthographic projection by default. Add `--camera` with comma-separated `yaw,pitch,roll,distance,lens,target` assignments; a known distance enables perspective. Distance is camera-to-target in cm (40–2000), positive pitch looks down (−85–85°), yaw spans −180–180° and roll −45–45°. Lens is 14–200mm equivalent with a 24mm sensor height; targets are `head`, `chest` or `pelvis`. Missing values follow the preset, then roll 0, lens 35 and target chest. The figure fits the canvas automatically: distance controls foreshortening, while changing only the lens preserves the fitted silhouette.

```bash
python3 scripts/character_assets.py pose-sketch --preset prone-elbows --camera yaw=55,pitch=28,roll=-8,distance=110,lens=24,target=chest --grid --out project/blueprints/prone-perspective.png
python3 scripts/character_assets.py pose-sketch --preset prone-elbows --viewer lying --viewer-distance 75 --viewer-yaw 20 --camera target=head,lens=24 --out project/blueprints/prone-player.png
python3 scripts/character_assets.py pose-views --preset prone-elbows --spec examples/body_164.json --out-dir project/blueprints/prone-views
```

Viewer mode derives pitch and distance from eye height and horizontal target distance, with a default 24mm lens and the preset yaw. Override them with `--eye-height CM`, `--viewer-distance CM` and `--viewer-yaw DEG`. With `--viewer`, `--camera` accepts only `lens`, `roll` and `target`.

| `--viewer` | Eye height (cm) | Default horizontal distance (cm) |
|---|---:|---:|
| standing | 160 | 100 |
| sitting | 115 | 100 |
| kneeling | 80 | 90 |
| lying | 20 | 75 |

`pose-views` writes four PNG/JSON pairs and a labelled `<preset>-views.png` sheet. Repeat `--view NAME` to select `three-quarter-high`, `standing-down`, `floor-level` or `side-level`. Floor views adapt to taller poses; any near-clipping view moves back in 10cm steps and records the adjustment. A single sketch refuses body surfaces within 10cm of the camera and reports a workable distance. Outputs never overwrite existing files. `--grid` adds a separate `<stem>-grid.png` with a 25cm floor grid and the horizon when visible; this preview is for people only.

Perspective sketches also write `<stem>-pose-ref.png`: the same pose and body spec rendered with the target camera's yaw, the preset's default pitch, zero roll and orthographic projection. This level reference faces the same direction as image 1 to avoid swapping limbs in back views. `pose-views` writes one `<preset>-pose-ref-yaw<N>.png` per distinct yaw, shared by views with the same yaw; N is rounded, with an `m` prefix for negative values, such as `yawm165`. Every view records its `pose_reference: {path, sha256}` in metadata. This image is sent to the image model, while the grid preview stays for human inspection only. After PNG and SHA-256 validation, `prepare` appends it after the existing references as image 2 for pose, image 3 for fuse, or image 4 for final, with role `pose_reference_view`, and records it in `job.camera.pose_reference`. The prompt limits it to checking pose, balance, head angle and left/right limb positions; it does not decide the camera, outfit or face. Image 1 controls the camera and perspective.

Perspective metadata records the resolved camera, eye and target coordinates, viewer mode, projected head-to-far-foot size ratio and Traditional Chinese `camera_text`. Face visibility (`face_visibility`: `visible`, `profile` or `hidden`) comes from the head direction and the camera position. When the face is turned away or seen in profile, `camera_text` says so and the final stage stops asking for a clearly visible face, so models do not turn the face toward the camera. The body axis runs from pelvis to neck. When its angle to the camera direction is within 40° or above 140°, the text describes the strong foreshortening from above or below and keeps the figure from bending, leaning or tilting its head toward the camera.

When the face angle is at least 30° and the face is still visible, head tilt uses world elevation: below 12° in absolute value, the head stays level and looks forward; otherwise the text states the upward or downward angle. Metadata records `measurements.face_elevation_deg` and retains `face_direction_camera`. Screen direction uses left or right only, with the eyes following the head instead of looking at the camera. `measurements.limb_screen_gaps` records the projected right-minus-left shoulder and hip gaps divided by figure width. When both gaps have the same sign and each spans at least 4% of figure width, a screen-side clause maps her own left/right limbs to image sides; disagreeing or overlapping pairs receive no clause.

In viewer mode, or when yaw differs from the preset by more than 30° or pitch by more than 20°, the main pose hint removes every clause containing `鏡頭` (camera). Immediately after the pose reference instruction, a pose truth sentence repeats the description with those clauses removed, preserving the remaining pose and balance instructions. The pose stage reads image 1 automatically. For fuse and final, pass the original PNG via `--camera-sketch` with the same `--pose-preset`; preset and SHA-256 checks protect the reference, and the job records the camera and appends the pose reference image.

The foot-position sentence derives sole, ball or heel contact, lift height, inward or outward toe angle for grounded feet, weight and ankle spacing from 3D geometry; lifted feet omit toe direction, and two lifted feet become an airborne-height clause. Both projections record `measurements.feet` and `foot_text`; perspective prompts append the text after pose truth, adding a camera reminder at absolute pitch ≥30°. The sentence is omitted when another body part is within 3cm of the floor, as in kneeling, floor sitting, lying or hands-on-floor poses, unless airborne; individual feet touching with their instep or side receive no clause.

```bash
python3 scripts/character_assets.py prepare --stage fuse --pose-preset prone-elbows --camera-sketch project/blueprints/prone-perspective.png --image project/assets/pose/prone-v1/image.png --image project/assets/body/body164-v1/image.png --out project/jobs/fuse-prone.json
python3 scripts/character_assets.py prepare --stage final --pose-preset prone-elbows --camera-sketch project/blueprints/prone-perspective.png --image project/assets/fused/prone-v1/image.png --image project/assets/clothing/outfit-v1/image.png --image project/assets/face/character-v1/image.png --style keep --out project/jobs/final-prone.json
```

Image models tend to soften perspective, especially when the absolute camera pitch exceeds about 60°. A pitch of 60° or less is the practical range for high and low shots. At every stage, compare the camera angle, occlusion and foreshortening against the original sketch before continuing.

### World-fixed key light

Keep the light fixed like a lamp on a rooftop while the camera walks around the subject. In the 2026-12-11 twelve-view example, pass `--light yaw=60,elevation=10` to every view so they share one sun.

Perspective `pose-sketch` (`--camera distance=...` or `--viewer`) and `pose-views` accept `--light yaw=<degrees>,elevation=<degrees>`. Both keys are required: yaw is −180–180° and elevation is 1–90° above the horizon. Yaw follows the camera convention: the light sits in the world direction occupied by a camera at the same yaw, with direction toward the light `(-sin(yaw)cos(elevation), sin(elevation), cos(yaw)cos(elevation))`. Pass the same light value for every view of one scene; change only the camera.

```bash
python3 scripts/character_assets.py pose-sketch --preset stand-hand-hip --camera yaw=15,pitch=8,distance=230,lens=35 --light yaw=60,elevation=10 --out project/blueprints/hip-sun.png
python3 scripts/character_assets.py pose-views --preset stand-hand-hip --light yaw=60,elevation=10 --out-dir project/blueprints/hip-sun-views
```

Metadata adds `light`, `light_text` and `measurements.light`, describing light visibility, the lit side and shadow direction/length for each camera. Only `prepare --stage final --camera-sketch ...` appends `light_text` after `camera_text` and records the light in `job.camera`; pose and fuse retain the white studio. Omitting `--light` preserves PNGs, metadata and prompts. Orthographic sketches reject it.

## Optional rendering with API or CLI backends

Rendering is optional. `prepare`, blueprint drawing and `register` require no backend or key, and the job JSON still works with any other image tool that accepts reference images.

```bash
python3 scripts/character_assets.py render --job project/jobs/face-v1.json --out project/outputs/face.png --backend openrouter
python3 scripts/character_assets.py render --job project/jobs/face-v1.json --out project/outputs/face.png --backend openai --model gpt-image-2.6-sunburst --env-file /path/to/credentials --timeout 180
```

| `--backend` | Default model | Key or account |
|---|---|---|
| `openrouter` | `google/gemini-nano-banana-3` | `OPENROUTER_API_KEY` |
| `openai` | `gpt-image-2.6-sunburst` | `OPENAI_API_KEY` |
| `gemini` | `gemini-nano-banana-2.1` | `GEMINI_API_KEY` |
| `codex` | Local CLI default | Uses whatever Codex account is signed in on that machine; sends no API key. Runs `codex exec` without approval prompts and with low reasoning effort |
| `agy` | Local CLI default | Uses whatever agy account is signed in on that machine; sends no API key |

Override the model with `--model ID`. API keys come from the environment first. If the key is missing, `--env-file PATH` reads simple `KEY=VALUE` lines for only the selected backend's key, ignores comments and blank lines, and strips matching quotes. It exports nothing and leaves the environment unchanged. CLI backends ignore this option. `--timeout SEC` defaults to 300 seconds for APIs and 900 seconds for CLIs.

Before calling the backend, `render` checks that every reference exists and matches its SHA-256, then sends the references in ascending `index` order with the job's verbatim prompt and aspect ratio. API backends send the references and prompt to the selected service. CLI backends use their built-in image tool through the account signed in locally. Confirm that the images and prompt may be shared with that service or account before rendering.

On success, it creates parent folders, saves the first image as PNG and prints its path. Existing outputs or sidecars are never overwritten. `face.png` gets a `face.render.json` sidecar containing the backend, model, ISO 8601 time with the local offset, job path, ordered reference details and hashes, output SHA-256, pixel dimensions and byte size, HTTP status, returned usage/cost, and refusal or error text. CLI runs also record the last message; the model is `null` when the local CLI default is used. Backend failures also leave a record, with keys redacted.

Exit codes are `0` for success, `2` for usage, input or execution errors, and `3` for a refusal, safety block or no returned image; the reason is printed to stderr. If the output aspect ratio differs from the job by more than 3%, the image is kept, a warning is printed to stderr and the sidecar records the mismatch. Review the image and archive it with `register` afterwards.

When the codex backend saves its image in Codex's own folder instead of the requested path, `render` looks in `~/.codex/generated_images/<session id>/`, copies the single new PNG and records `recovered_from` in the sidecar.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Codex test run

In this second full run, Codex rendered 15 new images of a fictional adult man, including one retry, using a local 175 cm blueprint. The three selected finals cover two outfits and a hairstyle change. The face cards removed the beanie and headphones, and every final keeps the closed umbrella in his left hand with its tip on the ground. The outfit swap first put his right hand in his jeans pocket; a prompt clarification restored the bomber pocket and was reused for the hairstyle version. Head angles, foot placement and scar visibility still drift, and the rainy street lacks a clear crosswalk. The first run, including its failed attempt, and the second run's stage verdicts are in [docs/test-run.md](docs/test-run.md).

![Second full run: four new sources, a 175 cm blueprint, asset cards, two outfits with a grounded umbrella, and a hairstyle change](docs/images/pipeline-contact-sheet.jpg)

## Limitations and credit

- This is a model-agnostic workflow prototype. Blender scripts, automated body landmark scoring and a full UI are possible extensions for specific platforms.
- Check identity, body shape, pose and clothing in every output.
- The workflow is distilled from 弎水's article, including the four separate face, outfit, body and pose cards and the fixed-scale body blueprint. The code, prompts and tests were written from scratch. The project has yet to reproduce the article's test results independently. [給 AI 生圖加上確定性](https://x.com/vastxie/status/2130306833642557548)

## Licence

[MIT](LICENSE)

## Example: an illustrated character as a photoreal model

Getting from an original illustrated character to the final image took four generated images. The first face card stayed illustrated. One added sentence made it photoreal, and a second gave her a new hairstyle. The face stage now covers those two requests with `--style photoreal` and `--hair`. Her outfit became a clothing card, and the fused card from the first run was reused as is, so the walking pose and the coffee cup carried over.

![Face card, clothing card, the reused fused card and the final image in an airport concourse](docs/images/office-showcase.jpg)

## Example: an illustrated character in a landscape CG

An original adult woman was generated in detailed 16-bit pixel art, then built into face, clothing, body, pose and fused cards for a rainy bookstore street at dusk. The face card used `--style keep` to remove her beanie and wired earphones while retaining her hair, brown eyes and beauty mark below her right eye; the finals used `--style keep --aspect 2:3` and `--style keep --aspect 3:2`. The landscape CG keeps the right-hand cup, left-hand strap grip and full walking figure while showing more of the street. The pose card first became a smooth 3D mannequin, so one retry added a pixel-art clarification; body and fused jobs also used explicit pixel-art wording. Skirt length, head tilt and foot placement shift, and the two finals rebuild the storefront layout rather than preserve one background.

![Pixel-art sources, a 164 cm blueprint, asset cards, the failed pose and retry, a portrait final and a wide landscape CG](docs/images/illustrated-cg-demo.jpg)

## Example: one pose from different viewpoints

The fictional character Mia, in a black wool coat, grey turtleneck, pleated skirt and ankle boots, went through three presets from different categories: `stand-hand-hip`, `seiza` and `sit-hug-knees`. `pose-views --view standing-down --view floor-level` drew each preset from two cameras: a player standing over her and a camera near the floor. Each view ran the full chain from pose card through fused card to final. `prepare` added the camera text automatically, and `--camera-sketch` carried it into the fuse and final stages. All 18 calls to `google/gemini-nano-banana-3` through OpenRouter succeeded on the first attempt, for about 1.26 USD. Every final kept the camera of its sketch. The standing figure seen from the floor shows the strongest foreshortening, with her boots large in the foreground and her head small against the sky. The low view of `seiza` came out closer to eye level, and the high view of `sit-hug-knees` loosened the knee hug into a crouch.

![Perspective sketches and finals for three presets, seen by a standing viewer and from floor level](docs/images/perspective-views.jpg)

## Example: one pose from 12 viewpoints

An original anime test character was made from a text prompt for this test: silver hair in a low ponytail, blunt bangs, purple eyes, a mole under her left eye, a dark green trench coat, cream turtleneck, black trousers and brown ankle boots. The preset is `stand-hand-hip`, and the scene is a rooftop deck at dusk. The images were rendered with the `render` command's codex backend on 2026-12-11 (Asia/Taipei).

Only the camera settings change between views. The eight turnaround views use yaw 15, 60, 105, 150, -165, -120, -75 and -30 at pitch 8°, distance 230 cm and lens 35 mm. The last four keep yaw 15:

| Pitch | Distance (cm) | Lens (mm) |
|---|---:|---:|
| 45° | 200 | 28 |
| 75° | 190 | 24 |
| -30° | 180 | 24 |
| -50° | 150 | 24 |

Every view adds `--light yaw=60,elevation=10`, which fixes the setting sun at her front right, 10° above the horizon. The first round had no light: all eight turnaround views put the sunset behind her, and the shadow fell toward screen left in almost every one. With the light set, only the final stage was rendered again; the mannequins are from the first round.

![Before and after: the same 3 views without a light and with a fixed light](docs/images/fixed-light.jpg)

![One pose from 12 viewpoints: final images on a rooftop deck at dusk](docs/images/twelve-views.jpg)

![The grey mannequin pose cards for the same 12 viewpoints](docs/images/twelve-views-mannequins.jpg)

For one back view, prepare the face and clothing cards at the paths below first. This example uses the pose card directly for the final because it already has the intended body proportions; record that reason for skipping fuse. Each sketch also produces its JSON and same-side pose reference, which must remain available to `prepare`.

```bash
python3 scripts/character_assets.py pose-sketch --preset stand-hand-hip --camera yaw=-165,pitch=8,distance=230,lens=35 --light yaw=60,elevation=10 --out project/blueprints/hip-yawm165.png
python3 scripts/character_assets.py prepare --stage pose --pose-preset stand-hand-hip --image project/blueprints/hip-yawm165.png --out project/jobs/hip-yawm165-pose.json
python3 scripts/character_assets.py render --backend codex --job project/jobs/hip-yawm165-pose.json --out project/outputs/hip-yawm165-pose.png
python3 scripts/character_assets.py prepare --stage final --pose-preset stand-hand-hip --camera-sketch project/blueprints/hip-yawm165.png --image project/outputs/hip-yawm165-pose.png --image project/assets/clothing/rooftop-v1/image.png --image project/assets/face/rooftop-v1/image.png --style keep --scene 'a rooftop deck at dusk' --out project/jobs/hip-yawm165-final.json
python3 scripts/character_assets.py render --backend codex --job project/jobs/hip-yawm165-final.json --out project/outputs/hip-yawm165-final.png
```

With the fixed light, none of the 12 images draws the sun, and the shadow turns with the camera: away and to the right at yaw 15, toward screen left at yaw 150, and toward the camera in the backlit view at yaw -120. At yaw 60 the light is behind the camera, so the shadow should be mostly hidden behind her, but it still shows toward the back right; the backlit shadow also leans a little right.

The eight turnaround views keep the hand on the correct hip, with the face hidden from behind and in profile from the side. The raised right heel is visible in the mannequins but mostly disappears under the block-heeled boots. The requested 75° pitch comes out at about 55° by visual estimate, and that mannequin still bows slightly; the -50° mannequins tilt the head up a little. These are observed model outputs, not changes to the FK pose. One render needed a retry because its image was saved to Codex's own folder; `render` now recovers that case as described in the backend section.
