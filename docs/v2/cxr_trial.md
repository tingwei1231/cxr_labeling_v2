# CXR 判定語意草案與合成測試

本階段用可重跑的合成句型確認欄位、判定方向與證據。尚未核准，未接入正式 worker。原型在 cxr_trial.py，直接執行只會送出六份內建合成報告到本機 vLLM。既有評估、醫師檔案和臨床發布限制保持原樣。

## 16 項輸出

15 個病徵採用同名英文詞，底線換成空格。三個較短的 ID 在試驗中限定為下列詞組。

| ID | 測試詞 |
|---|---|
| atelectasis | atelectasis |
| cardiomegaly | cardiomegaly |
| consolidation | consolidation |
| edema | pulmonary edema |
| effusion | pleural effusion |
| emphysema | emphysema |
| fibrosis | fibrosis |
| hernia | hiatal hernia |
| infiltration | infiltration |
| mass | mass |
| nodule | nodule |
| pleural_thickening | pleural thickening |
| pneumonia | pneumonia |
| pneumothorax | pneumothorax |
| tuberculosis | tuberculosis |
| no_abnormalities | normal chest radiograph |

## 暫定判定方式

第二輪也接受未標章節的開頭陳述，支援分號、同行章節標記、指定裝置句及少量完整詞組。X 指上表任一病徵詞。記錄原文 Unicode 半開區間、章節與來源。未定案時 label 留空。

| 文字或情境 | 試驗處理 |
|---|---|
| X is present、Persistent X、Improving X | POSITIVE，暫將改善中視為仍存在 |
| No X、X has resolved | NEGATIVE |
| Possible X、X cannot be excluded | UNCERTAIN，表示原文明示不確定 |
| 僅在 History 出現、沒有當前證據 | UNRESOLVED，不自動填陰性或 NOT_MENTIONED |
| 不支援的句子、只有比較資訊、無法評估 | NEEDS_REVIEW，整份保留待審 |
| 同項有不同判定 | 該項 NEEDS_REVIEW，保留各段證據 |
| Normal chest radiograph | no_abnormalities 為 POSITIVE。若另有陽性或不確定描述，正常項待審 |
| 有已定案的陽性病徵且無正常陳述 | no_abnormalities 為 NEGATIVE |
| 只有個別否定 | 不推導整體正常 |

各版本分開處理，不按列序決定最新版，不給整組打分。暫不映射數字。後續需確認間接描述、改善與消退、陰性和未提及的界線、正常與異常衝突、版本優先序及評估分母。未涵蓋自由文本、縮寫、混合子句或複雜時間關係。

## 本機試驗紀錄

