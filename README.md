# Character Image Consistency Skill

一套以四張獨立資產卡及三圖合成為核心的 AI 人物一致性生成工具。Skill 指引是可移植的 Agent 指令；Python CLI 負責可重現的二維比例底稿、依序建立生圖任務和資產歸檔。

## 安裝

需要 Python 3.10+。

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell（擇一）： .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

將整個資料夾放到所用 Agent 可讀取的 Skill 或專案目錄（實際安裝位置取決於 Agent 版本與設定），或直接在 Agent 的工作區開啟 `SKILL.md`，請它按內容執行。不要只搬 SKILL.md，CLI 依賴同資料夾的 references。需另外提供支援有序多圖參考的生圖工具/API。此版本不綁模型、不含 API key、不需網路即可執行 CLI，不會自行送出照片。

## 立即產生人體幾何三視圖

```bash
python scripts/character_assets.py init ./project
python scripts/character_assets.py blueprint --spec examples/body_164.json --out project/blueprints/body164.png
python scripts/character_assets.py blueprint --spec examples/body_175.json --out project/blueprints/body175.png
```

輸出為 PNG 和同名 JSON；JSON 記錄有效規格、頭身比、幾何座標、比例尺、檔案雜湊。既有輸出不會被默默覆蓋。`examples/` 內已附這兩套生成結果。

固定畫布 1254×1254，腳底 y=1192 px，1 cm=6.15 px。三視圖的頭頂位置由 `1192 − height_cm × 6.15` 決定。例如 164 cm = 1008.6 px、175 cm = 1076.25 px；這是底稿設定的幾何長度，不是成品真實身高測量。

### 人體參數（示意，不是人體統計或醫療標準）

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

## 生圖工作流程

1. 使用 `prepare` 建立 JSON（Prompt、圖序、比例、來源 SHA-256）。
2. Agent 調用實際生圖工具；輸入圖片依 job references 的 index 排序，傳入 prompt 和可支援的畫幅。
3. 檢查輸出圖，使用 `register` 歸檔；須使用新 ID（例如 `character-v2`）才能建立新版本。
4. 依 `SKILL.md` 先融合身材與姿態，再生成最終圖片。

```bash
python scripts/character_assets.py prepare --stage face --image project/sources/face.jpg --out project/jobs/face-v1.json
# 外部工具實際生成 project/outputs/face.png 後：
python scripts/character_assets.py register --workspace project --kind face --id alice-v1 --file project/outputs/face.png --job project/jobs/face-v1.json
```

支援 PNG、JPEG、WEBP；歸檔會按照真實格式使用副檔名（image.png / image.jpg / image.webp）。SKILL.md 指令中的路徑是 PNG 示範，請依實際輸出替換。job 記錄絕對參考路徑，因此若移動工作區，建議重新 prepare。程式可檢查圖片格式、重複輸入、順序欄位、雜湊和輸出畫幅，無法自動判斷一張圖片到底是人臉、服裝或姿態；Agent 必須在輸入前核對。`review_status` 預設待視覺審查。

## 測試

```bash
python -m unittest discover -s tests -v
```

## 限制與來源

- 這是模型無關的工作流原型，不含遠端 API adapter、Blender 腳本、人體關鍵點自動評分或完整 UI；這些可按實際使用平台擴充。
- 已測試本地 Python 流程，不代表在任何特定 Agent 或生圖模型上完成端到端測試。模型輸出的身份、體型、姿態與服裝仍需視覺檢查。
- 人體底稿與 Prompt 為根據方法重新編寫；示意人體參數與固定比例概念參考弎水的文章 [給 AI 生圖加上確定性](https://x.com/vastxie/status/2130306833642557548)。作者測試結果未經本專案獨立重現。
