---
name: character-image-consistency
description: Create reusable character face, outfit, body and pose assets and generate consistent full-body images using a three-reference workflow. Use for AI characters, virtual models, outfit swaps, pose changes, character sheets and pre-production for video. Includes a Python geometry and asset CLI; requires an external reference-image-capable generation tool for rendered assets.
---

# AI 人物一致性生成 Skill

## 目標

將人臉、穿搭、體型、姿勢獨立成可重複使用的資產。最後先融合體型與姿勢，再依序提供三張圖給生圖模型，避免多張參考圖互相競爭。此流程只能提高一致性，不能保證每張圖精確一致。

## 執行前

- 確認使用者有權使用人物與服裝參考圖。不得擅自把個人照片送到未經同意的外部服務。
- 確認工作目錄、目標身高及比例、人物來源、服裝來源、姿勢來源，以及生圖工具是否能以指定順序接收多張圖。
- 使用者已提供或已有經確認的資產直接重用，不重複生成。若僅有文字，可先以工具生成來源圖，經使用者確認後再建卡；不要假裝已有照片。
- 所有指令從 Skill 根目錄執行；若在其他目錄，使用 `scripts/character_assets.py` 的絕對路徑。Python 3.10+，依賴 `requirements.txt`。
- 沒有可用生圖工具時，仍可產生幾何底稿、Prompt 和 job JSON；明確告知尚未完成渲染，不假造輸出檔或宣稱成功。

## 1. 建立工作區

```bash
python -m pip install -r requirements.txt
python scripts/character_assets.py init ./project
```

工作區保存原始參考資料、幾何底稿、生成任務及獨立資產。每張資產具有唯一 ID（例：`alice-v1`），以新 ID 迭代，不覆蓋既有資產。

## 2. 建立四張獨立資產卡

使用 `prepare` 產生 job JSON；參考圖的 `--image` 參數順序不可更動。讀取 JSON 內的 `prompt`、`aspect_ratio` 與 `references`，傳給可用的生圖工具。收到真實輸出檔後，進行人工或視覺模型檢查；再用 `register` 保存，並將 job 一併附上以保存血緣。

| 階段 | `--stage` | 參考圖順序 | 輸出資產 | 比例 |
|---|---|---|---|---|
| 人臉 | face | 人物照片 | face | 2:3 |
| 服裝 | clothing | 穿搭照片 | clothing | 1:1 |
| 身材 | body | Python 三視圖底稿 | body | 1:1 |
| 姿勢 | pose | 全身姿勢照或 3D 姿勢圖 | pose | 2:3 |
| 融合 | fuse | 姿態卡、身材卡 | fused | 2:3 |
| 最終生成 | final | 融合卡、服裝卡、人臉卡 | final | 2:3 |

### 2.1 人臉及服裝

```bash
python scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --out project/jobs/face-v1.json
python scripts/character_assets.py prepare --stage clothing --image project/sources/outfit.jpg --out project/jobs/clothing-v1.json
```

人臉卡檢查身份特徵、髮型、正面光與乾淨背景；服裝卡檢查可見單品、材質、正背展示、鞋包飾品。未拍攝的背面及被遮住的單品是推測，請勿當作已確認的真實資訊。需要精確背面時，先取得額外來源，製成一張明確的服裝參考拼圖再進行此步。

### 2.2 人體幾何底稿與身材卡

複製 `examples/body_164.json` 或 `examples/body_175.json` 後，根據使用者提供的實際參數調整。所有 `*_w` 欄位為正面寬度、`*_d` 為側面厚度（單位 cm），不是圍度；不得直接把三圍數字當作寬度。未提供者使用示意預設值，需告知使用者。

```bash
python scripts/character_assets.py blueprint --spec examples/body_164.json --out project/blueprints/body164.png
python scripts/character_assets.py prepare --stage body --image project/blueprints/body164.png --body-label '164cm，依三視圖' --out project/jobs/body-v1.json
```

Python 會產生 1254×1254 PNG 與同名 JSON；三視圖共用 6.15 px/cm 與 y=1192 腳底線。這只是標準化二維幾何，不是可保證準確的三維人體模型。生圖後仍須檢查三視圖高度、頭身比、肩腰臀、腿長及側面厚度；像素比例不能證明輸出真人的絕對身高。

### 2.3 姿態卡

