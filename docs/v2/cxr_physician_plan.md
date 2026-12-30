# CXR 醫師標註開發與驗收計畫

目前只使用 REPORT 原文與 16 個標籤欄位（15 個病徵及 No abnormalities）。Other 不列入目標。來源鍵僅供對照。舊版 fake_answer_key.xlsx 與規則說明.xlsx 為草案，排除三模型評比、理想輸出及舊版分數。保留原始標註值，判定方式與編碼另行確認。

原始資料、權重與執行產物留在本機的 data、models、work。禁止將報告或答案寫入 Git。開發規則先使用合成資料。

## 2026-12-30 起的平行工作方式

依 [整合與介面優先的執行順序](clinical_labeling_v2_implementation_plan.md) 推進。
P1.25 隨醫師回覆分批確認。每個工程階段測試後，將有疑慮的 Pattern 去重後
彙入同一份語意分頁 Excel，回收沿用對應版本。原檔、配對與匯入方式見
[統一醫師表 P1.24.49](cxr_trial.md#p12449-單一醫師填寫檔)。
未回覆項保留待審，工程開發繼續。下列階段描述醫師工作線及歷史紀錄。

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

- [ ] 確認 16 項標籤的判定條件、輸出值、版本處理及評估方式，再核准正式規則。候選實作、整合及測試先行，維持臨床發布限制。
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

## P1.12 既有標註反推

在授權本機執行 `.venv/bin/python -B cxr_induction.py`。以來源檔雜湊定位醫師參考版本，唯讀查詢 manifest，核對各輸入檔雜湊、來源鍵、報告全文、原始 Excel 列與 gold.csv。僅接受現有版本的提問清單，更換來源後需重新檢視問題與對照列號。輸出至 work/physician/induction-* 的新目錄。physician-questions.xlsx 供本機覆核，evidence.json 為統計與詞形反例，兩者均不含報告原文或個案識別碼。

以醫師原始 16 欄為分析單位。各條件均按報告計算，同時列出忽略大小寫及空白後的不同文字數，並檢查重複文字的答案分歧。條件可重疊，不能加總。Other 不作預測變數，只用於事後分層。反例是詞形規則與既有標註不同之處，並非認定標註錯誤。0 不推論為明確否定。禁止將本批次的探索性規律視為驗證分數或直接發布為正式規則。合成報告與醫師批次的列號分開使用。

## P1.13 醫師資料條件與合成候選離線比對

執行 `.venv/bin/python -B cxr_transfer.py retry-dh-4qg1jA8z`。每次在指定 D/H 批次新增 transfer-* 目錄，內含 comparison.xlsx 和 analysis.json。醫師原始檔及參考資料重新核對後，只以統計條件比對合成報告，不依列號跨資料集連接。輸出列號一律為合成資料列號。保留 J 的優先級和方向警示，不回寫。

僅當條件在至少 5 組大小寫和空白正規化後的不同醫師原文中出現，且標註均為同一個 0 或 1，才列參考碼。此為探索門檻。先比對全文與引文，未涵蓋詞形不擴張，方向或病史語境不明時保留待確認。未命中不可當負例。0 不等同明確陰性，UNCERTAIN 不直接對應 0。比對結果只用於排序，不能作臨床準確率或影像診斷依據。

## P1.13 七筆使用者裁決

執行 `.venv/bin/python -B cxr_adjudication.py`。只接受 retry-dh-4qg1jA8z 的 transfer-1d39qs88 結果，核對原候選與參考碼後另存 adjudicated-*。合成 97 的 cardiomegaly、169/464/477 的 mass 為模型錯誤，9/16/243 的 pneumonia 依使用者決定採 0。七筆的 final_code 都是 0，原 label 保留供追溯。其餘 350 筆未裁決。此為使用者依醫師標註模式做的合成案例裁決，禁止當作醫師逐列標註或套用至其他批次。

## P1.14 本機二元開發集回測

僅在授權本機執行。純規則基線使用 `.venv/bin/python -B cxr_backtest.py --rules`。完整流程使用 `bash run_cxr_backtest.sh`。沿用原有本機 GB10 映像及模型，原容器需已停止。新容器停用外網和 Docker 日誌，不對主機開放連接埠，僅掛載唯讀模型。以 docker exec 的標準輸入傳入報告文字與 16 個欄名，並行 32。模型使用二元 0/1，無不確定選項。格式不符重試一次，仍無效保留缺漏。只送原始輸入文字，不送來源鍵、標註、範例答案或 Other。

輸出至權限受限的 work/physician/explicit-* 或 binary-*。先保存 predictions.json，再載入醫師原檔與 gold 比對，逐列核對輸入次序。evaluation.xlsx 記錄各病徵和全部項目的混淆矩陣及差異列號，metrics.json 為相同統計。explicit_only 僅採既有 trial 明確解析的二元值；binary 保留模型原值；with_explicit 優先採用明確規則，其餘沿用模型。缺漏依真值分開計算並保留在分母，召回率包含未判定的陽性，分母為零的指標留空。模型二元分類與先前 H 組引文抽取任務不同，不能直接比較。未把七筆合成裁決、P1.12 統計或醫師答案寫入模型提示或正式 worker。此批已參與規則反推，只能用作開發集回測。

## P1.15 離線規則增強回測

執行 `.venv/bin/python -B cxr_enhance.py`。只使用 binary-ioux69tv 的二元預測，核對醫師來源版本、報告次序與先前基線統計，不呼叫模型。輸出 work/physician/enhance-* 的 review.xlsx 與 analysis.json。評估階段依序為 binary（原預測）、angle（加入肋膈角規則）、angle_nipple（再加乳頭影條件）。條件函數只接收文字，行號、醫師答案和 Other 均不作推論特徵。

積液模擬僅接受獨立且明確的指定肋膈角消失句型，排除另有積液詞、複數角度敘述及部分歷史或相反線索。結節模擬只接受指定下胸部結節樣陰影連結乳頭影的完整句型，若另有 mass 或 nodule 類詞即不覆寫。分句及詞表無法涵蓋所有上下文。報告層級的無異常欄不隨其他欄自動重算。無異常對照中的 Other 僅供事後分析。問題清單限此批次。工作簿列號為醫師版 reports 原始列，差異方向相對醫師答案。規則依同批次觀察設計，僅為開發集模擬；不改動正式 worker、原始標註或凍結預測。

## P1.18–P1.21 開發集離線覆核

僅在本機使用既有 100 份 REPORT 與凍結二元預測。輸入順序與預測檔均核對 SHA-256。
不讀醫師答案，不呼叫模型，不寫入正式 worker。下列指令各自建立新目錄。

```bash
.venv/bin/python -B cxr_pipeline.py
.venv/bin/python -B cxr_pipeline.py --simulate angle-v1 --simulate nipple-v1 --simulate normal-v1
```

預設停用所有補正。可單獨指定肋膈角、乳頭影、無異常候選規則。移除對應參數即可停用。
修改規則語意時須更新版本名稱，保留原始版本的程式與輸出供比對。audit.json 保存程式雜湊、
原始與輸出預測、候選值、是否套用及原因。角度與乳頭影位置按 casefold 後合併空白的文字計算，
起點從 0 開始、終點不含。無異常以詞彙類別記錄。詞彙篩選可能過度觸發，未命中不代表正確。

queue.xlsx 只列待覆核項。序號對應本批輸入順序，從 1 開始。優先查看 model_conflict。
保留批次頁與原欄位，確認或修改完整 16 欄並填寫確認理由，勿填個資。留空理由會略過該筆修改。
將下列 DIR 換成含 audit.json 與填妥 queue.xlsx 的同一輸出目錄。

```bash
.venv/bin/python -B cxr_pipeline.py --ingest DIR
```

結果另存於子目錄。已覆核值見 final，修正與理由見 revisions，未完成案件繼續使用新佇列。
此流程只建立本機覆核紀錄，不回寫原始標註。醫師確認規則後再啟動獨立驗證。

## P1.24.1 開發集與保留集隔離

在同一個 Store 工作目錄內，匯入時將用途寫入資料集清單。未指定用途及既有無 role 的清單均視為 development。
保留既有資料集 ID 與舊清單，避免破壞工作版本鎖定。Web UI 只供開發資料使用。
若需演練，請在全新測試目錄使用合成檔，以下指令只登記保留集。

```bash
.venv/bin/python -B main.py --root work/role-demo import configs/synthetic-reports.csv --role holdout
```

保留分片位於 holdout-inputs/，開發分片位於 inputs/。來源檔 SHA-256 相同時禁止跨用途重匯，
包括改檔名、調整分片大小及同時匯入。登記前的分片先暫存，同一來源若競爭登記只保留勝出者。
保留集不列入建任務、規則探勘及開發回測清單。一般任務的建立與載入均檢查用途，
包含 benchmark 模式。沒有新增保留集執行或評分入口。

限制：用途隔離靠應用程式檢查。檔案權限及跨工作目錄管控仍由部署環境負責。
整檔指紋無法辨識重新排序、重新編碼或部分重疊的資料。P1.24.2 再處理報告層級重複與答案洩漏。
獨立資料驗證等醫師回覆、判定規則及模型版本確定後再進行。

## P1.24.2 重複資料與答案欄位檢查

同一工作目錄內，新增資料集在登記交易中比對相反用途的已登記分片。先核對分片與逐筆原文 SHA-256，
再以 Unicode NFKC、casefold、合併空白計算比對值，保留數字與標點。任何一筆跨用途相同即拒絕整批，
不自動刪除或改寫原始資料。同用途重複仍保留。短報告和常見範本也可能相同，須另行判讀。
這項檢查會掃描相反用途的分片，期間占用 SQLite 寫入鎖，大批量尚未壓測。

在已建立的合成測試工作區可執行以下命令，輸出 JSON 彙總，不含原文、識別碼或逐筆雜湊。

```bash
.venv/bin/python -B main.py --root work/role-demo audit-datasets
```

original 與 normalized 分別統計原文、正規化後的重複群組。extra_rows 為各群扣除第一份後的合計。
cross_dataset_groups 涵蓋跨資料集群組，其中跨用途者計入 cross_role_groups，兩者不可相加。
BLOCKED 代表既有跨用途重疊或可疑映射，REVIEW 代表同用途重複，EMPTY 代表無資料。
NO_DUPLICATES 僅表示此範圍未發現重複。命令不改寫既有資料集，亦不執行推論。

保留集報告欄接受 report、text、report_text、報告、報告原文、報告內容（欄名正規化後比對）。
已知答案欄、CXR 病徵、Other、View 及歧義欄名不得作為輸入映射。一般任務另依已鎖定規則包檢查病徵 ID。
只將選定報告文字送入推論。檢查無法辨識藏在原文中的答案、任意改名的答案欄、改寫句子、
同一病患的不同報告或跨工作目錄重複。正式驗證前仍需審查來源、欄位及資料切分。

## P1.24.3 推論設定與模型檔案快照

兩種快照都存放在指定工作目錄的 validation-freezes/<SHA256>.json。請保留建立時回傳的完整 ID 作為比對依據。
快照依內容命名，相同內容可重複建立，既有檔案內容不符時會拒絕覆蓋。比對失敗回傳非零退出碼。
只保存設定和指紋，不備份權重或複製報告、固定模型回覆及標準答案。資料集切分仍由 P1.24.1、P1.24.2 管理。

### 一般開發任務

以下 JOB_ID 和 FREEZE_ID 請代入同一工作目錄內的任務及快照識別碼。

```bash
.venv/bin/python -B main.py freeze-job JOB_ID
.venv/bin/python -B main.py verify-job JOB_ID FREEZE_ID
.venv/bin/python -B main.py run JOB_ID --freeze-id FREEZE_ID
```

前兩個命令只建立或比對設定。第三個命令在檢查通過後執行指定開發任務。
需以此檢查作為執行條件時，使用未啟動背景 worker 的隔離工作目錄，避免排隊任務被其他程序先領取。
背景 worker 和未指定 --freeze-id 的既有流程維持原本版本檢查。

任務設定涵蓋規則包與 schema、規則索引一致性、Prompt、模型設定雜湊、生成參數、工作單位大小、
主要程式與本機套件版本。不同資料集可比對相同推論設定。每個 worker 依序請求，無法從任務資料確認
推論服務實際載入的權重、並行上限及容器版本。本機服務的模型與分詞器 revision 來自宣告值。

### CXR 二元分類開發快照

```bash
.venv/bin/python -B cxr_freeze.py
.venv/bin/python -B cxr_freeze.py --verify FREEZE_ID
```

兩個命令均讀取本機 Gemma 模型檔，未啟動推論。索引中的權重分片必須齊全。
記錄模型、分詞器、聊天模板、設定、16 項分類目標、Prompt、規則版本、程式和啟動腳本雜湊。
預設不啟用候選補正。可重複指定 --simulate angle-v1 等參數記錄模擬設定，核對時須提供同一組參數。
此命令不會改寫既有回測設定。CXR 二元客戶端使用 32 並行、最多 2 次嘗試、每次逾時 180 秒。
GB10 合成壓測的 64 並行不套用到這條流程。

2026-12-24 建立開發快照 cc69702d7eafa84daee305c334ee486a6991d78f6f7f8190d5aa42d80552ec16。
schema 0.1.0-draft，PENDING_CLINICAL_REVIEW。此快照不代表醫師已核准或完成獨立驗證。
同日以完整 ID 再次讀取並核對 9 個模型相關檔案與設定，verified=true，未啟用候選規則。

## P1.24.4 自動評估指標

開發任務可在「評估」選取任務，匯入 UTF-8 CSV 長表（report_id、finding_id、label），按「計算指標」後下載 JSON。
命令列為 `.venv/bin/python -B main.py evaluate JOB_ID GOLD.csv`，工作目錄可在 evaluate 前指定 --root。
兩者讀取同一種已登記 FINAL 快照，排除人工修訂。報表記錄任務指紋、快照時間、未完成標記、答案檔 SHA-256 及映射模式。
預設區分 NOT_MENTIONED 與 NEGATIVE。啟用 --physician 或勾選對應選項只轉換預測端的 NOT_MENTIONED。

- 以標準答案鍵配對。空鍵、重複答案及不支援的標籤拒收。未配對的預測列只計 extra_rows。
  缺失、未決、待審與推論重試耗盡互斥列計。候選不作為最終答案。matched_rows 為零時介面不展示分數。
- 正確率按所有答案列精確相等計算。TP、FP、TN、FN 只列明確陽性與陰性彼此的配對，
  四格合計可能小於答案數。Precision 分母為全部預測陽性，Recall 為全部答案陽性，
  Specificity 為全部答案陰性，不確定召回率為全部答案不確定。分母為零時輸出 null。
- F1 為 2 × TP /（答案陽性數 + 預測陽性數）。Micro F1 合併各欄計算，Macro F1 只平均有定義的病徵，
  並列出納入數。缺失陽性仍會降低召回率與 F1。
- 報告全對率要求該報告所有已提供的答案均匹配。partial_gold_reports 計算未涵蓋本次答案中所有病徵的報告數。
  無法據此推斷沒有提供的標籤是否正確。
- 各病徵正確率、Precision、Recall、Specificity、不確定召回率與報告全對率提供 95% Wilson 區間。
  未對 F1 或合併欄位套用二項區間。若同一病患有多份相關報告，仍需另評估群聚效應。

驗收使用合成資料。同一個 8 份任務的 CLI 和介面計算結果扣除查詢時間後相符。尚未使用保留集或設定臨床門檻。

## P1.24.5 差異分析與證據

「評估」計算後選擇「差異明細病徵」，可篩選分類，每頁 25 筆。選取明細後按原始任務與完整報告 ID
定位原文及證據。無對應結果時顯示缺失提示。任務、答案內容或計分模式改變後須重新計算。
計算時固定 FINAL 清單，切換明細及匯出沿用同一快照。進行中任務若需納入後續提交，請再次計算。

分類互斥。FP 指陰性答案判為陽性，FN 指陽性答案判為陰性。缺失、待審、未決、重試耗盡分開統計，
不確定與未提及等其餘不一致歸入其他標籤差異。比對依映射後計分值，另保留原始標籤與候選。
沒有標準答案的預測只納入全任務 extra_rows。彙總 JSON 不含逐筆報告 ID 或原文。

「建立差異 Excel 報表」寫入工作目錄的 exports/。共十張工作表，含快照、各病徵分布、所選病徵逐欄比較、
FP、FN、重試耗盡、缺失、待審、未決及其他標籤差異。匯出包含所選病徵全部頁面及分類。
明細含報告 ID、版本、判定原因和證據位置，請留在授權環境。寫入前核對分類筆數與快照彙總。
使用 AppTest 及合成資料核對，尚未量測大型資料集逐頁重新讀取的延遲。

## P1.24.6 合成資料完整流程演練

執行 `.venv/bin/python -B validation_rehearsal.py`。每次在 work/synthetic-validation-* 建立獨立工作區，
只使用內建合成資料和 fixed 模型回覆，無需啟動常駐 worker。只有所有核對通過才產生 rehearsal.json。

- 1 份開發範例用於建立設定快照，1 份合成保留資料用於確認一般任務會拒絕存取。
  另以 512 份開發用途的合成報告測試 alpha 和 beta，三批資料共同接受重複檢查。
  以不同編號產生合成案例，無重複僅表示完整字串及正規化字串均無重複，仍有相同句型。
- 推論前後比對凍結版本。確認 FINAL 完成與模型請求次數後，才依預先定義的案例產生答案檔。
  逐筆比對兩個病徵的分類，重新開啟兩份 Excel，核對快照、分布、報告鍵、分類及例外明細。
- 本次結果 work/synthetic-validation-cl4np7_p/，1,024 欄全部配對。一致 704，FP、FN、其他差異、
  待審、重試耗盡各 64。64 欄模型回覆有原文證據而通過，64 欄故意缺少回覆並耗盡重試。
  所有數量皆為預先設計的管線驗收條件，不能用於估計臨床準確率。
- 執行 `.venv/bin/python -B -m unittest discover -s tests -p test_validation_rehearsal.py`。
  額外注入正規化後跨用途重複、凍結設定漂移、預期失敗路徑消失及匯出明細錯置，均不得產生通過紀錄。

正式保留集、Gemma 推論及臨床門檻均未在此演練。P1.25 待醫師確認判定界線。
P1.26 仍需獨立驗證專用執行入口、病患及時間切分確認與核准版本。

### P1.24.7 專用入口演練（2026-12-28）

醫師覆核待後續會議討論，P1.25、P1.26 繼續暫停。執行
`.venv/bin/python -B validation_rehearsal.py` 只建立新的合成工作區。
開發範本執行後，目標批次由 _run_exercise 檢查模擬核准範圍
（任務、資料 manifest 雜湊、凍結版本、切分資料）、完整鍵集合、病患不重疊、
目標日期嚴格晚於開發截止日及固定回覆版本。推論後再核對版本，保存快照才建立答案。
病患代碼和日期只用於合成檢查，未傳入模型。

正式入口仍未開放。正式設計須由獨立授權來源取得核准紀錄，綁定開發與保留集、
隔離證據、版本及驗收門檻，驗證有效性後才由專用執行程序讀取保留集。
本演練自行產生 mock_approval 與合成病患、日期，不能證明正式授權或真實資料隔離。
一般 worker 仍拒絕 holdout。

### P1.24.8 正式驗證前的佐證盤點（2026-12-28）

執行 `.venv/bin/python -B validation_preflight.py`，以 JSON 列出阻塞事項。
目前一律 BLOCKED，退出碼 1。只讀本機清單與指定設定快照，不讀報告、答案或啟動任務。
未提供清單時列出所有缺項。缺項代表未取得符合格式的佐證，不能推斷資料本身不存在。

本階段採用本機 `work/validation-evidence.json` 草案，format 為
`formal-evidence/1`，synthetic_only 為 false。以下頂層欄位使用小寫 SHA-256，
不得寫入病患識別資訊或原文。

- physician_review、thresholds 分別指會議定版紀錄與驗收門檻。
- development、holdout 指兩份不同的資料集 manifest。
- patient_split、time_split、duplicate_audit 指隔離及查重證據。
- freeze 指 validation-freezes 內的本機模型快照。核對內容雜湊、格式、種類與 adapter。
- 以上八欄經 core.canonical 後取 digest 即 scope_sha256。approval 物件的 decision
  須為 approved，scope 須對應本次 scope_sha256，evidence 為核准文件雜湊。

除快照外，現階段僅檢查雜湊格式與核准範圍的一致性。佐證內容、授權來源及效期、
執行當下的版本核對與專用入口仍待實作。合成演練 PASS 不能作為正式核准。

### P1.24.10 本機技術佐證（2026-12-28）

驗證準備度頁面展開「技術佐證清單」，可下載 technical-inventory.json。
列出已登記且有有效報告的開發集、保留集 manifest SHA-256、可核對的 local
快照與查重紀錄候選。只列雜湊，不自選批次、不改寫 validation-evidence.json。
本版 CLI 與 UI 均使用 CLINICAL_WORK，預設為目前目錄下的 work。

於獲授權的隔離工作目錄停用背景寫入後，可執行
`.venv/bin/python -B validation_evidence.py --root work --audit`。
此命令持有資料庫寫入鎖，查核所有登記分片（含保留集），只輸出摘要識別碼與狀態。
validation-audits/<SHA-256>.json 保存各用途的 manifest 雜湊、有效筆數與整體查重統計。
已有同名異常內容時拒絕覆寫。僅在兩種用途均有資料、登記版本集合完全相符、
摘要雜湊正確且 NO_DUPLICATES 時列為候選。REVIEW 需人工處理。

準備度檢查會核對指定用途、登記版本和查重摘要。介面不重新讀取分片，
無法偵測登記資訊未改變的分片異動，正式執行前仍需重新查核。
清單與摘要均不得作為授權。醫師覆核、門檻及病患與時間隔離仍待確認。
