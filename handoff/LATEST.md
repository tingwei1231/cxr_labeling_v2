# 工作交接 2026-12-23
- 範圍：clinical-labeling-v2
- 更新時間：2026-12-23 17:00（Asia/Taipei）
- 狀態：收工；完整性：部分
- 來源：12/22 最新交接、本次 12/23 開工至收工對話、使用者提供的 GB10 日誌、本機 Git、規格、測試與回測輸出。未覆蓋其他未提供的 Session 或平台。

## 專案：Clinical Labeling V2
- 目標／驗收條件：依醫師既有標註找出可重現的 CXR 判定條件，離線比較每項改善及新增錯誤，縮小待確認問題範圍。
- 最新狀態（已完成／進行中／未驗證）：完成 P0 至 P1.15 開發集回測。P1.16 為下次建議，尚未實作。main 74bad09，較本機 origin/main 領先 1。程式、文件及交接未提交，多個新檔未追蹤。正式 worker、原始答案與凍結預測未更改。
- 今日重要變更／成果（附來源、必要數值與測試狀態）：
  - P1.12 核對醫師 100 份 × 16 欄，172 筆 1、1,428 筆 0，無 -1。正規化後 95 組，無重複答案衝突。醫師資料與 512 份合成報告分開處理。
  - P1.14 本機 Gemma 二元模型 TP 165、FP 10、TN 1418、FN 7，F1 95.10%，84 份全對。既有明確規則只判定 34 項，與模型合併後逐項未變。
  - P1.15 模擬加入肋膈角消失及乳頭影限制，11 次命中，修正 4 筆積液漏判與 2 筆結節誤判，未新增錯誤。TP 169、FP 8、TN 1420、FN 3，F1 96.85%，90 份全對。餘 10 份共 11 項分歧：無異常 6、心臟大小 2、胸膜增厚 2、肺不張 1。
  - 收工重跑 .venv/bin/python -B -m unittest discover -s tests -p 'test_cxr*.py' 通過 57 項，改用 'test_physician.py' 通過 2 項，git diff --check 通過。完整套件先前因缺 pytest 無法載入 test_app、test_contracts，未完成全套驗證。
- 已確認決策及原因：優先利用既有醫師答案，再詢問無法推導之處。依使用者裁決，P1.13 的 4 筆合成方向分歧記為模型錯誤，3 筆肺炎不確定採 0，七筆另存。不可跨批次套列號。二元 0 仍無法區分未提及與明確否定。
- 仍有效的約束／重要技術資訊：限授權本機，無雲端上傳。只從 REPORT 抽取特徵，禁止使用答案、Other 或列號作推論依據。Other 僅供事後分層。原始資料、預測與醫師意見不可覆蓋。開發集已用於反推，不能宣稱獨立臨床驗證。P1.16 不需 GPU。
- 阻塞／尚待確認：無異常 6 筆為 5 FP、1 FN。其餘 15 項全 0 的 12 份僅 5 份標無異常。不能直接反推正常。胸膜、心臟及肺不張例外仍待醫師確認。正式發布、獨立驗證、並行 64 均未完成。
- 檔案／規格／程式定位：docs/v2/cxr_physician_plan.md、docs/v2/cxr_trial.md；cxr_induction.py、cxr_backtest.py、cxr_enhance.py。work/physician/ 下有 induction-7_gh88x8/physician-questions.xlsx、binary-ioux69tv/{predictions.json,metrics.json,evaluation.xlsx}、enhance-g_v7ar_0/{analysis.json,review.xlsx}。重跑 .venv/bin/python -B cxr_enhance.py 會建立新目錄。僅重做模型推論時才用 bash run_cxr_backtest.sh，需 Docker 或互動式 sudo。
- 下一步：
  - [ ] P0 P1.16 先核對 git status、凍結預測雜湊及 review.xlsx「無異常對照」。對 100 份以 REPORT 分析非目標異常、術後、器材、骨折否定及輕微胸膜變化。完成條件為重現 6 筆分歧，對照 12 份，列出模擬前後 FP、FN、修正及新增錯誤，條件不足即保留待審。
  - [ ] P1 合併兩份覆核表的重複問題，保留醫師判定界線與反例，補邊界測試，重跑 CXR 及醫師測試。
  - [ ] P2 待醫師覆核及獨立資料驗證後再評估正式 worker。開發集改善不得直接發布。

## 下次開工
- 優先專案與第一個行動：Clinical Labeling V2，從 P1.16 無異常分歧開始，保留所有未提交檔。
- 需補讀的特定來源（僅必要時）：cxr_enhance.py 的 proposals、context、run，cxr_backtest.py 的 score，最新回測「無異常對照」與「醫師待確認」。
- 歷史位置：handoff/daily/2026-12-23.md
