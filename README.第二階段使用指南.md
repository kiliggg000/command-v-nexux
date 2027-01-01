# Command+V · 第二階段｜百佳採購與運輸決策

[開啟互動示範](https://command-v-planning.vercel.app) · [七頁智能採購工作台](11_智能採購工作台/README.md) · [逐檔繁體中文指南](檔案指南.md) · [資料目錄](09_比賽展示與交付/T01_CSV_TEST_ONLY/00_資料目錄.csv)

本分支只收錄第二階段。請獨立下載此分支，第一階段保留於 main。所有示範單據均為 **TEST ONLY**。不含公司原始工作簿及私人會議資料。

## 如何試用

打開 百佳採購決策互動示範.html 即可離線示範。先在「訂單追查」搜尋 D01 查看拆單，再到「方案比較」切換最低成本和延誤保障。把 B 現貨從 20 改為 15，觀察訂量改變。靜態版只保留兩個預先計算的情景。

如要修改更多條件，在分支根目錄以 Python 3.11 或 3.12 執行以下命令，然後開啟 http://127.0.0.1:8535 。

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r 執行環境套件清單.txt
python 07_互動決策工作台/啟動採購與追單工作台.py
```

## 規劃工作台（v0.5）

`/` 是規劃工作台（介面文字為英文，單一使用者本地模式，無登入／角色）：四個分頁 **Plan**、**Simulations**、**Evaluation**、**Data & Settings**；網址支援深層連結（`/#plan?sku=DGEHID`、`#sim`、`#eval`、`#data`）。技術欄位旁的 `?` 可懸停查看定義及改動參數的後果；匯入路徑會自動去除前後空白與引號。

1. **Data & Settings**：輸入本機 CSV / XLSX 路徑或按 **Browse…**（只列出允許資料夾內的檔案）→ **Preview**（勾選要匯入的工作表、篩選品質問題）→ 為每個 MOQ 子表確認類型、範圍與單位（未分類的區塊不會套用）→ **Import with these classifications**。同一分頁另有：允許的來源資料夾、已匯入來源（完整路徑、**Check sources** 比對不變／已改／遺失、**Re-import**）、品質問題（依代碼／阻斷篩選）、規則（**Confirm** / **Disable** / **Edit** 產生新版本並把舊版標為 superseded）、Master override 清單、貨櫃規格 JSON、備份與恢復（**Restore** 先顯示會替換／移除哪些表及列數，再確認）。
2. **Plan**：**Recalculate plan** 會先確認（新 run 全部 SKU 回到 Pending，舊審批保留在歷史但不帶入）；**Run history** 可檢視舊 run（只讀）。點任一 SKU 打開詳情：五個分頁 **Forecast**（逐週 AI 預設／覆蓋／最終採用／PnS／實際銷量／上界／期末／流失）、**Ledger**、**Rules**（已套用規則與來源列）、**Container & cost**（各維度利用率與成本分項）、**History**（審批、覆蓋、設定、庫存事件的追加式記錄）。右欄可編輯：預測覆蓋（可填理由清除）、每 SKU 設定（含庫存來源與「已確認」勾選）、Master override（交期、箱規、供應商、COO、品牌、下架）、庫存事件（PO / GIT / RECEIPT / ADJUST，同參考編號只計一次）、逐 SKU 審批（核準箱數、供應商、下單週；偏離須填理由）。每次修改後自動重算並重新載入詳情。
3. **Simulations**：儲存式 what-if 情景（左側清單：New / Duplicate / Delete）。設定範圍（單 SKU／供應商 × COO 群組／全部）、基準 run、需求倍數、逐週覆蓋、隨機情景數與種子、庫存／補貨週期／安全下限／決策週／交期／固定箱數、情景專用成本費率；**Save scenario** 後 **Run scenario** 得比較表、期末庫存對需求圖與 CSV 匯出。情景永不改動計劃、審批、模型或政策，也不作訓練標籤。
4. **Evaluation**：① 評估資料集（選擇資料集／單一 SKU、**Preview data** 看統計、每週銷量圖與樣本列）；② 預測準確度（可設 split：首個決策週、步長、驗證週數、51–52 尾段保留；模型表 MA4／PnS／LightGBM、每折 WAPE 圖、band 校準建議可一鍵存為候選政策、依 SKU／品牌／週分組的誤差貢獻表）；③ **Stocking-behaviour backtest**：逐決策週以所選模型與政策模擬補貨路徑（實際銷量、到貨在決策週＋交期、期末庫存滾入下一折），排行榜依 **總成本 → 預測準確度 → 與參考決策相似度** 排序；可匯入真實訂單檔（`sku, week, cases`）作參考，否則以 PnS 推導代理並明確標示；含累計成本圖、每折表與逐週庫存台帳下鑽；結果可重現（config / result hash）；④ 版本與參數：參數表單由 `規劃參數.py` 註冊表自動產生（分四組、顯示單位／範圍／預設／唯讀），**Save as candidate policy**、**Compare to active**（同時跑候選與現行政策回測）、gate 檢查、**Publish**（gate 未過會被拒絕）、**Rollback**；模型版本可 Register / Evaluate / Publish / Rollback。

> 介面必須用啟動器提供的網址 `http://127.0.0.1:8535` 開啟；直接開 HTML 檔或使用預覽面板會令所有按鈕回報 `Failed to fetch`（頁面頂部會顯示黃色提示）。
> 伺服器只讀取「Allowed source folders」內的檔案（錯誤碼 `SOURCE_NOT_ALLOWED`）；到 Data & Settings 加入工作簿所在資料夾，或在錯誤訊息按「Allow folder」一鍵加入（設定存於 `data/sources.json`，亦可用 `NEXUX_SOURCE_DIRS` 覆寫）。

資料保存在 `data/`（可用 `NEXUX_DATA_DIR` 覆寫）；`/demo`、`/plan`、`/check` 保留為舊版 TEST ONLY 演練相容路由。

主要 API（皆在 `/api/` 下）：`status`、`params`、`params/export`、`skus`（可加 `run_id`）、`skus/<sku>`、`skus/<sku>/settings|master-override`、`overrides/<id>`、`events`、`plans`、`plans/<id>/what-if|export`、`plans/<id>/skus/<sku>/approval`、`rules`、`rules/<id>/confirm|disable|edit`、`master-overrides`、`issues`、`sources/preview|commit|check|browse`、`settings/sources`、`settings/container-specs`、`evaluations/datasets|dataset-preview|forecast|policies|orders|records|decision`、`evaluations/decision/<id>/ledger`、`models`、`scenarios`、`backups`（含 `preview`）。

### 模組分組

| 目錄 | 用途 |
|---|---|
| `01_比賽要求與業務分析` | 需求、模型行為、實施計畫 |
| `02_資料接入與儲存` | CSV/XLSX 讀取、表頭別名、MOQ 子表分類、CSV 儲存庫與備份 |
| `03_資料處理與品質檢查` | 模擬資料生成、關聯核對、決策時點庫存重建 |
| `04_模型與預測` | 預測、回測、決策回測（`決策回測服務.py`）、歷史決策模型與誤差評估、政策評估 |
| `05_補貨與物流計算` | 補貨計算（審計版核心）、裝櫃運輸、快速試算、補貨決策服務 |
| `06_規劃服務與API` | 資料契約、參數註冊表（`規劃參數.py`）、共用工具、SKU 狀態、應用服務、Flask API |
| `07_互動決策工作台` | 新版規劃工作台 HTML、舊版 HTML、啟動器與示範應用 |
| `08_模型測試與業務驗證` | pytest 行為測試（含 `test_修正清單.py`、`test_稽核修正.py`、`test_檢視週期建議.py`、`test_評估口徑與模型閘門.py` 與端到端 `test_端到端.py`） |
| `09_比賽展示與交付`、`10_技術文件與開發記錄` | 交付 CSV 與歷次記錄 |
| `11_智能採購工作台` | 七頁整合工作台（需求預測、補貨、供應商、物流、成本績效、歷史採購）；獨立發佈副本，公開版全程 TEST ONLY 合成資料，說明見該目錄 `README.md` |

執行測試：在根目錄 `python -m pytest -q`（`conftest.py` 會把各編號目錄加入匯入路徑）。

## 資料及決策流程

生成模擬資料.py 產生與 03 目錄一致的 14 份模擬表。驗證後由 175 筆保留 168 筆，另列 7 筆異常。09 目錄保存清洗結果及 16 筆裝櫃對照。原始和清洗版請勿相加。直接編輯 CSV 不會改變工作台內置情景。

由 D0 批次可見資料推算缺口，按整箱取整，再比較供應商、發運週及合併安排。按要求篩選方案，由計劃員選擇。裝載採用規則及固定位置，未證明全局最優。模擬金額不代表公司實際節省。

## 重現測試

執行 `python -m pytest -q`。分享版預設跳過需要公司工作簿的初版畫面測試。獲授權者可按 讀取授權銷量工作簿.py 的本機路徑放置已核實的工作簿，另設 DEMO_SKU 為符合該測試情景的商品。請勿提交原檔。

選用的瀏覽器測試需要 Node.js、Playwright 和 Chromium。安裝後先啟動對應服務，再用 node 執行 08 目錄的檢查腳本。舊版 8533 由 訂購方案比較引擎.py 啟動。10 目錄為歷次設計與審計記錄，當中舊測試數及本機輸出路徑只供追溯，請以上述入口為準。

## 檔名約定

網頁存檔可直接開啟。重新部署至靜態網站時，將「百佳採購決策互動示範.html」複製為發佈目錄的 index.html。CSV 保留英文表名後綴供資料對接，測試檔保留 test_ 前綴供 pytest 偵測。原版技術記錄的模組代號可查閱檔案指南。
