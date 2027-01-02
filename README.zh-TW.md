# AI 人物一致性生成 Skill

[English](README.md) | 繁體中文

這套工具將臉、服裝、身材和姿勢各自做成可重複使用的資產卡，讓全身成圖中的角色更一致。先把身材和姿勢融合成一張卡，再依序用融合卡、服裝卡和人臉卡生成最終圖片。Python CLI 負責繪製可重現的二維比例底稿、建立有固定參考圖順序的生圖任務，以及歸檔資產。Agent 依 [Skill 指引](SKILL.md) 生圖。

這套 Skill 分成兩部分：[姿勢產圖](#姿勢產圖) 建立可重用資產卡，[多視角](#多視角) 控制透視相機與玩家視角；安裝、快速開始與渲染後端共用。

## 安裝

### 任何 Agent：`skills` CLI

```bash
npx skills add ahwei/character-image-consistency
```

[`skills`](https://github.com/vercel-labs/skills) CLI 會偵測電腦上的 Agent，問你要裝給哪幾個，再複製整份 repo，包括 `scripts/` 和 `references/`。加 `-g` 會裝在使用者層級，所有專案都能用；不加就只裝在目前的專案。用 `-a` 指定 Agent，例如 `-a claude-code -a codex`，可用的名稱有 `claude-code`、`codex`、`cursor`、`github-copilot`、`antigravity` 和 `gemini-cli`。裝在專案時，Claude Code 會在 `.claude/skills/` 有自己的一份，其他 Agent 共用 `.agents/skills/`。

### Gemini CLI

```bash
gemini skills install https://github.com/ahwei/character-image-consistency
```

預設裝在使用者層級，加 `--scope workspace` 則只裝在目前專案。已經開著的 session 要執行 `/skills reload` 才會載入。

### 用 git 手動安裝

把 repo clone 到 Agent 的 skills 資料夾，資料夾名稱維持 `character-image-consistency`。

| Agent | 所有專案 | 目前專案 |
|---|---|---|
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Codex | `~/.agents/skills/` | `.agents/skills/` |
| Gemini CLI | `~/.gemini/skills/` 或 `~/.agents/skills/` | `.gemini/skills/` 或 `.agents/skills/` |
| Antigravity | `~/.gemini/config/skills/` | `.agents/skills/` |
| GitHub Copilot | `~/.copilot/skills/` | `.agents/skills/` |
| Cursor | `npx skills add -g -a cursor ahwei/character-image-consistency` | `.agents/skills/` |

```bash
git clone https://github.com/ahwei/character-image-consistency.git ~/.claude/skills/character-image-consistency
```

把目標路徑換成上表中你的 Agent 對應的資料夾，裝好後開新的 session，Agent 才會載入這個 skill。其他能讀取 `SKILL.md` 的 Agent 可放到各自的 skills 資料夾，也可以在 Agent 的工作區直接開啟 `SKILL.md`。CLI 會讀取同一份 repo 內的 [`references/`](references/)，請保留完整目錄。

### Python 環境

需要 Python 3.10 以上。進入安裝好的 skill 資料夾，在 macOS 或 Linux 執行以下指令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Windows PowerShell 改用 `.\.venv\Scripts\Activate.ps1` 啟用環境。若習慣用 uv，也可以用以下前綴執行各子指令。

```bash
uv run --with 'Pillow>=10.0,<13' python3 scripts/character_assets.py init ./project
```

安裝好依賴後，CLI 可離線執行。生圖時由 Agent 將參考圖傳給能依序接收多張圖的工具，模型與憑證由該工具管理。

## 立即產生人體幾何三視圖

```bash
python3 scripts/character_assets.py init ./project
python3 scripts/character_assets.py blueprint --spec examples/body_164.json --out project/blueprints/body164.png
python3 scripts/character_assets.py blueprint --spec examples/body_175.json --out project/blueprints/body175.png
```

輸出為 PNG 和同名 JSON。JSON 記錄實際採用的規格、頭身比、幾何座標、比例尺和檔案雜湊。CLI 會防止既有輸出被無聲覆蓋。[`examples/`](examples/) 內已附這兩套生成結果。

畫布固定為 1254×1254 px，腳底線在 y=1192 px，比例尺為 1 cm=6.15 px。三視圖的頭頂位置由 `1192 − height_cm × 6.15` 決定。164 cm 的底稿高 1008.6 px，175 cm 的底稿高 1076.25 px。這些數值描述底稿的幾何長度。成圖無法用來推定人物的實際身高。

### 人體參數

這些欄位用於幾何示意，未採用人體測量統計或醫療標準。

| 欄位 | 定義 |
|---|---|
| `height_cm` | 總身高 |
| `head_h_cm` / `head_w_cm` / `head_d_cm` | 頭部高度、寬、深度 |
| `neck_w` / `neck_d` | 頸部寬、深度 |
| `shoulder_w` / `shoulder_d` | 肩部寬、深度 |
| `chest_w` / `chest_d` | 胸部寬、深度 |
| `waist_w` / `waist_d` | 腰部寬、深度 |
| `hip_w` / `hip_d` | 臀部寬、深度 |
| `upper_arm_w` / `forearm_w` / `wrist_w` / `hand_w` | 上臂、前臂、手腕、手掌示意寬度 |
| `thigh_w` / `thigh_d` / `knee_w` / `knee_d` / `calf_w` / `calf_d` / `ankle_w` / `ankle_d` | 大腿、膝蓋、小腿和腳踝的寬與深度 |
| `foot_length` / `foot_w` | 足長、足寬 |
| `waist_pct` / `hip_pct` / `crotch_pct` / `knee_pct` | 地面至腰、臀、胯、膝的位置占身高比例（0–1） |

未提供欄位採 CLI 內的示意預設。修改身高時宜同時調整相關尺寸，才能設定想要的體型。寬與深度都是以公分計的直線長度。只有圍度時，仍需分別提供正面寬度和側面厚度。程式會拒絕不合理的數值與超出各視圖區域的圖形。檢查範圍限於基本幾何，沒有完整的人體測量或三維解剖約束。

## 姿勢產圖

### 生圖工作流程

1. 使用 `prepare` 建立 job JSON，保存提示詞、圖序、畫幅比例和來源圖的 SHA-256。動作有用到道具時，在 `pose`、`fuse` 和 `final` 使用同一段 `--props`。
2. Agent 將提示詞和參考圖傳給生圖工具。圖序依 `references[].index`，畫幅依工具支援的方式指定。依 Skill 指引先建立資產卡及融合卡，再生成最終圖片。
3. 檢查每個階段的輸出，用 `register` 歸檔。建立新版本時使用新 ID，例如 `character-v2`。

```bash
python3 scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --out project/jobs/face-v1.json
```

人臉階段預設為 `--style keep`，沿用來源風格。若來源是動漫、像素畫或其他插畫，而最終目標是寫實人物，使用 `--style photoreal`，要求呈現成年真人、真實人體結構、自然膚質與攝影光線，並保留身分特徵、眼型、妝容與髮色。要換髮型時，用 `--hair` 自由描述新髮型；它會取代來源髮型並保留髮色，未在描述中點名的帽子與髮飾會移除。省略 `--hair` 時保留來源髮型。兩個選項可分開使用，並記錄在 job 的 `style` 和 `hair`。

```bash
python3 scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --style photoreal --hair 'shoulder-length layered bob with curtain bangs' --out project/jobs/face-v2.json
```

最終階段預設為 `--style photoreal`。插畫角色或遊戲美術用 `--style keep`，讓人臉卡（圖 3）決定成圖風格。畫幅沿用姿勢預設，未指定預設時用 2:3。`--aspect` 僅限 `final`，可用 `2:3`（直幅）、`3:2`、`16:9`（橫幅）或 `1:1`（方形）覆寫。橫幅會呈現更多場景，保留人物姿勢、機位與接觸點，不拉伸人物。

`final` 可用 `--shot` 指定分鏡。預設 `full` 為全身，`medium` 從大腿中段往上取景，`close` 從胸口往上取景。橫幅場景採用中景或近景時，臉部有足夠的像素，比較不會跑掉。姿勢與機位角度仍由融合卡決定。中景與近景不能搭配 `--camera-sketch`。

```bash
python3 scripts/character_assets.py prepare --stage final --style keep --shot medium --aspect 3:2 --pose-preset phone-call-board --image project/assets/fused/pose-v1/image.png --image project/assets/clothing/outfit-v1/image.png --image project/assets/face/character-v1/image.png --scene '雨夜的辦公室' --out project/jobs/final-medium-v1.json
```

```bash
python3 scripts/character_assets.py prepare --stage final --image project/assets/fused/pose-v1/image.png --image project/assets/clothing/outfit-v1/image.png --image project/assets/face/character-v1/image.png --style keep --aspect 3:2 --scene 'a quiet garden' --out project/jobs/final-landscape-v1.json
```

生圖工具輸出 `project/outputs/face.png` 後，連同 job 一起歸檔。

```bash
python3 scripts/character_assets.py register --workspace project --kind face --id alice-v1 --file project/outputs/face.png --job project/jobs/face-v1.json
```

支援 PNG、JPEG、WEBP，歸檔會依實際格式使用 `image.png`、`image.jpg` 或 `image.webp`。Skill 指引以 PNG 為例，請依輸出格式替換路徑。job 記錄絕對參考路徑，移動工作區後請重新執行 `prepare`。

`prepare` 檢查圖片格式、張數與重複輸入。附上 job 時，`register` 會重查 job 的階段、輸出種類、參考圖數量、編號、角色順序和雜湊，並檢查輸出畫幅。Agent 仍須確認每張參考圖符合指定用途，並記下工具實際收到的順序。`review_status` 預設為 `pending_visual_review`（待視覺審查）。

### 姿勢庫

手邊沒有姿勢照片時，可從 17 類共 279 個內建預設挑一個，讓 CLI 畫出二維骨架草圖作為姿態卡的參考圖。每個預設都指定動作、機位與畫幅，有些也包含支撐物或手持道具。繪製草圖時可用 `--spec` 帶入自己的身材規格。

```bash
python3 scripts/character_assets.py poses
python3 scripts/character_assets.py poses --category sitting
python3 scripts/character_assets.py pose-sheet --out project/blueprints/pose-library.png
python3 scripts/character_assets.py pose-sketch --preset sit-chair --spec examples/body_164.json --out project/blueprints/sit-chair.png
python3 scripts/character_assets.py prepare --stage pose --pose-preset sit-chair --image project/blueprints/sit-chair.png --out project/jobs/pose-sit-chair.json
```

準備融合卡和成圖時，照常傳入對應的資產卡，並加上同一個 `--pose-preset sit-chair`。兩個階段都會沿用預設畫幅。完整指令見 [Skill 指引](SKILL.md)。

| 類別 | 預設數 | ID 範例 |
|---|---:|---|
| `standing`（站姿） | 12 | `stand-front`、`stand-hands-behind`、`stand-wave` |
| `walking`（步態） | 7 | `walk`、`walk-side`、`stride-long` |
| `sitting`（坐姿） | 20 | `sit-chair`、`sit-cross-legged`、`sit-high-stool` |
| `kneeling`（跪蹲） | 10 | `kneel-one`、`squat-deep`、`squat-tie-shoe` |
| `prone`（趴姿） | 4 | `prone-elbows`、`prone-sleep`、`prone-book` |
| `lying`（躺姿） | 7 | `lie-back`、`lie-side`、`lie-side-curl` |
| `sports`（運動） | 20 | `run`、`sprint-start`、`yoga-warrior2` |
| `sports-props`（運動道具） | 16 | `basketball-shoot`、`tennis-forehand`、`golf-address` |
| `fashion`（時裝） | 14 | `lean-wall`、`runway-walk`、`look-back` |
| `daily`（日常） | 26 | `umbrella`、`phone-call-board`、`laptop-sit` |
| `office`（辦公） | 24 | `folder-hug`、`desk-lean-point`、`board-present` |
| `interaction`（互動） | 14 | `hold-hands-side`、`hug-embrace`、`sit-hold-baby` |
| `dance`（舞蹈） | 4 | `ballet-arabesque`、`dance-spin`、`hiphop-freeze` |
| `idol-gesture`（手勢與自拍） | 25 | `finger-heart`、`v-sign-eye`、`mirror-selfie` |
| `idol-stage`（舞台） | 25 | `ending-fairy`、`stage-bow`、`mic-sing` |
| `idol-photo`（畫報與概念照） | 25 | `frame-face-hands`、`jacket-over-shoulder`、`photocard-beside-face` |
| `idol-offstage`（場外日常） | 25 | `airport-wave`、`fansign-signing`、`practice-collapse` |

![原有 110 個姿勢的骨架草圖圖鑑](docs/images/pose-library-catalog.jpg)

![100 個偶像姿勢的骨架草圖圖鑑，涵蓋手勢與自拍、舞台、畫報與概念照及場外日常](docs/images/pose-library-idol.jpg)

![67 個場景姿勢的骨架草圖圖鑑，涵蓋辦公、雙人互動、用餐、沙發、欄杆與水邊](docs/images/pose-library-scene.jpg)

草圖把每隻手畫成一個沒有手指的膠囊形，因此手指愛心、比 V、OK 手勢和手指槍等細節，由預設的 `description` 帶入提示詞。

2026-12-09 的 OpenAI Images API 實跑只涵蓋原有的 110 個預設，每個都有採用的姿態卡。首試通過 78 個，重試後通過 10 個，複審採用 19 個，修正預設後採用 3 個。三條完整流程都把主要動作帶到成圖，也都漏掉服裝卡上的棕色斜背包。[姿勢庫實跑紀錄](docs/test-run.md#2026-12-09-姿勢庫實跑)

新增的 100 個偶像預設只做過本機草圖檢查，尚未用影像模型實跑。

2026-12-28 新增 67 個場景姿勢，全部用 Codex 內建生圖工具畫過人台姿態卡，並逐張對照草圖。57 個首試通過，9 個修正描述後通過：5 個人台被畫出五官，其餘是多畫了對方、漏畫桌子或窗戶，以及推車種類不對。`run-open-arms` 的圖符合草圖，但文字寫錯腳，已更正。草圖不畫桌子、欄杆和抽屜，由預設的 `description` 寫明物件與高度，讓影像模型補上。描述不寫閉眼或微笑，否則人台會長出五官；表情改在成圖階段用 `--face-details` 指定。`interaction` 類的預設只畫一個人，對方由多人同框流程或成圖的 `--scene` 帶入。

![上方是三條從草圖到成圖的流程，下方原有類別各有兩組草圖與已歸檔姿態卡](docs/images/pose-library-run.jpg)

### 多人同框

多人圖支援 2 到 16 個人。先做好每個人的融合卡，再用同一個姿勢、純白背景出一張單人成圖。接著把姿勢排進同一個場景，合成群體人台，最後照單人成圖換上衣服和臉。

1. `group-sketch` 把內建姿勢放在同一塊地板上，用同一個透視機位畫出來，每個人有自己的代表色。
2. `prepare --stage group` 依序放站位草圖和每個人的融合卡，成品用 `--kind group` 歸檔。
3. `prepare --stage group-final` 依序放群體人台和每個人的單人成圖。四個人共需 5 張參考圖，這也是 2026-12-28 實測 Codex 內建生圖一次能收的上限。

```bash
python3 scripts/character_assets.py group-sketch --person 'id=ann,preset=phone-call,x=-72,turn=40' --person 'id=bea,preset=coffee-hold,x=-14,z=45,turn=42' --person 'id=cam,preset=stand-point,x=92,turn=12' --shot medium --out project/blueprints/trio.png
```

`x` 是往畫面右側的公分數，`y` 是台階高度，`z` 是往鏡頭的公分數，`turn` 是往畫面右側轉的角度。每個步驟的人物順序都要相同。`--person-notes id=文字` 可補充單一人物的細節，例如眼鏡或體型。兩人相距不到 30 公分，或臉被別人擋住時，站位草圖會拒絕輸出。生圖工具必須能一次收下所有參考圖。

5 個人以上時，群體人台只用站位草圖產生，再分批換裝，每輪最多 4 個人。`--dress a,b,c,d` 列出這一輪的人，其他人保持單色人台。之後每一輪把上一輪的成品當圖 1，用 `--done` 列出已經畫好的人，並用 `--group-image` 附上最初的群體人台。漏換、提早換或把畫好的人重畫時，`register` 會拒絕歸檔並列出名字。先畫後排，主角留到最後一輪。大合照的臉很小，可以用角色設定圖代替單人成圖。完整指令與驗收項目請看 [Skill 指引](SKILL.md)。

## 多視角

實作說明：[3D 流程如何運作](docs/3d-pipeline.zh-TW.md)。

### 透視與視角

姿勢草圖預設使用正交投影。`--camera` 接受逗號分隔的 `yaw,pitch,roll,distance,lens,target` 設定，有距離才啟用透視。distance 是相機到目標的公分距離（40～2000），pitch 為正時往下看（−85～85 度），yaw 範圍 −180～180 度，roll 為 −45～45 度。lens 為 14～200mm 等效焦段，感光元件高度 24mm；target 可用 `head`、`chest`、`pelvis`。省略的值沿用預設，再補上 roll 0、lens 35、target chest。草圖會自動縮放入鏡，近大遠小要靠距離調整，只換焦段不會改變縮放後的輪廓。

```bash
python3 scripts/character_assets.py pose-sketch --preset prone-elbows --camera yaw=55,pitch=28,roll=-8,distance=110,lens=24,target=chest --grid --out project/blueprints/prone-perspective.png
python3 scripts/character_assets.py pose-sketch --preset prone-elbows --viewer lying --viewer-distance 75 --viewer-yaw 20 --camera target=head,lens=24 --out project/blueprints/prone-player.png
python3 scripts/character_assets.py pose-views --preset prone-elbows --spec examples/body_164.json --out-dir project/blueprints/prone-views
```

玩家視角會從眼高與到目標的水平距離推導俯仰及相機距離，預設 24mm、沿用姿勢 yaw。可用 `--eye-height CM`、`--viewer-distance CM`、`--viewer-yaw DEG` 覆寫；搭配 `--viewer` 時，`--camera` 只接受 lens、roll、target。

| `--viewer` | 眼高（公分） | 預設水平距離（公分） |
|---|---:|---:|
| standing（站立） | 160 | 100 |
| sitting（坐著） | 115 | 100 |
| kneeling（跪著） | 80 | 90 |
| lying（趴在地上） | 20 | 75 |

`pose-views` 產生四組 PNG／JSON 與有標籤的 `<preset>-views.png` 總覽，可重複 `--view NAME` 選 `three-quarter-high`、`standing-down`、`floor-level`、`side-level`。地板視角會配合較高的姿勢調整；遇到近裁切時，每次後退 10 公分並記錄調整量。單張草圖若有部位進入相機前 10 公分會拒絕，並提示可行距離。既有檔案不會被覆蓋。`--grid` 另外產生 `<stem>-grid.png`，包含 25 公分地板格線與可見的地平線，只供人工檢查。

透視草圖另外輸出 `<stem>-pose-ref.png`，使用相同身材與姿勢、目標草圖的 yaw、預設的 pitch，固定採正交投影與零 roll，作為同一方向的平視參考，避免背面視角的左右手腳被對調。`pose-views` 每個不同 yaw 各產生 `<preset>-pose-ref-yaw<N>.png`，相同 yaw 共用；N 是四捨五入的 yaw，負值以 `m` 開頭，例如 `yawm165`。每個視角的 metadata 都記錄其 `pose_reference: {path, sha256}`。這張圖會傳給影像模型，與只供人工檢查的格線預覽不同。`prepare` 驗證 PNG 與 SHA-256 後，把它附在既有參考圖的最後：姿態階段是圖 2、融合是圖 3、最終是圖 4，角色為 `pose_reference_view`，並記錄於 `job.camera.pose_reference`。它只核對姿勢、重心、頭部角度與左右手腳的位置，不決定機位、服裝或臉部；機位與透視以圖 1 為準。

透視 metadata 記錄相機、眼睛與目標座標、玩家姿態、頭部對遠腳的投影尺寸比，以及繁體中文 `camera_text`。臉部可見度（`face_visibility`：`visible`、`profile`、`hidden`）由頭部朝向與相機位置算出：背對鏡頭或只見側臉時，`camera_text` 會寫明，最終階段也不再要求臉部清楚可辨，避免模型把臉轉向鏡頭。身體軸線由骨盆到頸部計算；與朝向相機的方向夾角在 40° 以內或大於 140° 時，分別描述俯拍或仰拍的強烈縮短效果，要求人物不前傾、後仰或抬低頭看鏡頭。

臉部偏離相機至少 30° 且仍可見時，依世界座標的仰角描述頭部：絕對值小於 12° 就保持水平、平視前方，否則寫出抬頭或低頭角度，記入 `measurements.face_elevation_deg`，保留原有 `face_direction_camera`。畫面方向只用左側或右側，視線跟隨頭部、不看鏡頭，不再用畫面上下或斜向描述頭部。`measurements.limb_screen_gaps` 記錄肩根、髖根投影的右減左水平間距與人物寬度的比例；兩組同號且各至少達 4% 時，加入「畫面左右」說明她自己的左右手腳各在哪一側，方向不一致或重疊則省略。

使用玩家視角、yaw 偏離預設超過 30° 或 pitch 偏離超過 20° 時，主提示會移除姿勢說明中含「鏡頭」的子句。姿勢參考圖的說明後，也會立即附上同樣過濾的「姿勢真值」，保留其他姿勢與重心敘述。姿態階段以草圖當圖 1 時會自動帶入；融合與最終階段用 `--camera-sketch` 指向原始 PNG，搭配同一個 `--pose-preset`，驗證預設與 SHA-256 後帶入描述、姿勢參考圖並記錄相機。

「腳的位置」句子由 3D 幾何算出，說明腳底、前腳掌或腳跟著地、離地高度、著地腳的腳尖內外轉、承重腳與腳踝間距；離地腳不描述腳尖方向，雙腳離地則描述騰空高度。兩種投影都保存 `measurements.feet` 與 `foot_text`，透視提示在姿勢真值後帶入，俯仰絕對值至少 30° 時另提醒以文字的著地方式與腳距為準。其他身體部位距地面 3 公分內的跪姿、坐地、躺姿、手撐地等姿勢省略整句，騰空除外；腳背或腳側著地的腳省略個別描述。

```bash
python3 scripts/character_assets.py prepare --stage fuse --pose-preset prone-elbows --camera-sketch project/blueprints/prone-perspective.png --image project/assets/pose/prone-v1/image.png --image project/assets/body/body164-v1/image.png --out project/jobs/fuse-prone.json
python3 scripts/character_assets.py prepare --stage final --pose-preset prone-elbows --camera-sketch project/blueprints/prone-perspective.png --image project/assets/fused/prone-v1/image.png --image project/assets/clothing/outfit-v1/image.png --image project/assets/face/character-v1/image.png --style keep --out project/jobs/final-prone.json
```

影像模型容易逐步減弱透視，俯仰角超過約 60° 時尤其容易被畫得較平，因此高、低機位實務上以絕對俯仰角 60° 以內為宜。每個階段都要對照原始草圖的機位、前後遮擋與近大遠小，確認後再繼續。

### 固定世界光源

像把一盞燈固定在屋頂，相機繞人走時燈不會跟著搬家。以 2026-12-11 的 12 視角測試為例，每張都傳入 `--light yaw=60,elevation=10`，讓所有視角共用同一個太陽，而不是各自在人物背後放一顆。

`pose-sketch` 的透視模式（`--camera distance=...` 或 `--viewer`）及 `pose-views` 支援 `--light yaw=<角度>,elevation=<角度>`；兩個值都必填，yaw 為 −180～180°、elevation 為地平線以上 1～90°。yaw 與相機相同：光源位於相同 yaw 相機所在的世界方向，朝向光源的單位向量是 `(-sin(yaw)cos(elevation), sin(elevation), cos(yaw)cos(elevation))`。同一場景的每個視角都必須傳相同值，只改相機。

```bash
python3 scripts/character_assets.py pose-sketch --preset stand-hand-hip --camera yaw=15,pitch=8,distance=230,lens=35 --light yaw=60,elevation=10 --out project/blueprints/hip-sun.png
python3 scripts/character_assets.py pose-views --preset stand-hand-hip --light yaw=60,elevation=10 --out-dir project/blueprints/hip-sun-views
```

JSON 另存 `light`、`light_text` 與 `measurements.light`，依每個機位描述光源入鏡、受光面及影子方向與長度。`prepare --stage final --camera-sketch ...` 才在 `camera_text` 後加入 `light_text`，並記錄於 `job.camera`；姿態與融合階段維持純白攝影棚。未指定 `--light` 時，PNG、metadata 與提示不變；正交草圖不可指定光源。

## 選用：以 API 或 CLI 渲染 job

`render` 是選用步驟。`prepare`、底稿繪製與 `register` 都不需要後端或金鑰；job JSON 仍可交給任何支援參考圖的生圖工具。

```bash
python3 scripts/character_assets.py render --job project/jobs/face-v1.json --out project/outputs/face.png --backend openrouter
python3 scripts/character_assets.py render --job project/jobs/face-v1.json --out project/outputs/face.png --backend openai --model gpt-image-2.6-sunburst --env-file /path/to/credentials --timeout 180
```

| `--backend` | 預設模型 | 金鑰／帳號 |
|---|---|---|
| `openrouter` | `google/gemini-nano-banana-3` | `OPENROUTER_API_KEY` |
| `openai` | `gpt-image-2.6-sunburst` | `OPENAI_API_KEY` |
| `gemini` | `gemini-nano-banana-2.1` | `GEMINI_API_KEY` |
| `codex` | 沿用本機 CLI 預設 | 使用這台電腦已登入的 Codex 帳號，不傳 API 金鑰；以不詢問核准、低推理強度執行 `codex exec` |
| `agy` | 沿用本機 CLI 預設 | 使用這台電腦已登入的 agy 帳號，不傳 API 金鑰 |

`--model ID` 可覆寫模型。API 金鑰優先取自環境變數；缺少時，`--env-file PATH` 只讀取所選後端需要的那一個 `KEY=VALUE`，忽略空白行與註解，移除成對引號，不匯出或修改環境變數。CLI 後端忽略此選項。`--timeout SEC` 預設為 API 300 秒、CLI 900 秒。

執行前會檢查每張參考圖是否存在、SHA-256 是否相符，再依 `index` 遞增送出，使用 job 原文提示詞與畫幅。API 後端將參考圖與提示詞送到所選服務；CLI 後端透過本機已登入的帳號使用內建生圖工具。請先確認這些圖片與提示詞可提供給該服務或帳號。

成功時會建立父資料夾，保存第一張圖片為 PNG，並印出輸出路徑；既有輸出或 sidecar 都不覆寫。`face.png` 對應 `face.render.json`，記錄後端、模型、含本機時區偏移的 ISO 8601 時間、job 路徑、依序排列的參考圖與雜湊、輸出 SHA-256、像素尺寸與檔案大小、HTTP 狀態、服務回傳的用量／費用，以及拒絕或錯誤原因。CLI 也記錄最後回覆；未指定模型時記為 `null`，代表使用 CLI 預設。後端執行失敗也會留下紀錄，金鑰會遮蔽。

結束碼 `0` 表示成功，`2` 表示參數、輸入或執行錯誤；`3` 表示後端拒絕、安全機制阻擋或沒有回傳圖片，原因印在 stderr。成圖比例偏離 job 超過 3% 時保留圖片、在 stderr 警告並記入 sidecar，後續仍須檢查圖片並以 `register` 歸檔。

codex 後端若把圖片存到 Codex 自己的資料夾而非指定路徑，`render` 會到 `~/.codex/generated_images/<session id>/` 尋找，複製唯一一張新增的 PNG，並在 sidecar 記錄 `recovered_from`。

## 測試

```bash
python3 -m unittest discover -s tests -v
```

## Codex 實跑

第二輪改用全新的虛構成年男性與 175 cm 本機底稿，共生成 15 張圖，包含一次重試。三張採用成圖涵蓋兩套穿搭與一次換髮。臉卡去除了毛帽和耳機，三張成圖都保留左手握著收起的傘、傘尖接地。換衣首張把右手放進牛仔褲口袋，補寫口袋位置後才恢復成飛行外套口袋，換髮版也沿用這段補充。頭部角度、腳位和疤痕清晰度仍有偏移，雨天街景也沒有清楚的斑馬線。第一輪實跑（含失敗圖）與第二輪各階段判定都記在 [docs/test-run.md](docs/test-run.md)。

![第二輪完整實跑：四張新來源、175 cm 底稿、資產卡、兩套持傘且傘尖接地的穿搭，以及換髮版](docs/images/pipeline-contact-sheet.jpg)

## 限制與來源

- 這是模型無關的工作流程原型。Blender 腳本、人體關鍵點自動評分和完整介面可依使用平台擴充。
- 身分、體型、姿態與服裝仍需逐張檢查。
- 整套流程整理自弎水的文章，包括分開建立臉、服裝、身材、姿勢四張卡，以及固定比例的人體底稿。本 repo 的程式、提示詞和測試都是從頭寫的。本專案尚未獨立重現文章中的測試結果。[給 AI 生圖加上確定性](https://x.com/vastxie/status/2130306833642557548)

## 授權

[MIT](LICENSE)

## 範例：插畫角色轉成寫實模特

從一個原創插畫角色到最後的成圖，一共生了 4 張圖。第一張臉卡還是插畫風格，多加一句話才變成寫實照片，再加一句換了新髮型。人臉階段現在可用 `--style photoreal` 和 `--hair` 指定這兩項要求。她的服裝做成服裝卡，融合卡直接沿用第一輪實跑的那張，所以走路的姿勢和手上的咖啡杯都保留下來。

![臉卡、服裝卡、沿用的融合卡，以及在機場航廈的成圖](docs/images/office-showcase.jpg)

## 範例：插畫角色畫成橫幅 CG

這次先生成三張來源圖，將一名原創成年女性畫成 16-bit 像素角色，再依序建卡，完成雨後黃昏書店街的直幅與橫幅 CG。臉卡用 `--style keep` 移除毛帽和有線耳機，保留棕髮、深棕色眼睛與本人右眼下的痣；兩張成圖分別使用 `--style keep --aspect 2:3` 和 `--style keep --aspect 3:2`。橫幅呈現更多街景，人物仍維持右手握杯、左手抓背帶的行走動作，雙腳也完整入鏡。姿態卡首張變成平滑 3D 灰模，補寫像素畫要求後重試一次才通過，身材與融合階段也有補上風格描述。裙長、抬頭角度與腳位仍有偏移，兩張成圖的店面配置也不同。

![像素畫來源、164 cm 底稿、資產卡、姿態卡失敗與重試、直幅成圖，以及橫幅 CG](docs/images/illustrated-cg-demo.jpg)

## 範例：同一個姿勢換不同視角

虛構角色 Mia 穿黑色羊毛大衣、灰色高領毛衣、百褶裙和短靴，套用三個不同類別的預設：`stand-hand-hip`、`seiza` 和 `sit-hug-knees`。`pose-views --view standing-down --view floor-level` 從兩個機位畫出每個姿勢：一個是玩家站著往下看，一個是貼近地面往上看。每個視角都從姿態卡、融合卡一路跑到成圖。`prepare` 自動帶入機位描述，融合與最終階段再用 `--camera-sketch` 沿用同一段描述。透過 OpenRouter 呼叫 `google/gemini-nano-banana-3` 共 18 次，全部一次成功，花費約 1.26 USD。每張成圖都保留了草圖的機位。站姿從地面往上看的縮短效果最明顯：前景的靴子很大，頭部在天空前顯得很小。`seiza` 的低機位比較接近平視，`sit-hug-knees` 的高機位則把抱膝畫成了蹲坐。

![三個姿勢分別從站立玩家視角與地面視角畫出的透視草圖與成圖](docs/images/perspective-views.jpg)

## 範例：同一個姿勢的 12 個視角

這次測試先用文字生成一名原創動漫角色：銀色低馬尾、齊瀏海、紫色眼睛、本人左眼下有痣，穿深綠色風衣、米白色高領毛衣、黑色長褲與棕色短靴。姿勢使用 `stand-hand-hip`，場景是黃昏的屋頂露台。圖片於 2026-12-11（Asia/Taipei）透過 `render` 指令的 codex 後端生成。

各視角只改相機設定。八張環繞視角的 yaw 依序為 15、60、105、150、-165、-120、-75、-30，固定 pitch 8°、距離 230 公分、焦段 35 mm。最後四張固定 yaw 15：

| Pitch | 距離（公分） | 焦段（mm） |
|---|---:|---:|
| 45° | 200 | 28 |
| 75° | 190 | 24 |
| -30° | 180 | 24 |
| -50° | 150 | 24 |

所有視角都加上 `--light yaw=60,elevation=10`，把夕陽固定在人物右前方、離地平線 10° 的位置。第一輪沒有指定光源，8 張環繞視角每張都把夕陽畫在人物背後，影子也幾乎都往畫面左側倒；指定光源後只重跑最終階段，灰模沿用第一輪的結果。

![修正前後：同樣 3 個視角在未指定光源與固定光源時的太陽與影子](docs/images/fixed-light.jpg)

![同一個姿勢的 12 個視角：黃昏屋頂露台成圖](docs/images/twelve-views.jpg)

![同樣 12 個視角的灰模姿態卡](docs/images/twelve-views-mannequins.jpg)

以下以其中一張背面視角為例，請先在指定路徑備妥臉卡與服裝卡。這次姿態卡已符合目標體型，直接作為最終階段的圖 1，執行紀錄需註明跳過融合的原因。每張草圖也會產生同名 JSON 與同方向姿勢參考圖，供 `prepare` 讀取，請一起保留。

```bash
python3 scripts/character_assets.py pose-sketch --preset stand-hand-hip --camera yaw=-165,pitch=8,distance=230,lens=35 --light yaw=60,elevation=10 --out project/blueprints/hip-yawm165.png
python3 scripts/character_assets.py prepare --stage pose --pose-preset stand-hand-hip --image project/blueprints/hip-yawm165.png --out project/jobs/hip-yawm165-pose.json
python3 scripts/character_assets.py render --backend codex --job project/jobs/hip-yawm165-pose.json --out project/outputs/hip-yawm165-pose.png
python3 scripts/character_assets.py prepare --stage final --pose-preset stand-hand-hip --camera-sketch project/blueprints/hip-yawm165.png --image project/outputs/hip-yawm165-pose.png --image project/assets/clothing/rooftop-v1/image.png --image project/assets/face/rooftop-v1/image.png --style keep --scene '黃昏的城市屋頂露台' --out project/jobs/hip-yawm165-final.json
python3 scripts/character_assets.py render --backend codex --job project/jobs/hip-yawm165-final.json --out project/outputs/hip-yawm165-final.png
```

固定光源後，12 張都沒有把太陽畫進畫面，影子方向跟著相機改變：yaw 15 往遠處偏右，yaw 150 往畫面左側，yaw -120 逆光時朝鏡頭延伸。順光的 yaw 60 影子應該大半被人物擋住，成圖仍往右後方露出一段；逆光那張的影子也略偏右。

八張環繞視角都把手留在正確的髖側，背面不露臉、側面保留側臉。灰模看得到右腳跟抬起，成圖穿上粗跟短靴後大多看不出來。要求 pitch 75° 的成圖，目測約剩 55°，灰模也仍稍微彎腰；pitch -50° 的灰模則有一點抬頭。這些是影像模型的輸出偏移，FK 姿勢本身沒有改動。有一張因為圖片存到 Codex 自己的資料夾而重試；`render` 現在會依後端章節所述回收這種輸出。
