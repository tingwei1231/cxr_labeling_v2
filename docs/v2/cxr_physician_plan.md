# CXR 醫師標註開發與驗收計畫

目前只使用 REPORT 原文與 16 個標籤欄位（15 個病徵及 No abnormalities）。Other 不列入目標。來源鍵僅供對照。舊版 fake_answer_key.xlsx 與規則說明.xlsx 為草案，排除三模型評比、理想輸出及舊版分數。保留原始標註值，判定方式與編碼另行確認。

原始資料、權重與執行產物留在本機的 data、models、work。禁止將報告或答案寫入 Git。開發規則先使用合成資料。

## 第一階段　資料轉換與評估

- [x] 排除 data 與 models，核對現有追蹤清單。
- [x] 讀取 reports 工作表，檢查 IDCODE、REPORT、VIEW 與 CXR 草案欄位。保留不同 ID 的相同報告。
- [x] 僅將來源鍵和原文交給分類流程。按實際 report_id 產生 16 項答案長表，另存 VIEW 和 other 原值。
- [x] 提供既有醫師檔案專用的相容模式，以下映射只用於讀取與比較歷史資料，不決定新規則。1、0、-1 分別表示陽性、陰性與不確定。僅評估時將 NOT_MENTIONED 併入陰性。未決、待審及缺列留在分母。-2 待確認，暫拒收。
- [x] 驗收 100 份、1,600 項、172 陽性、1,428 陰性，確認鍵值、重複報告、缺欄與非法標籤。

## 第二階段　報告與 16 個標籤

- [x] 以 GRAPHNO 核對合成報告和「最終標籤」，逐筆保留報告版本，標示一對多關係。禁止直接依列序配對或將整組答案複製給每個版本。
- [x] 對照醫師檔案的 16 個欄名，檢查缺漏及重複。僅將報告原文送入分類流程，參考標註分開保存。
- [x] 整理各標籤的原文例句及待釐清情境。舊草案的數值只供參考，不作為正確答案或測試通過條件。

## 第三階段　判定規格與驗證

- [ ] 確認 16 項標籤的判定條件、輸出值、版本處理及評估方式，再實作規則與測試。維持臨床發布限制。
- [ ] 用合成報告驗證 Gemma 的目標 ID、結構化輸出、原文位置及錯誤處理。

## 本機重跑

從專案根目錄執行。使用獨立工作目錄，避免混入合成任務。

```bash
.venv/bin/python main.py --root work/physician prepare-physician data/physician/CXR*.xlsx
.venv/bin/python -m unittest discover -s tests -p test_physician.py
```

指令回傳 dataset_id、gold 與 metadata 路徑。分類輸入在工作目錄的 inputs，答案和補充欄位在 references 下依資料集及原檔 SHA256 分開保存。相同檔案重跑會核對既有答案。資料仍含敏感資訊，Git 忽略設定不提供存取控制。

取得相同資料集的已核准分類任務後，將 JOB_ID 和 GOLD_PATH 替換為實際值。

```bash
.venv/bin/python main.py --root work/physician evaluate JOB_ID GOLD_PATH --physician
```

未指定 --physician 時維持原本的四類比對。若 missing_rows 大於零，先檢查資料集、病徵 ID 及任務進度。首次轉換已逐筆核對原文、16 項標籤、VIEW 與 other。尚未計算臨床準確率。

## 第二階段重跑與檢視

```bash
.venv/bin/python main.py --root work/cxr-samples prepare-cxr-samples data/fake/fake_reports.xlsx data/fake/fake_answer_key.xlsx
.venv/bin/python -m unittest discover -s tests -p test_cxr_samples.py
```

使用指令回傳的 references 目錄。groups.jsonl 每組保留一份 draft_values 和全部版本的 source_keys。以 source_key 連回輸入原文。版本順序沿用來源列序，無法據此推斷先後或最終版。examples.json 每項最多列五個不同的合成原文行，以字詞搜尋選取，可能包含否定或歷史描述。未依草案分數篩選。

首次核對共 512 份報告、500 組、12 組雙版本、8,000 個參考值及 80 個例句位置。第二階段只驗證配對與內容一致性。

### 下一步要釐清的判定情境

- 單一病徵被否定與整體正常描述如何區分？
- 已消退、改善中、持續存在和僅有過去病史如何處理？
- 多版本內容相反或缺少時間資訊時，如何保留證據與待審狀態？
- 未提及、不確定及無法評估是否分開呈現？先確認語意，再選擇編碼。

## 第三階段進度

- [x] 建立[判定語意草案與合成測試](cxr_trial.md)，驗證 15 個病徵的 105 種詞組組合、正常判斷、衝突與證據。
- [x] 用本機 Gemma 驗證四個單一目標的結構化回覆與原文。
- [x] 擴充未參與提示詞調整的合成案例、多目標回覆、錯誤重試與請求統計。判定規格待確認，尚未發布。

- [x] 新增兩份多目標合成報告，驗證整組回覆、有限重試及請求統計。詳見[第二輪結果](cxr_trial.md)。
- [x] 逐版本量測 512 份合成報告覆蓋率。
- [x] 改為逐病徵處理，驗證跨病徵獨立性、詞彙候選與局部重試。
- [x] 產生醫師覆核工作簿，記錄 512 份純規則和 24 份本機模型抽測時間。詳見 [第三輪結果](cxr_trial.md)。
- [x] v4 補強多重否定，v5 擴充詞彙與句型，完成 512 份合成報告的 Gemma 全量推論。候選保留待審。
- [ ] 優先執行 [GB10 並行推論測試計畫](cxr_trial.md#gb10-並行推論測試計畫)，比較吞吐量、穩定性與候選一致性。
- [ ] 分析 371 筆候選與 16 項重試耗盡案例，評估暫行判定方式。
- [ ] 待醫師有空時回收詞彙與判定意見，更新回歸案例，再評估接入正式 worker。
