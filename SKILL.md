---
name: character-image-consistency
description: Build reusable face, outfit, body and pose cards for AI characters, virtual models, outfit swaps, pose changes, character sheets and video pre-production. Use the Python CLI to draw body blueprints, sketch any of 286 built-in poses, place 2 to 16 people in one group scene, prepare jobs and archive assets. Use an image generation tool that accepts reference images to render the cards and final images.
---

# AI 人物一致性生成 Skill

## 目標

將人臉、穿搭、體型、姿勢獨立成可重複使用的資產。最後先融合體型與姿勢，再依序提供三張圖給生圖模型，避免多張參考圖互相競爭。此流程只能提高一致性，不能保證每張圖精確一致。

本 Skill 分成「姿勢產圖」與「多視角」：前者依序建立資產與成圖，後者補上透視機位、玩家視角及幾何描述；工作區與渲染工具共用。

## 執行前

- 確認使用者有權使用人物與服裝參考圖。不得擅自把個人照片送到未經同意的外部服務。
- 確認工作目錄、目標身高及比例、人物來源、服裝來源、姿勢來源，以及生圖工具是否能以指定順序接收多張圖。
- 使用者已提供或已有經確認的資產直接重用，不重複生成。若僅有文字，可先以工具生成來源圖，經使用者確認後再建卡；不要假裝已有照片。
- 所有指令從 Skill 根目錄執行；若在其他目錄，使用 `scripts/character_assets.py` 的絕對路徑。Python 3.10+，依賴 `requirements.txt`。
- 沒有可用生圖工具時，仍可產生幾何底稿、Prompt 和 job JSON；明確告知尚未完成渲染，不假造輸出檔或宣稱成功。

