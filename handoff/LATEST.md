# 工作交接 2026-12-28
- 範圍：clinical-labeling-v2
- 更新時間：2026-12-28 16:51（Asia/Taipei）
- 狀態：收工；完整性：部分
- 來源：12/24 交接、12/28 本次開工至收工對話與使用者提供的啟動結果、本機 Git、README.md、docs/v2、測試及五批 GB10 產物。未覆蓋其他未提供的 Session 或平台。

## 專案：Clinical Labeling V2
- 目標／驗收條件：依醫師定版界線做離線 CXR 分類，保留可追溯的原文證據，獨立驗證須先凍結預測再接觸答案。
- 最新狀態（已完成／進行中／未驗證）：P1.24.7～19 已完成至合成實機比較。main 為 a9cb7f4，較本機 origin/main d44f831 領先 14 筆，未查遠端、未推送。開發檔已提交，交接檔未提交。P1.25 依使用者決定等待開會，P1.26 未執行。收工重查正式準備度 BLOCKED，11 項阻塞。GB10 /health 回應 200，未停機。
- 今日重要變更／成果（附來源、必要數值與測試狀態）：
  - P1.24.7～14b 完成合成入口、佐證與版本比對、Streamlit 準備度及 Excel。GB10 服務八項檢查通過，權重未獨立核實。UI 與驗證階段 41 項、最後 GB10 相關 30 項測試通過，非完整套件。
  - P1.24.15～17 長報告擷取有改善也會刪除跨段否定，維持全文。P1.24.18 同批可計分 30 欄，標籤與位置均對由 15 增至 24。P1.24.19 針對標題的另一批 30 份全對由 10 增至 28，新增 18、退步 0。兩例誤將規則 ID absent 當 finding_id，重試仍遭 MODEL_TARGET_MISMATCH 攔截。收工核對五批共 473 筆及已記錄雜湊相符。
- 已確認決策及原因：醫師十題待會議討論，尚無日期。保留全文與嚴格欄位檢查，禁止自動把規則 ID 改成病徵 ID。新定位與標題法限合成試驗，clause_offsets 預設關閉。12/24 開發集曾用於推導，不可充當獨立驗證。
- 仍有效的約束／重要技術資訊：限授權本機，院內資料不上雲。僅 REPORT 作為病例輸入，不以答案、Other、列號推論。保留原始 FINAL、醫師意見與人工修訂。一般 worker 拒絕 holdout。合成結果不得推論臨床效能。程式變更需測試並分步提交，交接不自動提交或推送。
- 阻塞／尚待確認：正式門檻、病患及時間隔離、專用入口、授權有效性、定版凍結仍待確認。模型權重未核實，Docker 需終端 sudo。inference.py 已改動，既有快照可能漂移。矛盾案例即使格式合法仍待審。
- 檔案／規格／程式定位：docs/v2/cxr_trial.md、cxr_physician_plan.md、cxr_web_ui.md；gb10_clause_id.py、gb10_headers.py、gb10_headers_report.py。最新 work/gb10-headers-x2t1blb5/comparison.xlsx。醫師表 work/physician/review-r0bhga4z/questions.xlsx，列號只對應原醫師檔 reports。
- 下一步：
  - [ ] P0 核對 Git、GB10 健康及佇列。P1.24.20 是提案，待確認後用相同合成批次及新多目標案例比較 JSON Schema，核對原兩例、錯誤 ID、重試、位置及速度。vLLM 曾因同時設 structured_outputs 與 json_object 回 400，僅用單一 response_format，保留程式端驗證。
  - [ ] P1 會議後另存原始回覆，核對十題與反例、補測試、重啟 worker 並重新凍結。
  - [ ] P2 隔離、核准及門檻齊備後再進行 P1.26，預測與評分分離。

## 下次開工
- 優先專案與第一個行動：Clinical Labeling V2，先查 git status -sb、服務與醫師會議進度，不自行啟動正式驗證。
- 需補讀的特定來源（僅必要時）：docs/v2/cxr_trial.md P1.24.18～19、tests/test_gb10_headers.py。
- 歷史位置：handoff/daily/2026-12-28.md，前次 handoff/daily/2026-12-24.md。