```bash
python scripts/character_assets.py prepare --stage pose --image project/sources/pose.jpg --out project/jobs/pose-v1.json
```

姿勢來源可以是已獲授權的全身照片或 Blender 等工具產出的白模圖。此 Skill 不包含 Blender rig 或 Blender 自動化。來源須清楚顯示肢體、腳底及互動位置。

### 2.4 資產歸檔（範例）

以下指令必須等對應的生圖工具實際輸出 `project/outputs/face.png` 才能執行。其餘階段同理。

```bash
python scripts/character_assets.py register --workspace project --kind face --id alice-v1 --file project/outputs/face.png --job project/jobs/face-v1.json
```

`register` 驗證圖片格式、比例（若有 job）、參考圖雜湊，複製圖檔與保存 metadata。不會自動證明人物一致。`review_status` 預設為 `pending_visual_review`；Agent 應在外部審查紀錄中保留合格/不合格結論，而非把歸檔當作視覺通過。

## 3. 身材＋姿態融合

不要將四張資產卡直接一同輸入最終生成。先執行：

```bash
python scripts/character_assets.py prepare --stage fuse --image project/assets/pose/standing-v1/image.png --image project/assets/body/body164-v1/image.png --body-label '164cm' --out project/jobs/fuse-v1.json
```

圖 1 = 動作與相機；圖 2 = 目標身材。輸出須為單一人物全身灰模，不保留三視圖排版。比對身材、姿勢及透視，確認後以 `--kind fused` 歸檔。若原姿態卡已明確符合目標體型，可跳過融合並在最終階段把該姿態卡作為圖 1；記錄跳過原因。

## 4. 最終生成

```bash
python scripts/character_assets.py prepare --stage final --image project/assets/fused/body164-standing-v1/image.png --image project/assets/clothing/dress-v1/image.png --image project/assets/face/alice-v1/image.png --body-label '164cm' --outfit-details '米白洋裝、平底鞋' --face-details '自然髮型' --scene '純白攝影棚、自然柔光' --out project/jobs/final-v1.json
```

最終參考順序固定：**融合姿態白模 → 服裝卡 → 人臉卡**。服裝內容不得由姿勢卡帶入、人臉內容不得由服裝卡帶入。可改場景，但不保證場景或多鏡頭一致性。

將 job 送給具備多圖參考能力的模型，依實際工具的參數映射，不假設所有工具都支援 seed、參考權重或指定輸出尺寸。若工具無法接收三張圖，告知限制，不默默丟棄其中一張。

## 5. 驗收及局部重試

每一個階段先檢查再繼續。最終圖片逐項驗收：

| 檢查 | 要點 | 失敗處理 |
|---|---|---|
| 身份 | 臉型、五官、髮型與參考一致 | 強化身份限制，必要時重建臉卡 |
| 服裝 | 所有已確認單品、印花、鞋包、配件 | 修正服裝卡或增加清楚參考 |
| 身材 | 頭身比、肩腰臀、肢體比例符合 | 重建身材底稿或融合卡 |
| 動作 | 角度、關節、腳底、手與道具接觸 | 修正姿態卡或融合卡 |
| 畫面 | 全身可見、無多餘肢體、無白模材質 | 修正最終 Prompt 或局部編輯 |

先修改有問題的資產，保留其餘資產。一般單階段最多嘗試 2 次額外生成；有額外成本時依使用者授權。仍不合格則輸出現有結果、說明差異並請使用者決定。不要在缺乏證據時輸出虛構的百分比、身份相似度或精確身高。若有人體關鍵點工具，可比較相同機位的比例，但透視及遮擋會影響結果。

## 6. 重用策略

- 換衣服：保留臉卡及融合姿態卡，只更新服裝卡，再生成。
- 換動作：保留臉、衣、身材卡，建立新姿態卡，重新融合。
- 換體型：保留臉、衣、姿態卡，建立新身材卡，重新融合。
- 換場景：保留三張最終參考圖，只改 `--scene`；若機位也變，重新建立姿態卡。

## 7. 交付

交付已完成的資產、job JSON、原始或幾何參數、最終圖、模型名稱（實際使用時）與檢查結果。標註仍需審查的圖、缺失資料及未執行的模型階段。不要把 `prepared_not_generated` 的 job 當作圖片成果。

更多 CLI 指令見 `README.md`，Prompt 模板位於 `references/prompts.json`。
