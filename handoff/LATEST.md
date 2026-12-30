# 工作交接 2026-12-29
- 範圍：clinical-labeling-v2
- 更新時間：16:56（Asia/Taipei）
- 狀態：收工；完整性：部分
- 來源：12/28 最新交接、12/29 本次開工至收工對話、本機 Git、AGENTS.md、docs/v2/cxr_trial.md、測試與 work 產物。未覆蓋其他未提供的 Session 或平台。

## 專案：Clinical Labeling V2
- 目標／驗收條件：院內離線 CXR 分類，投照適用性與病徵分開判定。保留原始預測與證據，醫師定版後才做獨立驗證，先凍結預測再接觸答案。
- 最新狀態（已完成／進行中／未驗證）：P1.24.20～35 完成至開發集離線回測，正式 worker 未改。早上依授權推送並核對 f82c3ed，收工 main 7f9cf59 領先本機 origin/main 14 筆，未再推送。AGENTS.md 新增未追蹤，交接不自動提交。GB10 /health 200，未停機。P1.24.36 僅提案，P1.25 等會議，P1.26 未執行。
- 今日重要變更／成果（附來源、必要數值與測試狀態）：
  - 合成 GB10：採原 JSON Schema、全文、合併驗證失敗再逐欄的候選策略。100 份全對 79，13 欄通過驗證卻答錯或定位錯，均引用 History。History 與 Comparison 時間語意分流只作試驗；條件式 Schema 曾讓錯誤變成合法誤判。
  - 只含 View、Report 的 392,984 筆定版切分在 work/cxr-real-gmsmrqbv/（以下稱 R）。開發 314,387、預留 78,597。正規化同文跨組 0，醫師同文 693 筆只進開發；組內仍重複，audit REVIEW。沒有病人 ID 或日期，無法證明病人或時間隔離。不可重切、用預留集開發或宣稱正式獨立驗證。
  - 部位候選覆核 37,233 筆含全部 Mix。醫師原表第 58、81 列其實均 A-P，主部位候選 Clavicle、Scapula。100 份凍結 binary 共 16 欄，原始 FP 10、FN 7。原流程送審 76，合併部位 80，再加兩項語意提示 82。新增第 3、77 列後其餘 18 份無差異，同批推導且未修正預測。語意候選開發集命中 2,722，含部位重疊 596。醫師 15 項皆陰性 12 份中 No Abnormalities 仍有 7 份為 0。
  - 收工重跑 .venv/bin/python -m unittest discover -s tests -p 搭配 test_cxr*.py、test_gb10*.py、test_dataset*.py，各 105、61、9 項通過，非完整套件。核對 R 下 P1.24.30～35 六批共 16 個產物雜湊。
- 已確認決策及原因：使用者要求今後 Excel 欄名、選項、問題、註解、工作表等保留英文專有名詞和縮寫，一般說明用繁中。見 AGENTS.md。既有 Excel 未改；沿用舊 exporter 須先檢查硬編碼中文。保留原文與人工修訂，No Abnormalities 獨立判定。
- 仍有效的約束／重要技術資訊：限授權院內本機，原文及樣本不上雲、不入 Git。疾病推論僅 REPORT；View 只作部位分流。答案、Other、列號不可當特徵。一般 worker 禁讀 holdout。投照及語意規則僅離線候選，未自動排除或改標。程式測試後分步提交，交接不自動提交或推送。
- 阻塞／尚待確認：醫師十題與部位判定待會議，未確認日期。正式準備度 12/28 為 BLOCKED 11 項，今日未重查。門檻、授權、病人及時間隔離、專用入口、權重核實與定版凍結仍待處理。inference.py 舊快照可能漂移。
- 檔案／規格／程式定位：docs/v2/cxr_trial.md、docs/v2/cxr_physician_plan.md、cxr_pipeline.py、cxr_scope_impact.py、cxr_semantic_review.py。基準 work/physician/pipeline-x561_mlq/audit.json、binary-ioux69tv/predictions.json（同父目錄）。R 下 scope-routing-iftj0w6i、scope-impact-msmd96xx、semantic-review-fjdaafw2 的 summary.json。醫師十題 work/physician/review-r0bhga4z/questions.xlsx。
- 下一步：
  - [ ] P0 核對 Git 與 Excel 偏好。P1.24.36 待確認，先重現 76→80→82，再逐條移除覆核條件，比較重疊、獨有攔截、額外全對送審與未審 FP/FN。保留原預測，不能把送審算成答對。
  - [ ] P1 取得醫師回覆後另存，確認例外與反例、補測試，定版後重啟 worker 並重新凍結。
  - [ ] P2 核准、隔離與門檻齊備後才做 P1.26，預測與評分分離。

## 下次開工
- 優先專案與第一個行動：Clinical Labeling V2，先核對 git status -sb、AGENTS.md、會議進度及 P1.24.35 基準。勿自行啟動正式驗證。
- 需補讀的特定來源（僅必要時）：docs/v2/cxr_trial.md P1.24.33～35 與上述三份摘要。
- 歷史位置：handoff/daily/2026-12-29.md，前次 handoff/daily/2026-12-28.md。