## 1. 建立工作區

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 scripts/character_assets.py init ./project
```

也可用 uv 執行。其餘 CLI 指令可沿用同一個前綴。

```bash
uv run --with 'Pillow>=10.0,<13' python3 scripts/character_assets.py init ./project
```

工作區保存原始參考資料、幾何底稿、生成任務及獨立資產。每張資產具有唯一 ID（例：`alice-v1`），以新 ID 迭代，不覆蓋既有資產。

## 姿勢產圖

一般執行順序為第 1 節建立工作區 → 第 2 節建卡並逐張歸檔 → 第 3 節融合 → 第 4 節最終生成 → 第 5 節驗收 → 第 7 節交付。每個 job 可使用文末「共用工具」的 `render`，或交給其他可依序接收參考圖的工具。多視角只在需要改變機位時插入建卡之前。

### 2. 建立四張獨立資產卡

使用 `prepare` 產生 job JSON；參考圖的 `--image` 參數順序不可更動。讀取 JSON 內的 `prompt`、`aspect_ratio` 與 `references`，傳給可用的生圖工具。收到真實輸出檔後，進行人工或視覺模型檢查；再用 `register` 保存，並將 job 一併附上以保存血緣。

| 階段 | `--stage` | 參考圖順序 | 輸出資產 | 比例 |
|---|---|---|---|---|
| 人臉 | face | 人物照片 | face | 2:3 |
| 服裝 | clothing | 穿搭照片 | clothing | 1:1 |
| 身材 | body | Python 三視圖底稿 | body | 1:1 |
| 姿勢 | pose | 全身姿勢照、3D 姿勢圖或預設草圖 | pose | 依預設，未指定時 2:3 |
| 融合 | fuse | 姿態卡、身材卡 | fused | 依預設，未指定時 2:3 |
| 最終生成 | final | 融合卡、服裝卡、人臉卡 | final | 依預設或 2:3，可用 `--aspect` 覆寫 |

#### 2.1 人臉及服裝

```bash
python3 scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --out project/jobs/face-v1.json
python3 scripts/character_assets.py prepare --stage clothing --image project/sources/outfit.jpg --out project/jobs/clothing-v1.json
```

人臉階段預設為 `--style keep`，沿用來源風格與髮型。若來源是動漫、像素畫或其他插畫，而最終目標是寫實人物，建臉卡時就加上 `--style photoreal`，要求呈現成年真人，保留身份特徵、眼型、妝容與髮色，改用自然膚質、真實人體結構與攝影光線。

要換髮型時，用 `--hair` 自由描述新髮型。它會取代來源髮型並保留髮色；未在描述中點名的帽子與髮飾會移除。例如將插畫人像轉為寫實，並改成及肩層次短髮與八字瀏海：

```bash
python3 scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --style photoreal --hair 'shoulder-length layered bob with curtain bangs' --out project/jobs/face-v2.json
```

兩個選項可分開使用，也會記錄在 job 的 `style` 和 `hair`。省略 `--hair` 時保留來源髮型。來源有必須保留的髮飾時，在 `--hair` 點名款式、顏色和位置。

人臉卡檢查身份特徵、髮型、正面光與乾淨背景；服裝卡檢查可見單品、材質、正背展示、鞋包飾品。未拍攝的背面及被遮住的單品是推測，請勿當作已確認的真實資訊。需要精確背面時，先取得額外來源，製成一張明確的服裝參考拼圖再進行此步。

#### 2.2 人體幾何底稿與身材卡

複製 `examples/body_164.json` 或 `examples/body_175.json` 後，根據使用者提供的實際參數調整。所有 `*_w` 欄位為正面寬度、`*_d` 為側面厚度（單位 cm），不是圍度；不得直接把三圍數字當作寬度。未提供者使用示意預設值，需告知使用者。

```bash
python3 scripts/character_assets.py blueprint --spec examples/body_164.json --out project/blueprints/body164.png
python3 scripts/character_assets.py prepare --stage body --image project/blueprints/body164.png --body-label '164cm，依三視圖' --out project/jobs/body-v1.json
```

Python 會產生 1254×1254 PNG 與同名 JSON；三視圖共用 6.15 px/cm 與 y=1192 腳底線。這只是標準化二維幾何，不是可保證準確的三維人體模型。生圖後仍須檢查三視圖高度、頭身比、肩腰臀、腿長及側面厚度；像素比例不能證明輸出真人的絕對身高。

#### 2.3 姿態卡

```bash
python3 scripts/character_assets.py prepare --stage pose --image project/sources/pose.jpg --props '右手在下胸前握住直立的白色無品牌外帶咖啡杯，手指貼住杯身' --out project/jobs/pose-v1.json
```

姿勢來源可以是已獲授權的全身照片或 Blender 等工具產出的白模圖。此 Skill 不包含 Blender rig 或 Blender 自動化。來源須清楚顯示肢體、腳底及互動位置。

動作有用到道具時，以 `--props` 描述實物、角色用哪一隻手、持物高度和接觸方式。姿態卡用素灰色無品牌替代物保留道具形狀和握持接觸面。省略 `--props` 時會使用預設附帶的道具描述。未指定預設或預設未附帶道具時，提示詞沿用圖 1 的手勢與接觸位置。

##### 沒有姿勢照片時

姿勢庫有 17 類共 286 個預設。先用 `poses` 看全部預設，或用 `--category` 篩選。`pose-sheet` 會把草圖排成圖鑑。選定 ID 後用 `pose-sketch --preset` 畫單張草圖，可加 `--spec` 讀取身材規格 JSON。準備姿態卡 job 時，把草圖傳給 `--image`，並用 `--pose-preset` 指定同一個 ID。

```bash
python3 scripts/character_assets.py poses
python3 scripts/character_assets.py poses --category sitting
python3 scripts/character_assets.py pose-sheet --out project/blueprints/pose-library.png
python3 scripts/character_assets.py pose-sketch --preset sit-chair --spec examples/body_164.json --out project/blueprints/sit-chair.png
python3 scripts/character_assets.py prepare --stage pose --pose-preset sit-chair --image project/blueprints/sit-chair.png --out project/jobs/pose-sit-chair.json
```

草圖是簡化的正向運動學（FK）骨架的二維投影，只供姿勢與機位參考，無法當作精確的三維模型。較深的肢體離鏡頭較遠，頭部前方的深色楔形指向臉的朝向。灰色方塊表示支撐物，可為座面（`seat`）、牆（`wall`）或墊子（`mat`）。手持道具以灰色球體、桿或方盒表示。`office`、`daily` 等類別提到的桌子、欄杆和抽屜不畫在草圖上，由預設的 `description` 寫明物件與高度。新增預設時不要在 `description` 寫閉眼或微笑，否則人台會長出五官；表情在成圖階段用 `--face-details` 指定。`interaction` 類只畫一個人，對方由多人同框流程或成圖的 `--scene` 帶入。趴姿和躺姿用 3:2 橫幅。

需要透視機位、玩家視角或多張視角時，先依下方「多視角」建立草圖，再回到本節準備姿態卡；融合與最終階段沿用同一個 `--camera-sketch`。

#### 2.4 資產歸檔（範例）

以下指令必須等對應的生圖工具實際輸出 `project/outputs/face.png` 才能執行。其餘階段同理。

```bash
python3 scripts/character_assets.py register --workspace project --kind face --id alice-v1 --file project/outputs/face.png --job project/jobs/face-v1.json
```

`register` 驗證圖片格式。附上 job 時，也會檢查階段、資產種類、參考圖數量、編號、角色順序、雜湊和輸出畫幅。歸檔後的 `review_status` 預設為 `pending_visual_review`，視覺判定另記在第 7 節的執行紀錄。

### 3. 身材＋姿態融合

不要將四張資產卡直接一同輸入最終生成。先執行：

```bash
python3 scripts/character_assets.py prepare --stage fuse --image project/assets/pose/walking-v1/image.png --image project/assets/body/body164-v1/image.png --body-label '164cm' --props '右手在下胸前握住直立的白色無品牌外帶咖啡杯，手指貼住杯身' --out project/jobs/fuse-v1.json
```

圖 1 決定動作、頭部轉向與俯仰、視線方向、機位和腳掌落點。圖 2 提供目標身材比例。沿用姿態階段的 `--props` 描述，讓融合卡保留同一件灰色替代物，以及持物的手、高度和接觸面。

若姿態卡來自內建預設，融合時加上同一個 `--pose-preset`。融合 job 會沿用預設的畫幅，並要求保留灰色支撐物與接觸點。以下範例沿用 `sit-chair`，請先備妥已歸檔的姿態卡和身材卡。

```bash
python3 scripts/character_assets.py prepare --stage fuse --pose-preset sit-chair --image project/assets/pose/sit-chair-v1/image.png --image project/assets/body/body164-v1/image.png --out project/jobs/fuse-sit-chair.json
```

輸出須為單一人物的全身灰模。比對身材、姿勢及透視，確認後以 `--kind fused` 歸檔。若姿態卡已符合目標體型，可直接用它作為最終階段的圖 1，並記錄跳過融合的原因。

### 4. 最終生成

最終階段預設為 `--style photoreal`。插畫或遊戲美術用 `--style keep`，讓圖 3 人臉卡決定皮膚、頭髮、布料與道具的風格。使用同一個 `--pose-preset` 時，畫幅沿用預設，未指定預設時用 2:3。`--aspect` 僅限 `final`，可用 `2:3`（直幅）、`3:2`、`16:9`（橫幅）或 `1:1`（方形）覆寫。橫幅會擴展兩側場景，保留姿勢、機位與接觸點，不拉伸人物。

```bash
python3 scripts/character_assets.py prepare --stage final --image project/assets/fused/body164-walking-v1/image.png --image project/assets/clothing/dress-v1/image.png --image project/assets/face/alice-v1/image.png --body-label '164cm' --outfit-details '米白洋裝、平底鞋' --face-details '自然髮型' --scene '純白攝影棚、自然柔光' --props '右手在下胸前握住直立的白色無品牌外帶咖啡杯，手指貼住杯身' --out project/jobs/final-v1.json
```

橫幅場景的主角用 `--shot medium`（大腿中段以上）或 `--shot close`（胸口以上），讓臉部有足夠的像素。預設 `--shot full` 為全身。中景與近景仍以圖 1 決定姿勢與機位角度，不能搭配 `--camera-sketch`；驗收時「全身可見」與腳掌落點改查實際入鏡的部分。

最終參考順序固定為**融合姿態白模 → 服裝卡 → 人臉卡**。圖 1 決定頭部轉向、俯仰、視線方向、機位和腳掌落點。圖 2 提供服裝，圖 3 提供臉部特徵和髮型，使用 `--style keep` 時也決定整體風格。沿用同一段 `--props`，讓成圖依描述畫出道具，取代灰色替代物並維持原來的握持位置。

預設的灰色支撐物在成圖階段會改為符合場景的實物。例如 `sit-chair` 的灰色座塊可在咖啡店場景中畫成椅子，臀部仍要落在椅面上。

```bash
python3 scripts/character_assets.py prepare --stage final --pose-preset sit-chair --image project/assets/fused/body164-sit-chair-v1/image.png --image project/assets/clothing/dress-v1/image.png --image project/assets/face/alice-v1/image.png --scene '咖啡店靠窗座位' --out project/jobs/final-sit-chair.json
```

#### 4.1 將 job 送給生圖工具

- **OpenAI Images API（2026-12-09 實跑涵蓋原有 110 個姿勢預設）**。以 `multipart/form-data` 送 `POST /v1/images/edits`，欄位為 `model`、`prompt`、`size`，並依 `references[].index` 由小到大為每張參考圖各附一個 `image[]`。依 job 的畫幅設定 `size`，對應為 2:3 → `1024x1536`、3:2 → `1536x1024`、1:1 → `1024x1024`、16:9 → `1536x864`。解碼 `data[0].b64_json` 並保存原圖。紀錄請求送出的模型名稱及回應標頭 `x-request-id`。API 金鑰放在環境變數或 Git 忽略的 `.env`，不得印出金鑰。
- **Codex 內建生圖（本次實跑已驗證）**。將 `job.prompt` 傳入 `prompt`，依 `index` 升序取出 `references` 的 `path`，作為 `referenced_image_paths` 的圖檔清單。畫幅只寫在提示詞裡。工具會自行保存全尺寸 PNG，將該檔原樣複製到 `project/outputs/`。工具未揭露底層模型，執行紀錄填工具名 `image_gen__imagegen`。
- **OpenRouter Chat Completions 搭配影像模型（2026-12-09 另行驗證）**。送出一則 user 訊息，`content` 先放提示詞文字，再依 `index` 升序放入各張參考圖的 `image_url` part。設 `modalities: ["image","text"]`，並將 job 的比例填入 `image_config.aspect_ratio`。從 `choices[0].message.images` 取出影像。
- **其他工具（未驗證）**。確認工具能依序接收所有參考圖，查明畫幅如何指定，保存原始輸出，並記錄實際工具與它揭露的模型名稱。若工具接不了所需張數，先回報限制。
- 透視草圖的 `-grid.png` 只供人工檢查，不要當作參考圖傳給生圖工具。

### 5. 驗收及局部重試

每一個階段先檢查再繼續。人臉卡須符合要求的風格與髮型：`photoreal` 應呈現成年真人、自然膚質與攝影光線，不殘留線稿、像素化或插畫陰影；`--hair` 須取代原髮型，保留髮色，且只出現描述中指定的帽子與髮飾。省略選項時，對照來源風格與髮型。若不符，先重建臉卡再供後續階段使用。

姿勢庫實跑的姿態卡依草圖驗收。姿勢、左右肢體位置、接觸點和機位所在的那一側都要吻合。頭部角度相差約 30 度以內可接受，側臉只有人台雕塑般的鼻形輪廓也可接受。出現眼睛或頭髮即不通過。原本應露出臉的姿勢，如果臉貼地或埋在前臂間而看不到，也不通過。

使用手勢預設時，對照預設的 `description`，確認姿態卡是哪一隻手做出手勢、手指的形狀，以及手勢的位置。

最終圖片逐項驗收：

| 檢查 | 要點 | 失敗處理 |
|---|---|---|
| 身份 | 臉型、五官、髮型與已驗收人臉卡一致 | 強化身份限制，必要時重建臉卡 |
| 服裝 | 所有已確認單品、印花、鞋包、配件 | 修正服裝卡或增加清楚參考 |
| 身材 | 頭身比、肩腰臀、肢體比例符合 | 重建身材底稿或融合卡 |
| 動作與機位 | 對照圖 1 的腳掌落點、相機位置與角度、頭部轉向、俯仰及視線 | 修正姿態卡或融合卡 |
| 相機與透視 | 對照原始草圖的俯仰、前後遮擋與近大遠小，避免逐階段變平 | 確認相機描述有帶入，融合及最終階段沿用 `--camera-sketch`，從最早偏移的階段修正 |
| 道具 | 灰色替代物和最終實物都在指定的手上，維持持物高度、握法和手指接觸面 | 確認三階段使用同一段 `--props`，從接觸最早偏移的階段修正 |
| 支撐物 | 姿態卡與融合卡保留灰色支撐物及原有接觸點，成圖換成符合場景的實物 | 檢查是否沿用同一個 `--pose-preset`，從支撐物或接觸最早偏移的階段修正 |
| 畫面 | 全身可見、無多餘肢體、無白模材質 | 修正最終 Prompt 或局部編輯 |

換衣後，將新舊成圖與圖 1 對照。檢查前後腳的落點和腳跟是否離地、相機位置與角度，以及頭部轉向、俯仰和視線。

先修正有問題的資產。一般單階段最多嘗試 2 次額外生成，有額外成本時依使用者授權。`register` 若因畫幅不符而拒收，保留原始輸出，在剩餘次數內重試。額度用完後，將該檔留在 `outputs/`，並在交付時註明畫幅不符、未歸檔。

視覺驗收仍不合格時，交付現有結果、說明差異並請使用者決定。身份相似度或身高只能在有證據時報數值。若有人體關鍵點工具，可比較相同機位的比例，並註明透視與遮擋的影響。

### 5.1 多人同框

一張圖有 2 到 16 個人時，不要把每個人的卡一次全部交給最終階段。先照第 2 到 4 節替每個人做好融合卡和單人成圖（以下稱定裝圖），逐一驗收，再排站位、合成群體人台，最後成圖。定裝圖用同一個姿勢、純白背景，建議加 `--shot medium` 讓臉夠大；手臂伸得遠時用 `--aspect 3:2`。

| 階段 | 指令 | 參考圖順序 | 歸檔 |
|---|---|---|---|
| 站位草圖 | `group-sketch` | 無 | 不歸檔 |
| 群體人台 | `prepare --stage group` | 站位草圖，再依序放每個人的融合卡 | `--kind group` |
| 群像 | `prepare --stage group-final` | 群體人台，再依序放每個人的定裝圖 | `--kind final` |

例如三個人的群像用 4 張參考圖：群體人台 1 張，加上每人 1 張定裝圖。這樣四個人也只要 5 張，2026-12-28 實測 Codex 內建生圖一次最多收 5 張。人物順序就是 `group-sketch` 裡 `--person` 的順序，三個指令都要一樣。

```bash
python3 scripts/character_assets.py group-sketch --person 'id=ann,preset=phone-call,x=-72,turn=40,spec=examples/body_175.json' --person 'id=bea,preset=coffee-hold,x=-14,z=45,turn=42' --person 'id=cam,preset=stand-point,x=92,turn=12' --shot medium --out project/blueprints/trio.png
python3 scripts/character_assets.py prepare --stage group --image project/blueprints/trio.png --image project/assets/fused/ann-v1/image.png --image project/assets/fused/bea-v1/image.png --image project/assets/fused/cam-v1/image.png --out project/jobs/group-trio.json
python3 scripts/character_assets.py prepare --stage group-final --style keep --group-sketch project/blueprints/trio.png --image project/assets/group/trio-v1/image.png --image project/assets/final/ann-v1/image.png --image project/assets/final/bea-v1/image.png --image project/assets/final/cam-v1/image.png --person-notes 'ann=戴著眼鏡，正在講電話' --scene '傍晚的辦公室' --out project/jobs/final-trio.json
```

- `x` 是左右位置，往畫面右側為正；`y` 是台階高度；`z` 是前後位置，往鏡頭為正，單位都是公分。`turn` 是身體轉向，往畫面右側為正，省略時沿用姿勢圖鑑裡的角度。
- `--shot` 和 `--aspect` 在站位草圖就決定，後面兩個階段會沿用。`--camera` 的欄位與「透視與視角」相同，預設是俯角 4 度、距離 420 公分、50mm。
- 每個人台有自己的代表色，用來分辨定裝圖該給誰，成圖不會保留。
- 兩人相距不到 30 公分、頭部在畫面上重疊過多，或頭被前面的人擋住時，指令會拒絕。手被別人擋住時不會報錯，請自己看草圖。
- `--person-notes id=文字` 補充單一人物的細節，例如體型、眼鏡或表情。群體階段不接受 `--hair`、`--props` 等單人選項。
- 驗收時逐一檢查：人數與左右順序、每隻手屬於誰、頭部角度有沒有轉得比草圖更側、每張臉是否與自己的臉卡和定裝圖相符，以及眼鏡、髮飾和衣服有沒有戴到別人身上。
- 生圖工具必須收得下全部參考圖。上限不足時先回報，不要自行拼圖或刪減。

#### 5 到 16 人的大合照

一張圖最多同時交 4 個人的卡片，所以大合照要分批換裝。

1. 用 `group-sketch` 把所有人排進同一張草圖。後排加 `y` 站上台階，前排改用蹲姿或跪姿，臉才不會被擋住。穿裙子的人不要用深蹲。
2. `prepare --stage group` 只放站位草圖一張，不放融合卡。
3. 第一輪 `group-final` 用 `--dress` 列出最多 4 個人。其他人保持單色人台，`--scene` 也在這一輪決定。
4. 之後每一輪把上一輪的成品當圖 1，用 `--done` 列出已經換好的人，用 `--dress` 列出這一輪的人。另外用 `--group-image` 附上最初的群體人台，它不會傳給生圖工具，只供歸檔檢查。
5. 先畫後排，再畫前排，主角留到最後一輪，被重畫的次數才最少。

```bash
python3 scripts/character_assets.py prepare --stage group --image project/blueprints/photo.png --out project/jobs/group-photo.json
python3 scripts/character_assets.py prepare --stage group-final --style keep --group-sketch project/blueprints/photo.png --dress eli,fay,gus,hal --image project/assets/group/photo-v1/image.png --image project/assets/final/eli-v1/image.png --image project/assets/final/fay-v1/image.png --image project/assets/final/gus-v1/image.png --image project/assets/final/hal-v1/image.png --scene '晴天的廣場' --out project/jobs/photo-pass1.json
python3 scripts/character_assets.py prepare --stage group-final --style keep --group-sketch project/blueprints/photo.png --group-image project/assets/group/photo-v1/image.png --done eli,fay,gus,hal --dress ann,bea,cam,dan --image project/assets/final/photo-pass1/image.png --image project/assets/final/ann-v1/image.png --image project/assets/final/bea-v1/image.png --image project/assets/final/cam-v1/image.png --image project/assets/final/dan-v1/image.png --out project/jobs/photo-pass2.json
```

大合照裡的臉很小，可以直接用角色的多角度設定圖代替定裝圖，不必為每個人重做整套卡片。每一輪畫完都要用 `register --job` 歸檔。它會比對代表色與上一輪的成品，該換的人沒換、還沒輪到的人先被換掉，或畫好的人被明顯重畫，都會拒絕並列出名字。被拒絕就重畫這一輪，不要拿錯的圖接著畫。這項檢查不看臉像不像，長相、背景和取景仍要自己比對。

### 6. 重用策略

- 換衣服時沿用臉卡、融合姿態卡和 `--props`，換上新的服裝卡。生成後比對腳掌落點、機位和頭部角度。
- 換動作時保留臉、衣、身材卡。選另一個姿勢預設或換一張姿勢來源，建立新姿態卡後重新融合。
- 換體型：保留臉、衣、姿態卡，建立新身材卡，重新融合。
- 重生成同類場景時，沿用 `--scene` 可再次要求同類街景與光線，背景配置會重新生成。若要保持同一背景，應以原成圖為底做局部編輯，完成後逐處比對背景。
- 換場景時沿用三張最終參考圖，更新 `--scene`。機位也要改時，重新建立姿態卡。

### 7. 交付

交付已完成的資產、job JSON、原始或幾何參數、最終圖和執行紀錄。模型名稱以工具揭露的資訊為準。標註待審查的圖、缺失資料及未執行的階段。`prepared_not_generated` 表示 job 已備妥、尚未生圖。

執行紀錄範例（路徑相對於 `project/`）

| 項目 | 紀錄 |
|---|---|
| 工具 | Codex `image_gen__imagegen` |
| 實際傳入順序 | 1. `assets/fused/mia-fused-v1/image.png` → 2. `assets/clothing/mia-clothing-v1/image.png` → 3. `assets/face/mia-face-v1/image.png` |
| 輸出 | `outputs/final.png` |
| 視覺判定 | 通過。右手握杯，兩隻鞋都入鏡，視線略朝相機。 |

更多 CLI 指令見 `README.md`，Prompt 模板位於 `references/prompts.json`。

### 8. 新增姿勢預設

在 `references/poses/<category>.json` 加入新的 ID，沿用該檔緊湊的 JSON 格式。用 `poses --contacts` 檢查各部位最低點，再用 `pose-sheet` 檢查方向、機位與接觸位置。以下以趴姿類別為例。

```bash
python3 scripts/character_assets.py poses --category prone --contacts
python3 scripts/character_assets.py pose-sheet --category prone --out project/blueprints/prone-review.png
python3 -m unittest discover -s tests
```

## 多視角

實作說明：[3D 流程如何運作](docs/3d-pipeline.zh-TW.md)（[English](docs/3d-pipeline.md)）。本節完成機位草圖後，回到第 2.3 節繼續正常建卡流程。

### 透視與視角

預設維持正交投影。`--camera` 以逗號分隔 `key=value`，可指定 `yaw`（−180～180）、`pitch`（−85～85，正值往下看）、`roll`（−45～45）、`distance`（40～2000 公分，相機到目標）、`lens`（14～200mm，35mm 等效，感光元件高度 24mm）及 `target=head|chest|pelvis`。缺少的值沿用預設機位，再補上 roll 0、lens 35、target chest；有 distance 才啟用透視。草圖會自動縮放以完整入鏡，因此改變透視強弱要調整距離，不能只換焦段。

預設 JSON 的 `camera` 也可選填 `roll`、`distance_cm`、`lens_mm`、`target`，採用相同驗證範圍。

```bash
python3 scripts/character_assets.py pose-sketch --preset prone-elbows --camera yaw=55,pitch=28,roll=-8,distance=110,lens=24,target=chest --grid --out project/blueprints/prone-perspective.png
python3 scripts/character_assets.py pose-sketch --preset prone-elbows --viewer lying --viewer-distance 75 --viewer-yaw 20 --camera target=head,lens=24 --out project/blueprints/prone-player.png
python3 scripts/character_assets.py pose-views --preset prone-elbows --spec examples/body_164.json --out-dir project/blueprints/prone-views
```

`--viewer standing|sitting|kneeling|lying` 由玩家眼高、目標高度與水平距離推導俯仰和相機距離，預設 24mm。`--viewer-yaw` 預設沿用姿勢 yaw，`--eye-height CM` 可覆寫眼高。搭配 `--camera` 時只可加 lens、roll、target，yaw、pitch、distance 會衝突而被拒絕。

| 玩家姿態 | 眼高（公分） | 預設水平距離（公分） |
|---|---:|---:|
| standing（站立） | 160 | 100 |
| sitting（坐著） | 115 | 100 |
| kneeling（跪著） | 80 | 90 |
| lying（趴在地上） | 20 | 75 |

`pose-views` 產生 `three-quarter-high`、`standing-down`、`floor-level`、`side-level` 四種視角，各有 PNG、同名 JSON 和一張有標籤的總覽；可重複 `--view NAME` 篩選。有部位進入 10 公分近裁切面時，單張草圖會拒絕並提示可行距離；多視角命令則每次後退 10 公分直到安全，將調整量記入 metadata。輸出不覆蓋既有檔案。`--grid` 另外產生 `<stem>-grid.png`，含 25 公分地板格線與畫面內可見的地平線，只供人工檢查；給生圖工具的仍是無格線 PNG。

透視草圖另外產生 `<stem>-pose-ref.png`：相同姿勢與身材，沿用目標草圖的 yaw、預設的 pitch，固定採用正交投影與零 roll，作為同一方向的平視參考，避免背面視角的左右手腳被對調。`pose-views` 每個不同 yaw 各產生一張 `<preset>-pose-ref-yaw<N>.png`，相同 yaw 共用；N 為四捨五入的 yaw，負值以 `m` 開頭，例如 `yawm165`。每個視角的 metadata 都以 `pose_reference: {path, sha256}` 指向參考圖。這張圖會傳給影像模型；格線預覽仍只供人工檢查。`prepare` 在姿態、融合、最終階段依序把它附為圖 2、圖 3、圖 4，角色為 `pose_reference_view`，驗證 PNG 與 SHA-256，並記入 `job.camera.pose_reference`。提示明定它只核對姿勢、重心、頭部角度與左右手腳的位置，不決定機位、服裝或臉部；機位與透視以圖 1 為準。

透視草圖的 JSON 保存已解析相機、眼睛與目標的公分座標、玩家姿態、頭部與遠腳的投影尺寸比，以及繁體中文 `camera_text`。程式依頭部朝向與相機位置判斷臉部可見度（`face_visibility`：`visible`、`profile`、`hidden`）：背對鏡頭或只見側臉時，`camera_text` 會寫明看不到臉或只有側面輪廓；最終階段帶入 `--camera-sketch` 時，也會把「臉部清楚可辨」改成依機位呈現，避免模型把臉轉向鏡頭。身體軸線由骨盆到頸部計算：與朝向相機的方向夾角在 40° 以內或大於 140° 時，分別說明俯拍或仰拍的強烈縮短效果，要求保留身體姿勢，不前傾、後仰或抬低頭迎向鏡頭。

臉部偏離相機至少 30° 且仍可見時，以世界座標中的仰角描述頭部：絕對值小於 12° 時保持水平、平視前方，否則寫明抬頭或低頭的角度，記錄於 `measurements.face_elevation_deg`，並保留 `face_direction_camera`。臉部在畫面上的方向只寫左側或右側，要求視線跟隨頭部、不看鏡頭，不用畫面上下或斜向描述頭部。肩根與髖根投影的右減左水平間距除以人物寬度，記錄於 `measurements.limb_screen_gaps`；兩組同號且各至少占人物寬度 4% 時，另加「畫面左右」說明她自己的左右手腳各在哪一側，方向不一致或重疊時省略。

玩家視角、yaw 偏離預設超過 30° 或 pitch 偏離超過 20° 時，主提示的姿勢說明會移除含「鏡頭」的子句，避免把原本的預設機位誤當成新機位。姿勢參考圖的說明後，也會立即附上移除這些子句的「姿勢真值」，保留其餘姿勢與重心敘述。`prepare --stage pose` 自動讀取圖 1 草圖；融合與最終階段須附上同一個 `--pose-preset`，再用 `--camera-sketch PATH` 指向最初的草圖 PNG，經預設 ID 與 SHA-256 檢查後帶入描述、姿勢參考圖並記錄相機。

「腳的位置」句子依 3D 幾何描述腳底、前腳掌或腳跟著地、離地高度、著地腳的腳尖內外轉、承重腳與腳踝間距；離地腳不描述腳尖方向，雙腳離地時改述騰空高度。正交與透視草圖都記錄 `measurements.feet` 和 `foot_text`，只有透視提示會在姿勢真值後帶入；俯仰絕對值至少 30° 時另提醒以文字的著地方式與腳距為準。跪姿、坐地、躺姿或手撐地等其他身體部位距地面 3 公分內時省略整句，騰空姿勢除外；以腳背或腳側著地的腳不寫個別描述。

```bash
python3 scripts/character_assets.py prepare --stage fuse --pose-preset prone-elbows --camera-sketch project/blueprints/prone-perspective.png --image project/assets/pose/prone-v1/image.png --image project/assets/body/body164-v1/image.png --out project/jobs/fuse-prone.json
python3 scripts/character_assets.py prepare --stage final --pose-preset prone-elbows --camera-sketch project/blueprints/prone-perspective.png --image project/assets/fused/prone-v1/image.png --image project/assets/clothing/outfit-v1/image.png --image project/assets/face/character-v1/image.png --style keep --out project/jobs/final-prone.json
```

影像模型容易逐步減弱透視，尤其俯仰角超過約 60° 時常被畫得較平；高、低機位實務上以絕對俯仰角 60° 以內為宜。每個階段都要對照原始草圖，檢查俯仰、機位與近大遠小的縮短效果，偏移時先修正再進到下一階段。

### 固定世界光源

像把一盞燈固定在屋頂，相機繞人走時燈不會跟著搬家。以 2026-12-11 的 12 視角測試為例，每張都傳入 `--light yaw=60,elevation=10`，讓所有視角共用同一個太陽，而不是各自在人物背後放一顆。

`pose-sketch` 的透視模式（`--camera distance=...` 或 `--viewer`）及 `pose-views` 支援 `--light yaw=<角度>,elevation=<角度>`；兩個值都必填，yaw 為 −180～180°、elevation 為地平線以上 1～90°。yaw 與相機相同：光源位於相同 yaw 相機所在的世界方向，朝向光源的單位向量是 `(-sin(yaw)cos(elevation), sin(elevation), cos(yaw)cos(elevation))`。同一場景的每個視角都必須傳相同值，只改相機。

```bash
python3 scripts/character_assets.py pose-sketch --preset stand-hand-hip --camera yaw=15,pitch=8,distance=230,lens=35 --light yaw=60,elevation=10 --out project/blueprints/hip-sun.png
python3 scripts/character_assets.py pose-views --preset stand-hand-hip --light yaw=60,elevation=10 --out-dir project/blueprints/hip-sun-views
```

JSON 另存 `light`、`light_text` 與 `measurements.light`，依每個機位描述光源入鏡、受光面及影子方向與長度。`prepare --stage final --camera-sketch ...` 才在 `camera_text` 後加入 `light_text`，並記錄於 `job.camera`；姿態與融合階段維持純白攝影棚。未指定 `--light` 時，PNG、metadata 與提示不變；正交草圖不可指定光源。

## 共用工具：以 API 或 CLI 渲染 job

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
