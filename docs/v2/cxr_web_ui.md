# P1.23.1 Web UI 整合盤點

2026-12-24，基準 7bd80a7。範圍是本機合成資料，依據 clinical_labeling_v2_spec.md 的介面與快照要求。

## 現有資料流

Streamlit 的 app.py 直接呼叫 Python 函式。操作端與 main.py worker 共用 CLINICAL_WORK，預設 work。
worker 每兩秒巡查 PENDING、RUNNING 任務。關閉網頁不會停止 worker。模型推論的本機 HTTP 端點與操作介面分開。

| 介面 | 可沿用入口 | 目前行為 |
|---|---|---|
| 任務總覽 | pipeline.summary、control | 每三秒更新。已提交報告進度、規則工作單位、近期速度、ETA、錯誤及暫停、續跑、取消 |
| 匯入與建任務 | Store.import_data、pipeline.create_job | CSV、Parquet、XLSX。綁定已發布版本。非純規則模式未提供模型設定時使用 fixed |
| 規則管理、規則探勘 | knowledge.publish、rule_mining.mine | 合成規則發布與候選探勘 |
| 結果與匯出 | Store.query、Store.export | DuckDB 查詢、分布及 CSV、Parquet、XLSX 快照 |
| 評估、模型 | evaluation.evaluate、deployment/local-model.example.json | 上傳標準答案計算指標，檢視設定範例 |

storage.py 的 state.sqlite 以 datasets、packages、jobs 保存清單與版本，units 管工作租約，
commits 登記 RULE 和 FINAL 的 Parquet 路徑及雜湊。Store.snapshot 固定任務與 FINAL 清單，
Store.checked_path 核對雜湊。報告原文在輸入分片，結果分片含 report_id、finding_id、evidence、
label、candidate_label、decision_status、reason_code、review_status。每個結果鍵由任務、報告、病徵共同識別。

## 整合順序與驗收建議

| 階段 | 實作方向 | 需驗證的邊界 |
|---|---|---|
| P1.23.2 | 沿用總覽。顯示模式、已提交報告數、待審欄位、未決欄位、重試耗盡欄位 | 從 FINAL stats 取數。reports 是報告數，NEEDS_REVIEW 和 UNRESOLVED 是欄位數。reason:MODEL_RETRY_EXHAUSTED 屬待審子集，避免重複加總。無提交時顯示零 |
| P1.23.3 | 由任務綁定的資料集按 report_id 讀取原文，核對分片與 evidence 起訖 | 只在選取後讀取，支援多段證據，缺失或越界時提示。候選與已決標籤分開 |
| P1.23.4 | 在 DuckDB 套用狀態、原因、病徵篩選後再分頁 | Store.query 預設僅傳回 100 列，counts 目前是全任務分布。core.result 將無標籤的未決與待審均設為 PENDING，需用 decision_status 分流，耗盡依原因碼辨識 |
| P1.23.5 | 另存人工修訂事件，保留原始 FINAL 及舊意見 | 現有 DDL 尚無人工修訂表。記錄任務、報告、病徵、版本、前後值、理由、時間與操作者，驗證並行更新衝突 |
| P1.23.6 | 延伸既有快照匯出與統計 | 清楚標記篩選範圍、是否包含人工修訂、快照時間與未完成狀態。檢查 Excel 列數與跨頁計數 |

## 資料邊界

GB10 合成回測的 1-review.json 使用批次內 Excel 列號。cxr_pipeline.py 的醫師開發集 audit.json
使用批次序號。兩者都沒有一般任務的完整結果鍵，不得以列序直接合併。現階段沿用一般任務的
FINAL 資料，不自動載入醫師檔、改動 worker、套用候選規則或變更並行數。

## 重現

執行 `.venv/bin/python -B -m unittest discover -s tests -p test_ui_baseline.py`。
Streamlit AppTest 使用臨時工作目錄，檢查空佇列、六份合成資料、七頁載入、結果查詢及 CSV 匯出。
此測試透過 demo 同步執行任務，未啟動常駐 worker、真實瀏覽器或 GPU。

## P1.23.2 任務總覽

每三秒刷新。標題列顯示任務識別碼前綴、模式、狀態、已提交報告進度及非零的待審與耗盡欄位。
執行中顯示近 60 秒提交份數與估算時間。工作單位尚未提交時可能顯示零，無樣本時不估算剩餘時間。
已判定、待審、未決依 FINAL 的 decision_status 分開計數。重試耗盡已計入待審。
模型失敗嘗試依請求次數統計，同一次請求可涉及多個欄位。勾選「顯示原始統計」可核對計數。
執行 `.venv/bin/python -B -m unittest discover -s tests -p 'test_ui*.py'` 驗證合成任務及控制項。

## P1.23.3 標註結果及原文證據

「結果與匯出」先依病徵 ID 精確篩選，依 report_id、finding_id 排序，每頁 25、50 或 100 筆。
每次查詢使用當下的 FINAL 快照，執行中的任務新增提交後，頁面排序可能改變。
分布涵蓋全任務，匯出涵蓋符合篩選的所有頁面。

在「查看報告與證據」選取本頁標註後，以完整識別碼查詢任務綁定的輸入資料。
Store.report_text 驗證資料清單、讀取的分片和報告內容雜湊。依序搜尋分片，大型資料集尚未量測查詢延遲。
原文保留換行並逸出 HTML，依字元位置反白，合併重疊區間，無效位置略過並提示。
右欄分開顯示最終標籤及模型候選。缺值不代表陰性。詳情為唯讀，未新增修訂資料。

## P1.23.4 人工覆核與異常篩選

