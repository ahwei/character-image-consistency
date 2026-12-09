# Character Image Consistency Skill

Build reusable face, outfit, body and pose cards for full-body character images. The Python CLI draws a body blueprint, prepares ordered reference jobs and archives the output. Rendering requires an image tool that accepts multiple references.

Clone this repository into your agent's skills folder as `character-image-consistency`. Use `~/.claude/skills/character-image-consistency` for Claude Code, `~/.agents/skills/character-image-consistency` for Codex, or the skills folder of any agent that reads `SKILL.md`.

From the cloned folder, run these commands with Python 3.10 or later to create a workspace and draw the sample body blueprint.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 scripts/character_assets.py init ./project
python3 scripts/character_assets.py blueprint --spec examples/body_164.json --out project/blueprints/body164.png
```

For rendering and outfit swaps, follow the [skill instructions](SKILL.md) or read the [Chinese guide below](#中文說明).

The workflow is distilled from 弎水's article [給 AI 生圖加上確定性](https://x.com/vastxie/status/2130306833642557548). The code, prompts and tests in this repository were written for it from scratch.

## 中文說明

一套以四張獨立資產卡及三圖合成為核心的 AI 人物一致性生成工具。Skill 指引是可移植的 Agent 指令；Python CLI 負責可重現的二維比例底稿、依序建立生圖任務和資產歸檔。

### 安裝

將整個 repo clone 到 Agent 的 skills 資料夾，子資料夾名稱固定為 `character-image-consistency`。Claude Code 使用 `~/.claude/skills/character-image-consistency`，Codex 使用 `~/.agents/skills/character-image-consistency`。其他能讀取 `SKILL.md` 的 Agent 可放到各自的 skills 資料夾。你也可以在 Agent 的工作區直接開啟 `SKILL.md`。CLI 會讀取同一份 repo 內的 `references/`，請保留完整目錄。

需要 Python 3.10 以上。進入 clone 後的目錄，在 macOS 或 Linux 執行以下指令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Windows PowerShell 改用 `.\.venv\Scripts\Activate.ps1` 啟用環境。若習慣用 uv，也可以用以下前綴執行各子指令。

```bash
uv run --with 'Pillow>=10.0,<13' python3 scripts/character_assets.py init ./project
```

安裝好依賴後，CLI 可離線執行。生圖時另由 Agent 將參考圖傳給能依序接收多張圖的工具，模型與憑證由該工具管理。

### 立即產生人體幾何三視圖

```bash
python3 scripts/character_assets.py init ./project
python3 scripts/character_assets.py blueprint --spec examples/body_164.json --out project/blueprints/body164.png
python3 scripts/character_assets.py blueprint --spec examples/body_175.json --out project/blueprints/body175.png
```

輸出為 PNG 和同名 JSON；JSON 記錄有效規格、頭身比、幾何座標、比例尺、檔案雜湊。既有輸出不會被默默覆蓋。`examples/` 內已附這兩套生成結果。

固定畫布 1254×1254，腳底 y=1192 px，1 cm=6.15 px。三視圖的頭頂位置由 `1192 − height_cm × 6.15` 決定。例如 164 cm = 1008.6 px、175 cm = 1076.25 px；這是底稿設定的幾何長度，不是成品真實身高測量。

#### 人體參數（示意，不是人體統計或醫療標準）

| 欄位 | 定義 |
|---|---|
| height_cm | 總身高 |
| head_h_cm / head_w_cm / head_d_cm | 頭部高度、寬、深度 |
| neck_w / neck_d | 頸部寬、深度 |
| shoulder_w / shoulder_d | 肩部寬、深度 |
| chest_w / chest_d | 胸部寬、深度 |
| waist_w / waist_d | 腰部寬、深度 |
| hip_w / hip_d | 臀部寬、深度 |
| upper_arm_w / forearm_w / wrist_w / hand_w | 上臂、前臂、手腕、手掌示意寬度 |
| thigh_w / thigh_d / knee_w / knee_d / calf_w / calf_d / ankle_w / ankle_d | 腿部各區域寬與深度 |
| foot_length / foot_w | 足長、足寬 |
| waist_pct / hip_pct / crotch_pct / knee_pct | 地面至腰、臀、胯、膝的位置占身高比例（0–1） |

未提供欄位採 CLI 內的示意預設。修改身高時宜同時調整相關尺寸，而非把高度直接當作完整體型設定。此處寬、深度不等於圍度，側面厚度需要另行提供。程式拒絕不合理數值與超出三視圖欄位的圖形；沒有完整的人體測量或三維解剖約束。

### 生圖工作流程

1. 使用 `prepare` 建立 job JSON，保存提示詞、圖序、比例和來源 SHA-256。動作有用到道具時，在 pose、fuse 和 final 使用同一段 `--props`。
2. Agent 將提示詞和參考圖傳給生圖工具。圖序依 `references[].index`，畫幅依工具支援的方式指定。依 `SKILL.md` 先建立資產卡及融合卡，再生成最終圖片。
3. 檢查每個階段的輸出，用 `register` 歸檔。建立新版本時使用新 ID，例如 `character-v2`。

```bash
python3 scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --out project/jobs/face-v1.json
```

生圖工具輸出 `project/outputs/face.png` 後，再執行歸檔。

```bash
python3 scripts/character_assets.py register --workspace project --kind face --id alice-v1 --file project/outputs/face.png --job project/jobs/face-v1.json
```

支援 PNG、JPEG、WEBP，歸檔會依實際格式使用 `image.png`、`image.jpg` 或 `image.webp`。SKILL.md 以 PNG 為例，請依輸出格式替換路徑。job 記錄絕對參考路徑，移動工作區後請重新執行 `prepare`。

`prepare` 檢查圖片格式、張數與重複輸入。`register` 會重查 job 的階段、輸出種類、參考數、編號、角色順序和雜湊，並檢查輸出畫幅。Agent 仍須確認每張圖符合它的角色，並記下工具實際收到的順序。`review_status` 預設為待視覺審查。

### 測試

```bash
python3 -m unittest discover -s tests -v
```

### Codex 實跑

以同一張臉卡和融合姿態卡生成兩套穿搭。第一張成圖漏了咖啡杯，補上握持描述後重試成功。換衣版保留角色與杯子，頭部角度、前腳落點與街景有所變化。[實跑紀錄與修正](docs/test-run.md)

![Codex 實跑總覽，含來源圖、各階段資產卡、兩次成圖和換衣結果](docs/images/test-run-contact-sheet.jpg)

### 限制與來源

- 這是模型無關的工作流原型，不含遠端 API adapter、Blender 腳本、人體關鍵點自動評分或完整 UI；這些可按實際使用平台擴充。
- Codex 內建生圖已完成一次端到端測試。身份、體型、姿態與服裝仍需逐張檢查。
- 整套流程整理自弎水的文章[給 AI 生圖加上確定性](https://x.com/vastxie/status/2130306833642557548)，包括分開建立臉、服裝、身材、姿勢四張卡，以及固定比例的人體底稿。本 repo 的程式、提示詞和測試是依這個方法重新寫的，文中的測試結果尚未由本專案獨立重現。

### 授權

[MIT](LICENSE)