首輪要求 Gemma 直接輸出標籤與引文，四筆引文一致，兩筆標籤一致。Possible pneumonia 被誤判為確定陽性，Normal chest radiograph 被誤判為正常項陰性。第二輪先抽取 quote、finding_id、cue，以程式映射並核對原文與控制句型。四筆均符合草案，另外兩句為 No pleural effusion 與 Improving consolidation。這是同組樣本調整後的介面測試，無法推估臨床準確率。未命中的自由文本仍需另行驗證。每句單獨請求，第一輪未測多目標、重試與完整任務統計。

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_cxr*.py'
.venv/bin/python cxr_trial.py
```

## 第二輪　多目標與覆蓋率

執行 `.venv/bin/python cxr_trial.py` 只對六份內建合成報告呼叫本機服務。新增兩組各三項的案例。每次請求限定 ID 與筆數，按 ID 核對，拒收缺漏、重複、錯誤引文或語意不符的整組回覆。最多重試一次。驗證依賴試驗規則，僅供檢查介面，不能據此自動核准未知語句。

首次執行共七次請求，三項因同行的 Impression 未被原型識別而整組退回。重現後修正原型分段並保留原文索引。重新執行六次請求、零重試，十項全部通過。四個舊目標和六個新增目標皆為指定合成案例。

執行 `.venv/bin/python cxr_trial.py --coverage` 只讀 fake_reports.xlsx 的 REPORT，逐版本計算，無模型請求。舊版控制句型在同批報告未能定案任何項目。新增完整詞組及格式後，512 份中 51 份至少定案一項，零份全部定案。8,192 項中直接命中 79 項，衍生 10 項，未決 757 項，待審 7,346 項。未對照舊版分數。由於用同一批報告整理詞組，數字只表示開發資料覆蓋率。

目前任一未支援句子都可能使整份報告待審。下一輪優先測試逐病徵保留證據、否定範圍與跨句衝突，避免直接忽略未知語句。正式 worker、中文介面與臨床規則包仍維持原狀。

## 第三輪　逐病徵處理與詞彙審核

15 個病徵各自累積原文證據。單一病徵發生不同判定或同時出現未解析的相關片段，只有該項轉待審。無完整命中時保留未決。含病史、否定、跨子句或錯字的局部命中不能自動確認陽性。整句需符合試驗語法才可定案，部分無標題的混合句仍可能漏判。

### 第四輪暫行補充（尚未經醫師覆核）

cxr-trial-v4 支援 no 或 no evidence of 開頭的病徵清單，接受逗號、and、or 或重複 no。每項均須符合既有詞組語法，整句保留為證據。另允許第 97 列的固定前綴 portable ap s/p cabg unremarkable heart size and position，不據此前綴推論整體正常。以 512 份合成報告比對 v3，只有第 97 列 edema、consolidation 從未決轉為陰性。此結果僅供開發驗證。

唯一的跨病徵判斷是 no_abnormalities，模型不直接填寫此欄。暫定有明確陽性則整體正常為陰性。明確正常敘述若伴隨陽性、不確定、待審或未解析描述，正常項轉待審。沒有整體正常敘述時，單靠 15 項缺少陽性不能推算正常。僅有正常敘述且其餘未提及時暫允許正常。上述判定仍供審核。

### 第五輪暫行補充（尚未經醫師覆核）

cxr-trial-v5 新增 linear atelectasis、patchy infiltrates，支援條列編號、帶尺寸的 mass 與 nodule、部分固定整句及不確定語句。保留整句位置。單獨的 clear lungs 仍不判為整體正常。

512 份合成報告共 8,192 項，相較 v4，161 項未決轉為 83 項陽性、73 項陰性和 5 項不確定。另有一份「Unremarkable heart size and position. Normal chest.」的整體正常由待審轉陽性。原有 541 項已判定標籤均未改變。共 703 項已判定、33 項待審、7,456 項未決。此為規則覆蓋統計，未驗證臨床準確率。

### 詞彙覆核（第三輪基準）

[候選詞表](../../configs/cxr-trial-terms.json) 包含 84 筆病徵與詞彙配對，其中 65 筆出現在本批。詞表由合成報告與補充候選組成，未經醫師確認。用詞與直接縮寫供受限句型比對。間接描述、縮寫線索、疑似錯字供定位及待審。部分固定整句另列於 cxr_trial.py 的 INDEX。無需上傳醫療資料。

執行下列指令另存新版，已有檔案不覆寫。先檢閱詞彙審核，再按詞號至原文索引核對否定、病史與語境。漏詞檢查列出 364 個未完整匹配的不同片段，其中 76 個無詞彙命中且不在裝置白名單。請在黃色欄建議新增、改歸類、適用限制或排除。回收後逐項審查，更新詞表和回歸案例，保留舊版本。請勿直接將原始詞表當作核准同義詞。

```bash
.venv/bin/python cxr_review.py --output work/cxr-review/CXR-v3-new.xlsx
.venv/bin/python cxr_trial.py --coverage
.venv/bin/python cxr_benchmark.py
.venv/bin/python cxr_benchmark.py --gemma-sample 24
```

### 本機計時（第三輪基準）

- 按來源列計 512 份。純規則含讀取及 JSONL 輸出共 0.0565 秒，每份 0.110 毫秒。直接 392 項、衍生 147 項、待審 34 項、未決 7,619 項。294 份至少定案一項，全部 16 項定案為零份。
- 使用固定亂數種子 42 不重複抽 24 份，單工呼叫已啟動的本機 vLLM Gemma 4 26B A4B。總計 88.51 秒，每份 3.69 秒。25 次請求含一次局部重試。每份僅送入 15 個病徵中的未決目標，模型產出 23 筆有唯一原文位置的候選，324 項空回覆留在未決。候選不自動定案。
- 計時從讀取合成 Excel 至關閉 JSONL 檔案，涵蓋規則、選用的本機請求、格式與引文檢查及重試。未納入載入模型、正式 worker 排隊、資料庫與人工複核。輸出在 work/cxr-benchmark。抽樣耗時不能代表全部 512 份實測；覆蓋率也不等於準確率。

## v5 全量推論基準（2026-12-18）

本機 NVIDIA GB10 使用單一 vLLM 實例載入 `gemma-4-26b-a4b-it`。本次以臨時批次腳本呼叫 `cxr_benchmark.candidates`，用戶端最多同時送出 16 個請求。服務設定為 `--max-num-seqs 1 --max-model-len 4096 --gpu-memory-utilization 0.85`。執行期間曾觀察到 1 個請求執行、15 個排隊。現有 CLI 仍逐份呼叫模型。

512 份合成報告共耗時 1,807.5 秒，平均每份 3.53 秒。共 522 次請求，含 10 次重試。模型處理 7,144 個未決病徵，另有 312 個未決整體正常項由規則保留。

| 模型處理結果 | 項數 | 後續狀態 |
|---|---:|---|
| 引文可唯一定位 | 371 | 待審，涵蓋 248 份報告，含陽性 261、陰性 88、不確定 22 |
| 空回覆 | 6,757 | 未決 |
| 重試耗盡 | 16 | 待審 |

共 8,192 項，規則已判定 703 項維持原值，待審 420 項（含原有 33 項），未決 7,069 項。引文位置已核對，候選語意尚未經醫師確認。本機結果位於 `work/cxr-benchmark/v5-full-i81a0vci/`，包含 results.jsonl、candidates.jsonl 和 summary.json。

## GB10 並行推論測試計畫

尚未調整服務或執行比較測試。主機有 20 個可用邏輯核心、121 GiB 系統記憶體。服務閒置時量得可用記憶體 7.9 GiB、已用交換空間 3.0 GiB。優先測試單一模型實例的連續批次處理。

1. 保存原始啟動命令、模型與 vLLM 版本及還原方式。固定亂數種子 42 抽取同一組 64 份合成報告，保存來源列號與順序。
2. 固定模型、提示詞、取樣參數、重試策略與用戶端並行上限 16。依序測試 `--max-num-seqs` 為 1、2、4、8、16。每組暖機後重複量測三次。若要測試 32，先確認記憶體餘裕，並以相同的 32 個用戶端並行上限重測對照組。
3. 記錄總耗時、每分鐘報告數、每份延遲中位數與第 95 百分位數、執行及排隊數、GPU 使用率、可用記憶體、交換活動、KV 快取使用率、逾時、重試及失敗率。
4. 以並行上限 1 為基準，按來源列與病徵比對候選標籤、原文位置、空回覆和待審原因。若發生記憶體不足或服務不穩，停止升級並還原原始設定。
5. 排除錯誤率升高或有未釐清判定差異的設定，依吞吐量中位數選擇配置，再用 512 份報告驗證。加速倍率依同批實測耗時計算。