側欄選「人工覆核」，指定任務後依判定狀態、覆核原因與病徵 ID 精確篩選。條件同時生效。
符合報告按 report_id 去重，待審與未決依欄位計數，重試耗盡包含在待審中。
模型候選待確認、超出上下文及重試耗盡分開呈現。未決可依缺少可靠規則或上游判定未完成篩選。

每次操作從同一份 FINAL 清單取得統計和目前欄位。優先顯示重試耗盡，其次其餘待審，最後未決。
各組按報告與病徵 ID 排序，上一筆與下一筆以欄位為單位。變更篩選或任務時回到首筆。
執行中任務新增提交會影響排序。瀏覽或切換不會將案件標記為已覆核。
僅使用一般任務結果，不讀取獨立 GB10 或醫師開發集檔案。

## P1.23.5 人工判定及修訂

在「人工覆核」選擇尚未覆核的欄位，接受已記錄的候選或選擇任務規則包允許的標籤。
衍生欄位依目前二元推導語意提供 POSITIVE、NEGATIVE。填入人員代號和理由後按「儲存覆核」。
代號由操作者自行填寫，未驗證身分。僅供合成資料試行，請勿在理由填寫個資。

首次保存後移出尚未覆核的清單。切換「已覆核」可檢視歷程或新增修訂。篩選仍使用原判定狀態。
SQLite review_events 依任務、報告、病徵及版本保存前值、新值、方式、代號、理由、UTC 時間與規則包雜湊。
儲存時核對原始 FINAL 及規則包，交易內檢查預期版本，拒絕過期提交。原始 Parquet 不變。
修改僅作用於選取欄位，不重算衍生結果。任務總覽、結果頁、評估與現有匯出仍使用原始 FINAL。

## P1.23.6 Excel 覆核報表與統計

在「結果與匯出」選擇任務，按「計算覆核統計」可查看各病徵。病徵 ID 留空代表全任務。
指定單一病徵後按「建立覆核 Excel 報表」，檔案寫入 CLINICAL_WORK 下的 exports 目錄。
Excel 僅限篩選後的結果。每張表含標題最多 1,048,576 列，過長文字或超限時中止。
既有原始標註匯出及評估繼續使用 FINAL。

工作簿含快照、覆核統計、標籤分布、原始標註、覆核後結果、差異、待覆核、覆核歷程。
同一 SQLite 讀取交易取得任務、FINAL 清單與歷程，再依雜湊檢查來源分片。
快照記錄任務指紋、病徵、時間、狀態與未完成標記。各欄取最新覆核值，未覆核維持原始標籤，
缺值保持空白。歷程保留所有版本，衍生欄位不自動重算。

完成率為已覆核欄位除以原始待審及未決欄位。修正率只納入已有原始標籤或候選的已覆核欄位，
比較最新覆核值與原始標籤（無標籤時採候選）。無比較基準者另列新增判定。
分母為零時介面顯示「—」，Excel 留空。這些數字描述覆核作業，無法衡量獨立驗證準確率。

## P1.23.7 合成資料端到端驗收（2026-12-24）

執行 `.venv/bin/python -B -m unittest discover -s tests -p test_ui_end_to_end.py`。
AppTest 從空白暫存工作區開始，透過介面發布合成規則、上傳 CSV 和固定模型設定、建立完整分類任務。
獨立 main.py worker 完成 7 份報告，3 欄待審，其中 1 欄重試耗盡。
接受 UNCERTAIN 候選後修正為 NEGATIVE，核對兩版歷程、原始結果不變、CSV 產生及 Excel 八表。
應覆核 3、完成 1、剩餘 2，完成率 33.33%。唯一可比較欄位有修正，修正率為 100%，僅用於核對算式。

另以本機無頭 Firefox 161 和 8 份合成資料抽查人工覆核、結果與匯出兩頁。
原始標籤缺值顯示「尚未判定」，模型候選缺值顯示「無紀錄」。結果頁指引至已覆核清單及報表。
瀏覽器抽查不涵蓋完整表單提交。未測試 GPU、院內資料或獨立驗證集。

## P1.24.9 驗證準備度（2026-12-28）

側欄選「驗證準備度」，開頁及按「重新檢查」時讀取 CLINICAL_WORK
（預設 work）中的 validation-evidence.json 與指定快照。欄位見
cxr_physician_plan.md 的 P1.24.8。清單格式異常會另計一項阻塞並在表格上方說明。
僅在快照內容雜湊、格式、種類與本機 adapter 相符時顯示凍結版本。
快照核對未比對目前執行環境。此頁不提供核准或啟動功能，正式驗證保持 BLOCKED。

## P1.24.11 模型與執行環境比對（2026-12-28）

於「驗證準備度」選擇開發任務和 worker 快照，切換選項或重新檢查時比對。
有已核對的正式快照時預選該版本，否則手動選取。合成任務也可用於開發測試。
命令列可在既有工作區使用
`.venv/bin/python -B validation_drift.py --root work JOB_ID FREEZE_ID`。

- MATCH 代表目前程序建立的 worker_profile 與所選快照一致，退出碼 0。
- DRIFT 列出差異欄名。model_sha256 涵蓋完整模型設定，generation 顯示已記錄的數值參數，
  model_revisions 涵蓋模型與 tokenizer 等宣告版本。sources 與 dependencies 列出快照追蹤的程式及套件。
- INVALID 表示無法核對，例如快照內容損壞、Prompt 或規則索引不符。DRIFT、INVALID 退出碼均為 1。

只讀取比對所需的任務、規則、版本和快照資訊，不啟動推論或讀取報告分片。
結果限於執行比對的程序與磁碟檔案。更換程式後應重啟程序再比對。
無法證明遠端 worker 環境、模型伺服器載入的實際權重或授權狀態。正式驗證仍為 BLOCKED。
