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

### 拒收原因重試 A/B

在有 Docker 權限的 GB10 執行 `bash run_cxr_p1.sh --retry-ab`。同一個暫時容器固定服務端與用戶端並行 32，依序執行 baseline、feedback，各暖機 32 份後測同批 512 份合成報告。只有 feedback 組在首次欄位驗證失敗後，於重試提示加入病徵、拒收代碼與修正說明。連線錯誤仍沿用原提示。

查看輸出目錄的 `retry-summary.json` 與 `retry-diff.json`。各組 differences 相對 v5，changes 為兩組直接差異。retry_outcomes 按病徵區分重試取得引文、空值及耗盡，未出現的計數視為零。檢查候選增減、引文位置、標籤、API 錯誤和每分鐘處理量。空值增加也可能降低耗盡數，須逐項覆核。單輪固定順序可能受快取與模型波動影響。

### P1.2 時間語意重試 A/B/C

執行 `bash run_cxr_p1.sh --retry-abc`。延用 A/B 的設定與順序，再跑 temporal 組。C 組僅在 B 組的欄位重試提示增加時間語意要求。純病史或已完成治療不能單獨支持當前陰性，缺乏當前證據時可回傳空值。首次請求、傳輸錯誤重試、引文驗證與待審規則保持不變。

- `retry-summary.json` 最上層 changes、candidates 與 `retry-diff.json` 仍為 A 對 B。另列 baseline-vs-temporal 及 feedback-vs-temporal，逐項差異在同名 JSON。
- `retry-review.json` 收錄任何一組重試的列號與病徵，另固定追蹤第 4、294 列 tuberculosis 與第 9 列 pneumonia。shared_retry 表示三組該項皆重試，先比對 first_rejection 是否相同，再按 span 回查本機合成報告。未重試項目無法用來判斷重試提示效果。
- 優先檢查第 4 列有無把純病史當陰性、第 294 列是否引用當前敘述、第 9 列引文能否支持候選。分開核對空值與耗盡，避免把遺漏誤判為改善。單輪結果需人工覆核。

### P1.3 病史引文檢查 B/D

執行 `bash run_cxr_p1.sh --retry-bd`。同一容器依序測 feedback 與 history，沿用並行 32、每組暖機 32 份與全量 512 份。原有 A/B、A/B/C 與正式 worker 不套用 D 組規則。

D 組先驗證格式與唯一逐字引文，再檢查引文與同句前文的 h/o、history of、completed treatment（不分大小寫，句界為句點、問號、驚嘆號、分號或換行）。首次命中 historical_quote 時要求另找當前證據。若重試才命中，或重試仍引用病史、回空值（empty_after_history）或失敗，保留 NEEDS_REVIEW / MODEL_RETRY_EXHAUSTED。最多兩次請求。此規則可能誤攔同句不同病徵，也無法辨認所有歷史寫法或驗證泛稱正常的引文是否支持特定病徵。

查看 retry-summary.json 的 history_outcomes（按列號和病徵去重），quoted 仍需覆核，pending_review 是未取得合格替代引文的子集，已計入耗盡。retry-diff.json 比較 B 與 D。retry-review.json 含第 4、9、156、294、363、410 列及所有重試項目。第二次拒收原因見 history/1-rejections.json。檢查第 294 列能否擷取當前描述，並追蹤新增待審量與速度。

### P1.4 病史引文回收 D/E

執行 `bash run_cxr_p1.sh --retry-de`，同容器依序測 history 與 recovery，各暖機 32 份、全量 512 份，兩端並行 32。D 保留原設定。E 僅對第二次請求才首次命中 historical_quote 的病徵，合併送出一次附病史原因的第三次請求。第三次空值、無效引文或請求失敗都保留待審。若請求出錯，沿用既有 benchmark 中止檢查。

E 在引文前文另辨認 heart size、cardiac silhouette、both lung fields、both lungs 搭配 is、are 或 cannot be 的分句，限定病史線索範圍。引文本身的病史線索仍檢查。第 482 列用來觀察句界，泛稱正常仍需覆核是否支持特定病徵。第 294 列追蹤當前證據。兩項變更同時測試，單輪整體差異無法歸因到任一項。

各組 summary.json 的 history_metrics 按病徵統計 history_flagged、history_quoted、history_exhausted。曾命中病史者歸在此類，其餘耗盡依最後原因分 format_exhausted、request_exhausted。third_requests 是額外請求數，third_findings 和 third_quoted 是額外請求涉及及取得合格引文的病徵數。total_review 包含所有 NEEDS_REVIEW。零值計數可能省略。retry-diff.json 比較 D/E，retry-review.json 彙整重試與固定追蹤列，詳細原因在各組 1-rejections.json。取得合格引文仍須確認語意。

### P1.5 病史遮蔽小型配對實驗

執行 `bash run_cxr_p1.sh --mask-pilot`。同一暫時容器依序送出 16 次請求，每例交替 full、masked 順序。固定模擬已收到 historical_quote 的一次重試，兩組只有輸入報告不同，不測首次錯誤率或吞吐量。實驗獨立於 D/E 和正式 worker。

合成 Excel 第 294 列測當前引文，第 4、156 列為純病史對照，另有五個人工合成案例。僅遮蔽恰好一段符合指定病徵、具明確結尾的既知病史，用等長空格保留位置；無法確認範圍時停止。模型回覆須通過完整原文唯一逐字驗證、可見位置與病史檢查。

查看輸出目錄的 mask-pilot.json。先比較第 294 列 evidence_match 和 cue，再檢查兩例 history_only_empty、五例合成案例的引文與 cue。evidence_match 要求涵蓋指定文字（允許省略句末句點），第 294 列沒有醫師標籤，只比較引文。partial_evidence、outside_evidence、unexpected_candidate 等均需人工檢查。所有結果均維持待審。若有 request_error，輸出保留並以失敗結束。報表只記案例、病徵、結果、cue 與原文位置，不含報告或回覆原文。

### P1.6 否定語意一致性 F/G

執行 `bash run_cxr_p1.sh --cue-pilot`。沿用 F 的 8 例，再加 6 例（不能排除、明確否定、陽性及其他病徵否定）。每例僅送一次遮蔽後請求，F 與 G 共用回覆。G 在原文引文驗證後，檢查包含該位置的完整分句。僅支援指定的 pneumonia 和 tuberculosis 句型，規則不讀取案例預期答案。遇到複合語句或未涵蓋的表達就保留未判定。所有項目維持 NEEDS_REVIEW，不覆寫模型 cue。

查看 cue-pilot.json。masked 是原 F 輸出，check 為 consistent、cue_conflict、unclassified 或 no_candidate。consistent 僅表示符合規則。metrics 的 flagged_mismatch、missed_mismatch 比較 G 標記與合成案例的 cue_mismatch，other_flags 需逐項核對。第 294 列沒有預設方向。計數未列者為零。此實驗衡量衝突偵測能力，不能用作臨床準確率。

### P1.7 病史與遮蔽拒收診斷

沿用 `bash run_cxr_p1.sh --cue-pilot` 的 14 例及既有提示。舊 historical_or_hidden 拆為以下 outcome，仍拒收且保持 no_candidate。先檢查可見性，再區分病史出現位置。

- inside_mask 表示引文全在遮蔽範圍，crosses_mask 表示部分交疊且文字不再相符。
- history_in_quote 表示引文本身有歷史線索，history_in_prefix 表示線索來自前文。
- history_before_boundary 表示引文以分句標點開始，病史線索在前文，需核對是否句界誤攔。暫不裁切引文或自動放行。

在 cue-pilot.json 的 masked.diagnostic 查看 quote_span、mask_span（從零起算、右端不含）、overlap_chars、visible 及 history_match。完整原文組的 mask_span 為 null。只有原文可唯一定位的此類拒收才有診斷，不記錄引文或模型回覆原文。tb-present、tb-exclude 的遮蔽範圍均為 [0, 16)，第 16 字元位置是句點，當前敘述從 18 開始。舊報表缺少拒收位置，不能據此回推實際原因。

### P1.8 遮蔽後引文邊界正規化

沿用 `bash run_cxr_p1.sh --cue-pilot`。僅當原引文已通過唯一逐字驗證、拒收原因為 history_before_boundary、起點恰等於遮蔽區終點且完全可見、無交疊時，才允許移除開頭的一個句點和緊隨的水平空白，並要求後面接英文字母。重新驗證裁切後的原文唯一性、可見性與病史範圍。未通過者不產生候選。原始模型 cue 不變，G 組用新位置檢查方向，仍保留人工待審。

在 masked.normalization 查 original_span、normalized_span、mask_span。第 294 列及原本有效候選不需裁切。tb-exclude、tb-present 若再次從位置 16 開始，預期改從 18 開始。是否 evidence_match 仍取決於實際 cue。P1.7 的拒收紀錄沒有保存 cue，離線回放只能確認位置與不同方向的處理。

### P1.9 全量整合 D/H

執行 `bash run_cxr_p1.sh --retry-dh`。沿用 v5 全量資料核對與獨立容器，固定兩端並行 32，依序執行 history（D）與 integrated（H），各暖機 32 份再測 512 份合成報告。兩組各自推論，單輪差異含模型波動。正式 worker 不變。

H 先執行 D。對曾命中 historical_quote 且最終耗盡的病徵，若 F 的指定句型可唯一定位病史，才對該病徵另送一次遮蔽請求。多個病徵各自遮蔽，第三次請求數按實際單病徵請求計。無唯一遮蔽區、空值或拒收仍維持待審及耗盡。新引文使用 P1.8 原文驗證，不依賴小型案例的預期答案。G 檢查 H 的所有候選，限肺炎及結核病支援句型。方向衝突保留模型標籤、引文及 NEEDS_REVIEW，原因改為 MODEL_CUE_CONFLICT。衝突仍算 quoted。

- `retry-summary.json` 的 integrated.integration 記錄 mask（含 no_unique_mask）、checks、normalized；unsupported 為未涵蓋病徵，unclassified 為未辨識句型。history_metrics.third_quoted 表示遮蔽後取得合格引文，並未驗證臨床方向。
- `retry-diff.json` 包含狀態、原因、候選及引文位置的直接差異。`retry-review.json` 收錄固定追蹤列、兩組重試項目及 H 的所有方向衝突。先檢查第 294 列有無遮蔽與當前引文，再核對第 4、156 列及方向衝突。若未觸發遮蔽，不能將回收歸因於 F。
- `integrated/1-audit.json` 保留逐列病徵、遮蔽結果、位置與方向檢查，`integrated/1-rejections.json` 保留各次拒收。兩份均不儲存報告或模型回覆原文。

### P1.10 I 組離線引文關聯性覆核

執行 `.venv/bin/python -B cxr_evidence.py retry-dh-4qg1jA8z`。只讀取本機合成資料、指定 D/H 批次的 Excel 列號清單及 integrated 結果。逐項核對原文範圍、唯一性、模型標籤、稽核位置與總數。輸出至同批次 evidence-i/review.csv 及 summary.json，重跑會更新這兩個衍生檔。無需 Docker，不會更改候選或正式 worker。

review.csv 依 possible_mismatch、unclassified、related、direct 排序。這些為詞彙比對結果。direct 含病徵名稱、縮寫或已知拼寫變體，related 僅命中相關描述，possible_mismatch 限指定交叉配對且未命中目標或相關詞，其他列為 unclassified。markers 只標註引文用語，不推導方向。cue_check 保留 H 組既有結果。summary.json 的 label_variants 彙整同病徵、引文忽略首尾空白、大小寫與句尾句點後相同但標籤不同的列號，須回查上下文。詞表依該批次建立，分類比例不可作為獨立驗證準確率。

### P1.11 J 組離線一致性與醫師優先覆核

執行 `.venv/bin/python -B cxr_consistency.py retry-dh-4qg1jA8z`。讀取原 H 批次並沿用 I 組比對，輸出 consistency-j/priority.xlsx 和 review.json。重跑另建帶序號目錄，保留舊表與醫師意見。僅供本機合成資料覆核，不含報告或引文原文。

P0 為指定交叉引用、明確方向衝突或不確定用語搭配非 UNCERTAIN 標籤。P1 補列同病徵同引文但方向不同的其他候選，以及泛稱正常或未判定病徵關聯的項目。每筆只排一次，原因可重疊。P2 留在完整 JSON，未警示不代表通過。c/w 不推導方向。工作簿依原始列號與引文位置回查合成資料，意見欄僅供討論，不自動回寫。規則來自本批次，不能用旗標數推算臨床正確率。

### P1.22.4 GB10 實測（2026-12-24）

本機 work/cxr-benchmark/gb10-05D7opyi，固定 64 clients，512 份合成報告，每組一次。
已核對 v5 基準、輸出、資源取樣及三組逐欄差異。三組請求錯誤率皆為 0，GPU 使用率峰值皆為 96%，無 swap out 或監控錯誤。

| max-num-seqs | 份/分 | P95 秒 | 等待峰值 | 系統最低可用 MiB | KV 峰值 | 重試耗盡欄位 | 與 v5 不同欄位 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 16 | 125.65 | 32.46 | 48 | 9381 | 0.89% | 2 | 35 |
| 32 | 204.55 | 21.08 | 32 | 10413 | 1.63% | 14 | 49 |
| 64 | 327.21 | 15.01 | 0 | 9889 | 3.04% | 2 | 32 |

系統可用記憶體與 KV 比例無法換算為 GPU 實際用量。各組皆有 invalid_cue、quote_not_found 各一欄耗盡。
32 額外出現 12 欄 blank_quote，集中在兩份報告，其中一份占 11 欄。單輪無法判定原因。

| 組別 | 任一欄位內容差異數／涉及報告 | 候選標籤差異數／涉及報告 |
|---|---:|---:|
| 16 vs 32 | 30／19 | 11／10 |
| 16 vs 64 | 13／12 | 7／7 |
| 32 vs 64 | 25／13 | 6／5 |

差異包含證據位置、狀態或原因碼。候選標籤比較含空值。v5 是歷史輸出，無法據此估算準確率。
下一輪優先測 64。同一配置再跑兩輪，對照組內與跨組差異、重試耗盡和延遲，再評估部署。正式設定維持原值。

### P1.22.5 並行 64 複測流程

執行 `bash run_cxr_p1.sh --repeat-64 gb10-05D7opyi`。沿用首輪映像與 512 份合成報告，固定 64 clients。
第 2、3 輪共用新啟動的服務，各自暖機，觀察連續運作。中斷後重用同一指令，跳過已驗證的完整輪次。
原始 64/ 與 64.log 保留。結果另存 64-repeat-2/、64-repeat-3/ 與 64-stability.json。
以三輪吞吐量、P95、資源、重複耗盡欄位與候選標籤完全一致的報告數評估穩定性。

### P1.22.5 三輪結果（2026-12-24）

已從 gb10-05D7opyi 的 64、64-repeat-2、64-repeat-3 逐欄重算並核對 64-stability.json。
每輪同一批 512 份合成報告，64 clients，後兩輪共用服務。

| 輪次 | 份/分 | P95 秒 | 請求數 | 重試耗盡欄位 |
|---|---:|---:|---:|---:|
| 1 | 327.21 | 15.01 | 521 | 2 |
| 2 | 326.26 | 14.97 | 521 | 2 |
| 3 | 339.42 | 14.38 | 520 | 13 |

吞吐量中位數 327.21 份/分。1,562 次請求未記錄傳輸或請求錯誤。取樣等待峰值與 swap out 均為 0，
GPU 使用率峰值 96%，系統最低可用記憶體 9,349 MiB。這是短時吞吐量測試，未涵蓋長時間負載。

三輪候選標籤全同 504/512（98.44%），合併比對原因碼後 503/512（98.24%），
再含引用位置及決策狀態的四欄全同 494/512（96.48%）。8 份共 11 個候選標籤變動，
其中 8 欄在空值與有值間變動，3 欄在 POSITIVE 與 UNCERTAIN 間變動。空值不代表陰性。

合成檔第 4 列 tuberculosis（invalid_cue）與第 9 列 pneumonia（quote_not_found）每輪皆耗盡。
第 3 輪另有第 127 列 11 欄 blank_quote，與並行 32 的同列同欄相符。這些欄位候選標籤仍為空，
僅比較標籤會漏掉失敗狀態。無法由此歸因於並行 64。

建議以 64 作為下一階段合成批次測試設定。正式 worker 維持原值。
覆核佇列應獨立識別 MODEL_RETRY_EXHAUSTED，並針對上述三列做回歸測試。
一致率只描述重複性，醫師覆核與獨立資料驗證仍待完成。

### P1.22.6 合成報告推論失敗覆核

cxr_concurrency.group 在 full 且非模擬時另存每輪的 1-review.json，計時區間不含覆核整理。
states 以合成檔列號及病徵索引。RULE_NEGATIVE 是規則陰性，CANDIDATE_NEGATIVE 仍待確認。
NO_CURRENT_EVIDENCE 表示未擷取到當前證據，可能未提及或只有病史，不應推定陰性。
INFERENCE_FAILED 以 MODEL_RETRY_EXHAUSTED 為準，獨立列入 failures，附各次拒絕原因。
空字串屬合法無引用回覆，純空白字串或只有空白引文的回覆視為 blank_quote。保留原有重試上限。

重播 gb10-05D7opyi 三輪並核對耗盡數 2、2、13。依合成列號及病徵去重為 13 欄、3 份報告。
本機一次性彙整檔位於該批次下的 failure-review-r898u0iz/review.xlsx。後續自動輸出為逐輪 JSON。
此處理限合成回測，未修改正式 worker 或醫師二元資料。

## P1.24.15 GB10 合成報告配對測試

在本機模型已啟動的環境執行。第一步列印新的工作目錄，待推論完整結束後，
第二步將 RUN_DIR 換成該目錄。評分器拒絕不完整或重複的配對，不覆寫既有報表。

    .venv/bin/python -B gb10_paired.py
    .venv/bin/python -B gb10_paired_report.py RUN_DIR

只以內建合成 Alpha、Beta 測試本機推論介面。陽性、陰性、不確定、多病徵、
長報告各 20 份，共 100 份、120 欄。長報告以重複的合成比較文字增加至
1,770～2,560 字元。多病徵組每份含兩個不同極性的目標。各組使用少量重複句型，
涵蓋範圍有限。沒有臨床樣本、規則分流、人工修訂、保留集或未提及類別。

- 原始設定及增加子句位置與指令的設定各執行一次，成對交替先後順序。
  兩者共用 settings.json，逐筆 enhanced 對應 clause_offsets。並行 1，
  temperature 0、max_tokens 256、停用 thinking。送給模型的內容限報告、
  目標欄名及規則，增強版另由原文計算子句位置，不傳答案。
- 依 inference.validate_reply 檢查可解析性、欄位、標籤與位置範圍，失敗重試一次。
  predictions.jsonl 記錄每次解析後的回覆或錯誤，以及含重試的逐份耗時。
  速度為各設定份數除以其累計耗時，不含啟動、檔案寫入、評分或排隊。
- 完整 200 筆結果才產生 summary.json、comparison.xlsx。以最後有效回覆比對合成
  標籤及精確字元區間，無效回覆全部計錯。整份正確要求所有目標同時符合標籤及位置。
  這是模型候選回覆的評分，未驗證正式 FINAL、臨床效能、模型權重或高並行吞吐量。

2026-12-28 實機紀錄位於 work/gb10-paired-1rg9ub_f/。200 筆均已配對，
重新開啟 Excel 核對各組統計及原始紀錄雜湊。原始與增加位置及指令兩組分別為
4、100 份有效回覆，0、92 份整份正確，97、0 次重試，39.91、28.55 份／分。
原始組 67 份缺目標、24 份目標不符、5 份標籤格式錯誤。改良組標籤正確 114/120，
位置正確 113/120，兩者均正確 112/120。五份長報告陽性回覆 NOT_MENTIONED，
兩份多病徵定位錯誤，一份不確定回覆陽性。保留預設關閉，需分離提示詞及位置影響，
另測未使用句型與長報告。不得以此成績作為正式驗證。

## P1.24.16 GB10 長報告與原文定位

    .venv/bin/python -B gb10_long.py
    .venv/bin/python -B gb10_long_report.py RUN_DIR

第一步產生新目錄，待推論結束後以該目錄替換 RUN_DIR。僅用內建合成報告，
原始預測及每次請求結果保存在 predictions.jsonl。完整 93 筆配對才輸出
summary.json、comparison.xlsx，包含分組摘要及原始報告字元區間。

- 獨立列出 P1.24.15 的全部七份陽性長報告，包含前次五份漏判及兩份正確。
  另設八種新句型，每種分別置於判讀段前、中、後，共 24 份（12 陽性、6 陰性、
  6 不確定）。此設計檢查位置影響，重複句型不代表獨立臨床個案。
- 同一模型、提示及 clause_offsets 設定，以單一並行輪替三種輸入順序。
  full 保留全文。sections 僅送唯一 Findings 或 Impression 段落。
  clause 從該段取唯一含完整單字 Alpha 的子句。無唯一判讀段落時退回全文，
  子句法遇到多個候選或缺少候選亦退回全文。不使用答案定位。
- 以原文的起點減去重建標頭長度作為位移，核對模型回傳的字元區間和原文相符後，
  比對完整證據與標籤。未回覆或標籤非陽性均計入陽性漏判。速度含準備、重試和位置還原。
- 此處只測單一目標、單一判讀段、明示 Alpha、無跨句修飾的合成情境。
  省略前後文可能遺失否定、時序與修飾資訊。正式推論及既有快照不變。

2026-12-28 GB10 實測 work/gb10-long-vio93lb4/，93 筆齊全，回讀逐份表及核對檔案雜湊。
新句型全文、判讀段落、子句依序為 23、23、16 份全對（各 24 份），速度 27.44、
32.12、34.76 份／分。全文將一份陽性判為不確定，段落在另一份回覆未提及。
子句標籤全對，但八筆區間短於預期。舊陽性全文回測僅 1/7 全對，上次為 2/7。
段落及子句均為 7/7，包含前次漏判五份。現階段優先擴測段落，保留全文對照，
不自動放寬位置驗收或覆寫原始證據。

## P1.24.17 GB10 段落擷取的上下文測試

    .venv/bin/python -B gb10_context.py
    .venv/bin/python -B gb10_context_report.py RUN_DIR

第一步輸出新目錄，推論結束後以該目錄替換 RUN_DIR。只測合成 Alpha、Beta 報告。
跨段否定、病史、矛盾、多病徵、無標準標題各六份。全文與 P1.24.16 段落法輪流先跑，
固定 clause_offsets。段落法在缺少或有多個判讀段時沿用全文。
分流模擬僅重用本輪模型結果，無第三次推論或實際送審。

- 單一判讀段之外提及目標或有無標題文字時保留全文。缺少、空白或多個判讀段轉人工。
  此策略只測字面關鍵字，未涵蓋同義詞、代詞、未明示目標的修飾語或同段內衝突。
- 六份矛盾報告不設唯一答案，不計入正確率。其餘 24 份共 30 欄，
  以當次陳述為準，僅病史提及時預期 NOT_MENTIONED 且無證據位置。
  證據遭刪指完整預期子句未保留在模型輸入，與模型本身是否判對分開計算。
- 原始回覆保存在 predictions.jsonl。summary.json 與 comparison.xlsx 分列各方法
  分母及共同可計分子集。轉人工不算成功。結果只描述合成候選，未修改正式工作流程。

2026-12-28 實測 work/gb10-context-zja4neh2/，60 筆實機回覆齊全，核對 Excel
摘要、同批比較及檔案雜湊。24 份可計分的 30 欄，全文標籤正確 27、段落法 19。
段落法刪除跨段否定六欄及多病徵兩欄的完整證據。全文的六個跨段否定標籤雖正確，
證據均未精確符合預設區間。分流模擬 14 份全文、2 份擷取、14 份人工；
同批 20 欄標籤正確依序為全文 17、段落法 9、分流 17，標籤和位置皆正確為
9、8、9。現階段不建議預設擷取。後續優先分析否定證據範圍及跨段指涉。

## P1.24.18 GB10 全文子句編號

    .venv/bin/python -B gb10_clause_id.py
    .venv/bin/python -B gb10_clause_report.py RUN_DIR

第一步印出本機工作目錄，60 筆完成後再以該目錄取代 RUN_DIR。
沿用 P1.24.17 全部 30 份合成報告及原答案，兩組都重跑全文，交替先後。
字元組用原始 clause_offsets 提示；編號組由相同切句函式列出全文子句，
只送編號和文字，要求以 clause_id 取代 start、end。其餘輸入為全文、目標欄名和規則。
兩組都在失敗時重試一次。編號組的提示及輸出格式一併改變。

- 每份從 1 起編號。未提及必須回傳 null，其他標籤必須是範圍內整數編號。
  程式依序號還原原文區間，核對文字並沿用 validate_reply 檢查。
  這只保證區間存在，無法保證模型選對子句或標籤。結果限候選，不改動正式 worker。
- predictions.jsonl 記錄每次解析結果或錯誤。評分重播有效編號，與已還原位置核對。
  原文位置使用字元索引，起點含、終點不含。矛盾六份不設單一答案，
  其餘 24 份共 30 欄（含兩欄未提及的空位置）。配對增減以標籤及位置同時符合為準。
- 非標準標頭 Current assessment、Report、Study summary 會被切入子句，
  六欄正確區間無法由整句編號表示。保留這些案例及原始分母，不依答案修補位置。
  速度包含回覆驗證與重試，單一並行，未核實模型權重。僅用於合成流程比較。

2026-12-28 實機結果 work/gb10-clause-id-jm6x5z07/。60 筆配對完整，
有效編號重播、Excel 分組回讀及雜湊核對完成。字元組與編號組的標籤正確依序
27、29 欄，標籤及位置皆正確 15、24 欄，整份全對 10、18 份。速度 16.56、
21.76 份／分。編號新增九欄全對，沒有原全對欄位退步。六欄未全對均有非標準標頭，
其中一欄另將陽性判為未提及。矛盾組有一份編號回覆通過格式檢查，仍須覆核。
保留正式設定，下一輪以新標頭和含冒號正文測試切句，避免誤刪語意。

## P1.24.19 GB10 非標準行首標題與正文冒號

    .venv/bin/python -B gb10_headers.py
    .venv/bin/python -B gb10_headers_report.py RUN_DIR

第一步輸出本機目錄，兩組完成後將 RUN_DIR 換成該目錄。30 份合成報告包含
P1.24.18 未全對的六份舊例、六種新增標題各兩份，以及十二份正文冒號案例。
兩組都送全文及編號子句，沿用相同提示和模型設定，交替先後順序。
僅調整子句清單的文字及對應位置，原始報告和正式推論流程維持不變。

實驗組只辨識 gb10_headers.HEADER 列出的行首英文標題，接受縮排、大小寫、
半形或全形冒號。跳過空標題，原文起點依實際匹配長度調整。時間、同一行後續句子
和未列出的標題不由新規則切分。既有標準段落仍由原始 clause_offsets 處理。
若正文行首與清單中的標題長得完全一樣，仍可能被誤判。

評分時重播有效回覆，依同一切句方法還原字元位置。標籤及完整位置須同時符合。
「正解可表示」只反映子句邊界，不表示模型選對。控制組的輸入未改動，模型仍可能
產生不同候選。前次失敗案例是針對性回測，新增標題也在預設清單中，不能外推至
未知標題或臨床表現。

2026-12-28 GB10 實測 work/gb10-headers-x2t1blb5/。60 筆完整，已核對雜湊、
重播有效子句編號並回讀 Excel。原切句與行首標題組全對 10/30、28/30，
新增 18 份、退步 0 份。舊例 0→6、新標題 0→12、正文冒號 10→10。
正文十二例均未改動切句。兩筆 Review of the report 的陰性案例中，
模型兩次回傳規則 ID absent 作為 finding_id，被 MODEL_TARGET_MISMATCH 攔截。
保留嚴格檢查，不將規則 ID 自動改成病徵 ID。

### P1.24.20 合成報告 JSON Schema 配對試驗

執行 `.venv/bin/python gb10_schema.py`，再以
`.venv/bin/python gb10_schema_report.py work/gb10-schema-目錄後綴` 離線計分。
沿用 P1.24.19 全部 30 份、全文與行首標題切句，另加 12 份雙目標，
要求目標順序與敘述順序相反，含第二病徵未提及。每份交替先跑不同格式，
同提示、同生成設定，每次請求只送一種 response_format。

json_schema 限制陣列長度、目標 ID、標籤及欄位型別。多目標仍可能重複，
程式端逐次核對 ID、子句編號、未提及的 null 與原文位置，失敗最多重試一次。
不補正錯誤 ID。逐欄全對須標籤及位置均對，整份全對須所有目標都通過。
位置統計包含正確空值。速度以各組完成份數除以累計請求時間，含重試。
單輪合成結果只適用本次案例與服務狀態，不代表臨床效能。正式 worker 維持原設定。

2026-12-29 GB10 實測 work/gb10-schema-4yrji61s/。84 筆重播、Excel 回讀及
三檔雜湊核對完成。一般 JSON → Schema 單目標 28→30/30，雙目標 12→11/12，
整份 40→41/42，逐欄均 52/54，重試 2→1，速度 31.25→30.42 份／分。
索引 15、27 的錯誤目標共 4→0 次。索引 38 退步，alpha 為 NOT_MENTIONED
卻兩次帶入 clause_id 1，觸發 UNEXPECTED_EVIDENCE，整份拒收。
維持程式端驗證，暫不導入正式流程。後續可比較依標籤限制 null 的 Schema。

### P1.24.21 條件式子句編號

執行 `.venv/bin/python gb10_schema.py --conditional`，完成後用
`.venv/bin/python gb10_schema_report.py work/gb10-conditional-目錄後綴` 計分。
重跑 P1.24.20 的 42 份合成報告，交替比較原 Schema 與條件式 Schema。
依全文切句建立 anyOf 的兩個分支，NOT_MENTIONED 僅允許 null，
其他標籤僅允許原文已有的子句編號。沒有子句時只允許未提及。
兩組均保留原程式驗證，不修補回覆。格式合法仍可能選錯標籤或證據。

2026-12-29 GB10 實測 work/gb10-conditional-11xckkjy/。84 筆重播，85 次回覆的
findings 均符合各自 Schema，已回讀 Excel 並核對三檔雜湊。原版與條件式均為
單目標 30/30、雙目標 11/12、總計 41/42。逐欄 52→53/54，重試 1→0，
速度 30.77→31.76 份／分。索引 38 原版因未提及仍附位置而整份拒收，
條件式保留 beta 正確陰性，卻將未提及的 alpha 判為陰性並引用 beta 的子句。
錯誤從可攔截變成格式合法的誤判，暫不採用。下一步可測試逐目標獨立請求，
核對未提及、明確否定與共用證據，並計算額外請求成本。

### P1.24.22 雙目標合併或分開請求

執行 `.venv/bin/python gb10_split.py`，完成後執行
`.venv/bin/python gb10_split_report.py work/gb10-split-目錄後綴`。
沿用 P1.24.20 原版 Schema、全文與行首標題切句。重跑雙目標索引 30～41，
另加共用同句證據的正反例 42～45。單目標原本只有一次請求，故不重跑。
每份交替先跑 joint 或 split。joint 一次送兩個病徵，split 依序各送一次，
只送所需目標及對應規則與 ID 清單。兩組均獨立驗證每個請求，失敗最多重試一次。

每欄需標籤及原文位置均對，未提及須無證據。整份需兩欄全對。
合併請求耗盡時兩欄均無有效結果，分開請求則保留另一欄的有效回覆。
「通過但錯誤欄」只計已通過驗證但標籤或位置錯誤的欄位。
速度按含重試累計耗時換算，僅代表單輪序列執行，未測並行吞吐量或 GPU 能耗。

2026-12-29 GB10 實測 work/gb10-split-r95zleh7/。重播 48 筆，Excel 回讀及三檔
雜湊核對通過。合併→分開，原案例 11→12/12，共用證據均 4/4，合計 15→16/16，
逐欄 30→32/32，通過但錯誤均 0 欄。索引 38 合併兩次 UNEXPECTED_EVIDENCE，
分開正確回傳 alpha 未提及且無證據、beta 陰性且引用第一句。無退步。
含重試請求 17→32，耗時 47.68→61.06 秒，20.13→15.72 份／分。
合成小樣本未證明臨床效能。後續可測試僅在合併驗證失敗時拆分，仍須另查
格式合法的錯誤。正式流程未變更。

### P1.24.23 合併驗證失敗後逐欄詢問

執行 `.venv/bin/python gb10_hybrid.py`，推論完成後執行
`.venv/bin/python gb10_split_report.py --hybrid work/gb10-hybrid-目錄後綴`。
重跑 P1.24.22 的 16 份，加上索引 46～49 同句否定與不確定各一個病徵。
三組獨立請求，依索引輪換先後，沿用原版 Schema、全文和相同生成參數。
joint 合併詢問，split 循序逐欄詢問，兩者每次失敗最多原樣重試一次。
hybrid 先合併一次，若未取得有效結果，直接逐欄重問，每欄最多重試一次。
HTTPError 中止試驗。分流不讀答案。逐欄失敗保留另一欄有效結果，
報表標記待人工覆核，不寫入正式佇列。

重播時核對分流所需的請求、重試次數與回覆。所有呼叫均納入請求數與時間，
轉逐欄不計為原樣重試。耗盡只計最終失敗的請求。整份全對須兩欄標籤與位置均對。
通過驗證的語意錯誤不觸發分流，另按合成答案計算「通過但錯誤欄」。

2026-12-29 GB10 實測 work/gb10-hybrid-9byhu6z3/。86 筆重播，含重試 89 次
回覆的 findings 通過各自 Schema。三檔雜湊與 Excel 三表回讀通過。
合併／逐欄／混合整份全對 17、20、20（各 20 份），逐欄全對 34、40、40
（各 40 欄），請求 23、40、26 次，累計 61.55、71.96、66.50 秒。
混合組索引 38、47、49 因 UNEXPECTED_EVIDENCE 轉逐欄，三份均恢復，
無待覆核。47、49 原先把明確否定判為未提及且附位置，若回傳 null 則可能通過。
三組本輪未見通過但錯誤欄。合成小樣本及單輪速度不能外推臨床或並行表現。
保留正式流程，後續可加入未見句型與長文檢查格式合法的誤判。

### P1.24.24 混合分流 100 份合成壓力測試

執行 `.venv/bin/python gb10_stress.py`，完成後用
`.venv/bin/python gb10_stress_report.py work/gb10-stress-目錄後綴` 離線重播。
只跑 P1.24.23 混合組，初次合併驗證失敗就依序逐欄請求，每欄最多重試一次。
單份只傳全文、目標與既有合成規則、切句及 Schema。先檢查每個非空參考片段
都能對應一個完整子句。客戶端最多同時處理 8 份，按完成順序寫入，
重播按索引與目標配對。時間以整批牆鐘計算，含排隊、分流及重試。

每組 20 份，每份兩個目標。30～49 為前次回歸，50～69 為同句對照，
70～89 為病史干擾（只在 History 提及的目標以當次未提及計），
90～109 為分段，110～129 為長文（30 個中性子句穿插兩個證據子句，
共 2,287～2,303 個字元）。新增 80 份重用部分句型並交換 alpha、beta，
不是 80 個獨立語意情境。分段與長文的目標、標籤及關鍵句對應。
合成標籤只適用本試驗，未使用醫師作答、院內報告或獨立驗證資料。

「直接全對」與「拆分全對」均要求兩欄標籤及原文位置正確，未提及需空位置。
拆分全對表示原合併請求未通過且拆分後兩欄均對，未與原樣重試做因果比較。
已通過欄位若標籤及位置都錯，歸入標籤錯。未通過欄位列缺欄，該份標記待覆核。
這裡的通過僅指候選回覆通過程式格式與位置檢查，沒有自動採納為正式結果。

2026-12-29 GB10 實測 work/gb10-stress-sxoglw3u/。重播 144 筆、含重試 155 次
findings 皆符合 Schema，程式端攔截 UNEXPECTED_EVIDENCE 44 次。八張表回讀及
四檔雜湊核對完成。363.39 秒，16.51 份／分。直接全對 75，拆分 22 份中
38、47、49、52 四份全對，合計 79/100。舊例 20/20，新增 59/80，依序為
同句對照 19、病史 0、分段 20、長文 20（各 20 份）。共 176/200 欄全對，
缺欄 11，通過但標籤錯 12、僅位置錯 1。11 份待覆核，另 10 份有錯未觸發覆核。
病史組 17 份拆分後均未全對。逐欄比對發現 13 個通過驗證卻錯誤的欄位恰好
全部引用 History，分布在 11 份，其中索引 76 同時有缺欄。這是本批觀察，
未證明拒絕病史即可修正語意。建議保留全文，另測段落來源限制與轉人工策略，
加入未見病史句型和當次證據正確的對照。正式流程未變。

### P1.24.25 依證據段落轉人工覆核的離線試驗

先執行 `.venv/bin/python gb10_history.py` 取得新增 32 份合成預測，再執行
`.venv/bin/python gb10_history_report.py work/gb10-history-目錄後綴 work/gb10-stress-sxoglw3u`。
輸出只寫在新增目錄。讀取舊批次時核對既有設定、預測及時間檔雜湊。
沿用 P1.24.24 全文混合推論。每份兩個目標，分流只依最終有效回覆的原文位置，
不使用正解、原先失敗嘗試或報告索引。覆核以整份為單位，不修改任何標籤。
三種策略離線共用相同的預測：

- baseline 僅在缺欄時轉人工。
- history 加上任何一欄的證據落在現行解析器辨識的 History 段落。
- extended 再辨識行首 Clinical history 冒號標題，至下一個已辨識段落為止。
  純正文提及病史、空位置及 Comparison 不單獨觸發。未修改共用段落解析器。

舊批次用於提出規則，與新批次分開統計。新增 130～137 為 History，
138～145 改標題為 Clinical history，146～153 改成 Comparison，
154～161 另在 Findings 或 Impression 明寫第二病徵當次狀態。
前三組只在過往描述提及的病徵依合成設定視為當次未提及。
四組交換目標並重用句型，不是獨立臨床樣本。「錯誤放行」指至少一欄標籤
或位置錯誤且未標記覆核。「新增覆核」扣除已有缺欄的報告。
試驗不寫入正式佇列，不能將轉人工算成答對。

2026-12-29 GB10 實測 work/gb10-history-twfndxec/。新增 66 筆、含重試 70 次
findings 通過各自 Schema，六張表回讀及來源、報表雜湊核對完成。舊例 100 份
原全對 79，history 及 extended 均使錯誤放行 10→0、覆核 11→21。
新增 32 份原全對 9。依 baseline／history／extended 順序，錯誤放行 19／12／6，
覆核 4／11／17，三者都保留 9 份全對。extended 新增 13 份覆核，
分別來自 History 6、Clinical history 6、當次對照 1。當次對照另有 1 份缺欄，
其餘 6 份全對。仍漏掉的 6 份均引用 Comparison（146～148、150～152）。
本批 Comparison 僅含過往描述，未涵蓋同段描述當次變化，不能直接推論
一律轉人工的成本或臨床效能。後續應加入當次變化、維持不變與純過往描述對照。

### P1.24.26 Comparison 時間語意分流試驗

執行 `.venv/bin/python gb10_temporal.py`，預測完成再執行
`.venv/bin/python gb10_temporal_report.py work/gb10-temporal-目錄後綴 work/gb10-history-twfndxec`。
回測 P1.24.25 的 32 份，新增 32 份各有一個 Comparison 目標和一個 Findings
對照目標。每組四個模板，交換 alpha 與 beta。合成預期為 162～169 僅過往
（當次未提及）、170～177 已消失（陰性）、178～185 明確持續存在（陽性）、
186～193 新出現（陽性）。不將此標註慣例推廣為臨床規則。

各策略共用同一批全文混合推論。extended 沿用缺欄或引用病史送審。
all_comparison 再將含非空 Comparison 的報告全送審。cited 只增加有引用該段者。
temporal 依該段提及的目標及時間詞檢查回覆，包括未提及且沒有位置的回覆；
時間詞與標籤不符、範圍不明或當次證據位置不符則送審。只模擬人工覆核，
不更改標籤、不寫正式佇列。時間詞與本批模板共同設計，沒有獨立驗證。
測試僅含單句單目標的 Comparison，不涵蓋複雜否定或跨段矛盾。

2026-12-29 GB10 實測 work/gb10-temporal-qrd8hwvy/。新增 52 筆含重試 55 次
findings 均符合 Schema，六表回讀與雜湊核對完成。新增四組全對 0、6、6、6
（各 8 份），合計 18/32。extended、all_comparison、cited、temporal 各覆核
3、32、31、14 份，錯誤放行 11、0、1、0 份，全對送審 0、18、18、0 份。
僅過往八份皆誤判陽性。176 已消失卻回答未提及，無引用導致 cited 漏審。
180、184 將 No interval change 判為陰性。回測前批 32 份，temporal
相對 extended 將錯誤放行從 6 降至 0，覆核從 17 增至 25，含 2 份全對。
維持合成候選，下一輪應固定時間詞規則並用不同句型、跨段當次證據與多目標反例測試。

### P1.24.27～29 報告層級切分與檢查部位覆核

院內離線工具 `cxr_real_split.py` 讀取 data/real 下唯一 xlsx 的 View 與
Report（亦接受 Reports），以及 data/physician 醫師 reports 工作表的報告與投照。
不讀醫師答案作特徵。原始 Excel 列號只作 source_key。成功切分以私有工作目錄
中的 split.json 為準。沿用已建立的目錄，勿重複建立或混用不同批次。

- NFKC、大小寫及空白正規化同文須整組分配。與醫師資料同文者只進 development。
  依組大小遞減、摘要順序處理，根據各投照類型對五分之一目標的累積差額決定分配，
  單筆組補餘額。保留同組內重複列與原文，空報告記錄於 empty_rows。審計為 REVIEW
  時需檢視組內重複；跨角色同文則阻擋。無病人或時間資訊，無法排除改寫、同病人
  跨組或時間洩漏。holdout 只是報告層級預留，不構成正式驗證資格或標準答案。
- 兩組均由 Store 登記。View 與部位提示分別儲存在 inputs、holdout-inputs 的
  scope.parquet，透過 source_key 對照，不送入疾病分類或推論。一般 worker 不接受
  holdout。角色隔離並非檔案加密，僅能在授權環境使用。
- cxr_exam_scope.assess 以固定規則檢查所有投照。Mix 或未知類別須覆核。
  報告開頭最多 320 字元、三行，在判讀或病史提示詞前尋找同段的部位與投照詞。
  OTHER_SITE_CUE 表示有非胸部線索，MULTI_SITE 表示亦見胸部名稱。
  NO_FLAG 僅代表未觸發。此法可能漏掉簡寫、分散在不同段的標題，亦可能誤標
  判讀中的部位名稱。不能用於自動排除、認定肺野完整或更改病徵陰陽性。
- `.venv/bin/python cxr_scope_review.py work/切分目錄` 僅輸出開發集覆核清單，
  已有檔案時不覆蓋。development-review.xlsx 含原文，不得上傳。先覆核部位線索，
  再覆核未定 Mix，人工結果另存，必要時院內核對影像或檢查醫令。判定不限於
  二分，可選胸部為主、多部位含胸部、其他部位為主、資訊不足。不得從預留組
  挑選病例作規則開發。切分與覆核均不影響正式 worker 或定版流程。

### P1.24.30 開發集投照名稱與檢查部位候選分類

在院內使用 `.venv/bin/python cxr_scope_patterns.py work/切分目錄`。只讀已登記
development 的 inputs 分片與 scope.parquet，按雜湊、路徑、列數與 source_key
核對。禁止以此工具探查 holdout。輸出位於切分目錄內新建的 scope-patterns-*
私有目錄。summary.xlsx 顯示互斥類別、胸部開頭及可複選的投照部位，
summary.json 記錄原覆核狀態與檔案雜湊。candidates.parquet 依原始列號對照，
candidate_review 保留所有舊旗標及 Mix，未替換正式分流、病徵或凍結輸入。

清理 Excel 換行編碼後，辨識報告開頭的胸部名稱、KUB 及包含雙肩的取景備註。
先移除雙肩取景備註再找其他部位投照線索，避免將取景要求直接當成肩部專片。
候選優先次序為 KUB、其他部位投照（含是否同時見胸部）、雙肩取景、
原標記仍待查、明示胸部、無法辨識。各類統計包含重複列。胸部標題不能保證肺野
完整，未辨識標題也不能證明非胸部。單純出現肺、心、骨折等判讀內容不足以
識別主檢查部位。預設不自動排除、放行或重新標記任何病例。

sample.xlsx 只限院內，含開發集原文。依投照類型、候選類別與舊旗標分層，
每層依正規化報告摘要排序取最多十個不同文本，包含未標記對照。
人工判定另存新檔。此為探索抽樣，未按母體權重抽取，不能據此宣稱整體準確率。
先確認其他部位主檢查與多部位合拍的界線，再確認 KUB、雙肩和明示胸部的 Mix。
資料不足時應選資訊不足，需查驗原影像或醫令才能確定的個案不強制二分。

### P1.24.31 檢查部位與附帶取景 A～E 候選

院內執行 `.venv/bin/python cxr_applicability.py work/切分目錄`。沿用 P1.24.30
的 development 讀取檢查，輸出於該目錄下新建的 applicability-*。只分析
報告前段的部位、投照名稱及取景備註，View 僅供分組。輸出為文字候選，
不能確認影像品質、是否拍到肺部或整份報告能否判讀所有病徵。

- A 有胸部投照名稱。B 另有包含雙肩等取景說明。
- C 其他部位有相鄰投照詞，未見獨立胸部投照名稱。肺部判讀語句不改變此分類。
- D 胸部及其他部位或多個部位類別有投照線索，未必含胸部。
- E 無法由標題判定。僅有取景備註、部位名稱或未辨識投照標題皆可能落入此類。
  不可將 E 全部當成非胸片或全部送審。短標題、非標準縮寫、同類部位多投照
  及判讀與投照混排仍可能造成漏判或誤判。

summary.xlsx 為彙總，candidates.parquet 保留原始列號、前輪候選與本輪判斷依據。
focus.xlsx 收錄全部 B 及有肩部、鎖骨或肩胛骨投照線索的 C、D。review.xlsx
依投照、類別、理由及前輪待查狀態分層，各層最多 6 份不同正規化報告，
B、C 最多 15 份。兩表可重疊，不可相加估計準確率。兩者均含原文，限院內使用。
人工抽查頁先獨立判定，另存副本後再按原 Excel 列核對候選頁，資訊不足時保留 E。
使用者指定的醫師原表 58、81 列供回歸檢查，非獨立評估。程式不更動前輪候選、
實際覆核、疾病標籤或 worker，未自動排除或放行任何報告。

### P1.24.32 E 類描述線索與抽查

院內執行 `.venv/bin/python cxr_scope_content.py work/切分目錄/applicability-批次`，
再執行 `.venv/bin/python cxr_scope_focus.py work/切分目錄/scope-content-批次`。
核對上輪檔案、開發分片、列號、投照及原覆核旗標。只分析 P1.24.31 E 類。
保留原 E 類、所有先前覆核及 Mix。沒有改動疾病分類或正式佇列。

移除可辨識的 History、Clinical history、Comparison 段及取景備註後，
按標點與換行切分。只計詞彙提及，否定句亦計。肺部搭配至少兩個其他區域，
或雙肺搭配至少一個其他區域，記為胸部多區域描述。其他區域為心臟、
中央胸腔相關詞與胸膜或橫膈相關詞。骨關節相關子句多於胸部相關子句，
且至少兩句或有肩帶、四肢、骨盆詞，記為骨關節主述；同一句可同時計入兩側。
明示可見範圍的措辭優先分組。這些描述不足以判定主檢查、影像涵蓋度或疾病。

summary.xlsx 及 summary.json 為彙總，patterns.parquet 以來源列號對照。
review.xlsx 依描述群組、投照、前輪覆核及肩帶詞分層，每層至多五份。
focus.xlsx 僅從前輪未標記者依序挑出可見範圍措辭合併骨關節線索、
有肩帶詞且骨關節句較多、有肩帶詞且兩類子句同數並各至少兩句。
依線索及投照分層，每層最多二十份。focus.json 記錄分層數量與檔案雜湊。
兩表均在層內依正規化報告摘要取樣，含原文只限院內，按來源列去除重疊。
首輪 120 份重點與 262 份分層抽查重疊 40 列。先獨立確認原文，必要時核對醫令
或原影像，無法判定保留 E。沒有人工標準答案前，不以分組筆數計算準確率。

### P1.24.33 投照與描述整合分流回歸

院內執行 `.venv/bin/python cxr_scope_routing.py work/切分目錄/scope-content-批次`。
從 P1.24.32 追溯 P1.24.31，核對批次與開發集分片後逐列重算。
只使用 View 與 Report，醫師工作表依切分時記錄的檔案雜湊辨識。
疾病答案、Other、醫師原表列號不參與分流。原表列號僅供追查，標題為第 1 列。

1. 投照 C、D 優先覆核。只對 E 評估描述線索，依序檢查可見範圍合併骨關節、
   肩帶且骨關節句多於胸部句、肩帶且兩類各至少兩句並列。命中也列優先覆核。
2. 剩餘的 B、Mix、未知投照及前輪覆核標記列保留覆核。
3. 未命中上述規則的 A 或 E 中胸部多區域描述列一般候選，其餘列資訊不足。
   四組互斥，優先覆核與保留覆核合計為候選覆核量。資訊不足不等於非胸片。
   無自動放行、刪除或改動任何影像、標籤、正式佇列或預留集。

輸出 scope-routing-* 下的 summary.xlsx、summary.json、routing.parquet 及
physician-review.xlsx。後者含原文，僅院內使用。先在獨立判定頁選主部位和
是否需覆核，另存副本後再依原表列比對程式分流。主部位適用性沒有完整標準答案，
不可把既有疾病標註當作部位標註，或將新增覆核當成誤判。醫師 100 份屬開發回歸，
使用者指定的第 58、81 列是已知案例，不能外推為獨立驗證的準確率。

### P1.24.34 部位分流與疾病欄位差異

院內執行 `.venv/bin/python cxr_scope_impact.py work/切分目錄/scope-routing-批次`。
限定已核對的醫師 100 份開發集，使用 P1.24.33 分流、凍結 binary 預測與
pipeline-x561_mlq 預設回放，不啟用候選補正。先驗證文字順序、預測雜湊、
100 筆原始處理紀錄和來源，再逐列核對醫師標註及部位分流。相同報告可能有多筆，
不可用報告字串作唯一鍵。cxr_backtest.py 在原批次後加上開發集讀取限制，
本次仍完整重現原始紀錄。無任何 worker 或標註寫入。

各方案均保留原送審，分別加入 C/D、所有優先覆核、全部部位覆核。
比較分母為各方案未送審份數，每份 15 項疾病與無異常共 16 欄。全批凍結
結果不變，送審不計為答對或已修正，無相應人工結論前不自動跳過欄位。
work 下的 scope-impact-* 產出 impact.xlsx 和 summary.json，限院內使用。

本次回歸原始 FP 10、FN 7。原送審 76 份，未送審 FP 3、FN 1。加入優先覆核
新增原檔第 58、81 列，攔下第 58 列無異常 FP。再加入其餘部位覆核新增
第 54、88 列，未多攔下欄位差異。第 61、66、101 列原已送審。
未送審差異為第 3 列肺不張 FP、第 77 列胸膜增厚 FP 及無異常 FN。
疾病差異無法證明投照部位或解釋醫師標註原因，部位適用性仍待確認。

### P1.24.35 肺部縮小與肺尖胸膜變化的候選覆核

院內執行 `.venv/bin/python cxr_semantic_review.py work/切分目錄/scope-impact-批次 work/切分目錄/scope-routing-批次`。
重播 P1.24.34 凍結輸出與醫師對照，檢查來源、報表及分流一致後才比較。
僅以報告觸發，原先已送審者不重複計入。以句號、分號、問號及驚嘆號分段，
同段出現肺部與縮小詞，或含肺尖胸膜變化片語，列為候選。排除可辨識的
病史、比較段及同段否定、不確定或過往用語。全文另見對應病徵明詞也不觸發。
這是探索用詞彙篩查，同段可能有不同主詞，跨句語意、未辨識標題或其他寫法
仍會漏判。無法由文字共現推定模型推理原因。沒有改標、啟用 worker 或讀取預留資料。

原表第 3、77 列用於推導候選，合併策略送審 80→82 份，其餘 18 份沒有欄位差異，
不能解讀為獨立效能或已修正原始 FP/FN。第 73、77 列肺尖變化標註相反，不能
單憑同一片語統一改標。醫師 15 病徵皆陰性的 12 份中，無異常為 0 有 7 份，
為 1 有 5 份。此對照僅用來檢查標註一致性，未將答案作為特徵。

開發集報告列合計命中 2,722，與部位候選覆核重疊 596，尚未計全開發集疾病
推論的送審重疊。扣除醫師同文後命中 2,721 列，正規化後 2,678 種。
輸出 semantic-review-* 的 impact.xlsx、summary.json 及 review.xlsx。
抽查表含原文，限院內另存。各線索排除醫師同文後依正規化摘要取最多五份，
同列可有多個線索。51 份抽查涵蓋直接明詞及保留情境等對照，無獨立答案，
不能用來估計整體準確率。需由醫師釐清側別、程度、明詞及無異常判定界線。

### P1.24.36 逐項移除送審理由（開發集）

執行 `.venv/bin/python cxr_review_ablation.py ROUTING IMPACT SEMANTIC`，依序指定
同一切分下的 scope-routing、scope-impact、semantic-review 產物目錄。
重播凍結的 100 份，核對前兩階段摘要，輸出 review-ablation-*/summary.json。
每次從完整策略移除一個已命中的理由，保留其他理由（含 model_conflict）。
overlap 是同時有其他理由的份數，unique_exact、unique_wrong 是僅靠該理由
送審且 16 欄全對、有差異的份數。without 的 FP、FN 按未送審欄位統計。
各項效果不可直接相加。

原流程、加入部位、再加入語意分別送審 76、80、82 份，未審 FP/FN 分別
3/1、2/1、0/0。14 個理由中，單獨移除 candidate:normal-v1 可少送審
39 份全對案例，仍送審 43 份。移除 priority:C、apical_review、lung_review
各漏掉一份有差異的報告。原始 FP 10、FN 7 不變。此為同批探索結果，
不能據此自動放行或推定獨立效能。

### P1.24.37 normal-v1 一致性與單欄錯誤注入（離線）

執行 `.venv/bin/python cxr_normal_stress.py ROUTING IMPACT SEMANTIC ABLATION`，
前三個目錄同 P1.24.36，最後指定 review-ablation-*。重算並比對前次摘要，
輸出 normal-stress-*/summary.json。僅模擬免審，要求完整 binary、原值未變、
唯一事件有證據且未套用、規則與模型 No Abnormalities 同為 0，且無任何其他
pipeline、部位或語意覆核理由。醫師答案只用於核對及計分。

100 份中 74 份命中。4 份衝突均為 No Abnormalities FP。70 份一致中，
31 份仍有其他理由送審，含 9 份其他欄位錯誤（FP 3、FN 6），其餘 39 份
符合候選條件且全對。不可僅憑一致性跳過其他檢查。

對這 39 份各自逐欄翻轉原始預測，固定文字及部位，重跑 pipeline。
624 次人工注入中，No Abnormalities 的 39 次 FP 均攔截。其餘 585 次
僅攔截 Cardiomegaly 的 11 次 FN，漏掉 522 次 FP、52 次 FN。
這只衡量指定擾動下的規則覆蓋，無法估計實際錯誤率。維持人工覆核，
待另批盲測後評估是否調整。

### P1.24.38 15 項病徵證據與送審成本（離線）

執行 `.venv/bin/python cxr_evidence_review.py ROUTING IMPACT SEMANTIC ABLATION STRESS`，
前四個參數同 P1.24.37，最後指定 normal-stress-*。重播並比對 43 份送審基準及
逐欄注入結果，輸出 evidence-review-*/summary.json。只從 Report 取證，略過辨識到的
History、Indication、Comparison。沿用 cxr_trial 詞表和子句解析，與模型分開判定，
與原規則共用詞表。ABSENT 僅表示無詞表命中，UNCERTAIN 包含無法解析的語境。
MIXED 或明確正負與預測不符時送審。另測兩種更嚴格的陽性佐證要求。

| 策略 | 100 份送審 | 注入攔截 / 624 | 新增同欄攔截 | 僅靠其他欄新增送審 | 漏 FP / FN |
|---|---:|---:|---:|---:|---:|
| baseline | 43 | 50 | 0 | 0 | 522 / 52 |
| conflict | 43 | 61 | 11 | 0 | 514 / 49 |
| missing_term（加查陽性且 ABSENT） | 50 | 580 | 525 | 5 | 0 / 44 |
| require_support（加查陽性缺 POSITIVE） | 95 | 596 | 525 | 21 | 0 / 28 |

各策略未送審 FP/FN 均 0，額外送審皆全對。嚴格要求明確陽性比 missing_term 多送
45 份，新增攔截全由其他欄觸發。注入含 561 次 FP、63 次 FN，比例由原始標籤
分布決定。missing_term 仍漏 44 次 FN，不可用總攔截率估計真實效能。
Infiltration、Consolidation 各有 62、28 份語境未解析，後續優先檢查。
僅限開發集比較，維持正式流程及預測不變。

### P1.24.39 Infiltration、Consolidation 位置句型（離線）

執行 `.venv/bin/python cxr_location_review.py ROUTING IMPACT SEMANTIC ABLATION STRESS EVIDENCE`。
前五個目錄同 P1.24.38，最後指定 evidence-review-*，重算比對後輸出
location-review-*/summary.json。保留 missing_term 全部覆核理由，僅新增
Report 完整子句的位置證據衝突。支援明確 no、no evidence of、側別、複合肺區、
bil. 與 lung field(s)。略過已識別的 History、Comparison、Indication，
不拆解多病徵或帶推測尾句的描述。正負同時出現時維持送審。

100 份開發資料中，位置句型命中 Infiltration 45 份（原 UNCERTAIN 44、
ABSENT 1），Consolidation 18 份（原 UNCERTAIN 18）。均未新增實際衝突。
各策略送審 50 份，未審 FP/FN 均為 0。39 份單欄翻轉的 561 次 FP 皆送審，
63 次 FN 原漏 44 次，單加 Infiltration 漏 25 次，單加 Consolidation 漏 35 次，
合併漏 16 次。新增 28 次均由翻轉欄位觸發。剩餘 Nodule 6、Infiltration 5、
Atelectasis 3、Consolidation 1、Mass 1。句型來自同批資料，人工注入僅衡量
指定擾動下的覆核行為，無法估計實際漏判率。正式 worker 未變。

### P1.24.40 Nodule、Mass、Atelectasis 覆核候選（離線）

執行 `.venv/bin/python cxr_focal_review.py ROUTING IMPACT SEMANTIC ABLATION STRESS EVIDENCE LOCATION`。
前六個目錄同 P1.24.39，最後指定 location-review-*。重播核對前次摘要後輸出
focal-review-*/summary.json。僅新增送審理由，保留既有預測。direct 比對完整位置
子句與模型陰性，含大小、明確並列及局部 Atelectasis。density 另將 Nodular density
視為 Nodule 覆核線索。combined 將特定 Consolidation and/or Mass with Atelectasis
位置句型整份送審，不推定任一欄為陽性。大小及獨立 Mass 句型僅有合成測試支持。

| 累加策略 | 送審 / 100 | 注入 FN 漏判 / 63 |
|---|---:|---:|
| P1.24.39 | 50 | 16 |
| direct | 50 | 13 |
| density | 50 | 8 |
| combined | 51 | 4 |

原始未送審 FP/FN 各 0，注入 FP 561 次全攔截。新增同欄攔截 Nodule 6、
Atelectasis 2。combined 多送審一份原本全對的案例，連帶攔截該份的 Mass、
Atelectasis、Consolidation、Infiltration 各一次翻轉。剩餘 4 次皆 Infiltration。
句型與評估來自同批開發資料，624 次翻轉僅來自 39 份，不能推估獨立效能。

### P1.24.41 Infiltration 複數與拼字變體（離線）

執行 `.venv/bin/python cxr_infiltration_review.py ROUTING IMPACT SEMANTIC ABLATION STRESS EVIDENCE LOCATION FOCAL`。
前七個目錄同 P1.24.40，最後指定 focal-review-*。重算比對後輸出
infiltration-review-*/summary.json。plural 僅正規化 Infiltration、lung、field
後的 (s) 與空白，spelling 另測完整詞 bialteral。限位置子句完整匹配、
明確肯定且模型 Infiltration 為 0 時追加覆核，保留原文及預測。

原始 100 份各策略均送審 51 份，未審 FP/FN 各 0。39 份逐欄翻轉中，561 次 FP
均送審，63 次 FN 從漏 4 次降至 1 次，再降至 0 次。新增攔截均為同欄。
開發集 314,387 列扣除 693 列醫師同文後，plural 命中 78 列（77 種正規化全文），
spelling 再命中 10 列（10 種）。按報告以 plural 優先歸組。這是句型頻次，
缺少全量預測與獨立答案，無法估計新增送審量或正確率。拼字變體維持探索性。
規則依同批漏判調整，624 次全送審包含其他欄位及整份送審效果，不能推論泛化能力。

### P1.24.42 開發集送審成本抽樣（推論待執行）

執行 `.venv/bin/python cxr_review_sample.py work/切分目錄`。限定 development，
排除醫師及已知抽查表正規化同文，按全文摘要固定排序，每種全文只取一列。
同文若曾進 development-review.xlsx 則優先歸入 prior_review。fresh 只表示
未出現在上述清單，過去的全開發集統計仍包含該組。計畫記錄來源、程式雜湊、
來源列與摘要，限院內。原醫師 100 份重播送審 51 份。新樣本無醫師答案。

review-sample-28ml98di 的 fresh 池 243,550 種抽 400，模型無關條件已送審
148（37%，3 份理由重疊）。prior_review 池 23,010 種抽 100，部位已全部送審。
不可直接合併兩組估算全體。minimum.json 僅為下限，無法據以比較完整策略。
Docker 權限不足，未推論。授權本機原容器停止後執行
`bash run_cxr_backtest.sh work/cxr-real-gmsmrqbv/review-sample-28ml98di`。
維持隔離容器設定，先保存 binary-*/predictions.json，再產生 summary.json。
無參數仍執行舊醫師回測。未動正式 worker 或 holdout。

### P1.24.43 開發集全量最低送審成本

執行 `.venv/bin/python review_floor.py work/cxr-real-gmsmrqbv/review-sample-28ml98di`。
沿用凍結策略，逐列計算模型無關的必要送審條件。核對計畫、程式、切分雜湊與
兩組抽樣下限。review-floor-0wjglhjc/summary.json 僅含彙總及來源雜湊。
開發集含重複文本，每列計一次。314,387 列至少送審 130,446（41.49%），
其中 21,034 列命中多項細分條件。其餘 183,941 列須待模型判斷。

| 理由 | 命中 | 僅此條件 |
|---|---:|---:|
| uncertain | 79,986 | 61,062 |
| scope | 37,233 | 25,240 |
| candidate:angle-v1 | 16,864 | 11,061 |
| history | 15,338 | 10,702 |
| semantic | 2,722 | 1,347 |
| candidate:nipple-v1 | 193 | 0 |

fresh 重現 148/400，prior_review 重現 100/100。拆分 language_or_candidate 後，
fresh 多條件重疊從 3 增至 22，總送審不變。僅此條件指模型無關的理由，
無法直接推算移除後的實際節省量。隔離推論仍需 Docker 權限與原容器停止。

### P1.24.44 Uncertain 觸發詞及語境盤點

執行 `.venv/bin/python uncertain_audit.py work/cxr-real-gmsmrqbv/{review-sample-28ml98di,review-floor-0wjglhjc}`。
核對凍結策略、切分、前次腳本和全部理由組合，輸出 uncertain-audit-bapn5c8v/summary.json。
按開發列計數，保留重複文本。occurrences 計出現次數，triggers 每詞每列最多一次，
sole_trigger 只計單一詞種。exclusive 僅排除其他模型無關條件。

314,387 列有 79,986 列命中 uncertain，其中 61,062 列僅此條件。後者有 3,880 列
含多詞種。僅 borderline 41,109 列，僅 may 6,159 列，僅 r/o 5,411 列。
僅 borderline 中同句見 Cardiomegaly 33,450 列、Heart size 5,572 列、其他 2,087 列。
優先抽查前兩組的判讀界線，保留覆核。

exclusive 中 61,061 列無法由標題識別觸發詞段落，不能歸為當次或 History。
同句觸發詞前有否定線索 28 列、後有 227 列（可重疊）。15,826 列的觸發句均未見
既有直接病徵詞。句界按標點、換行與辨識到的標題切分。詞彙共現無法確認否定範圍、
疾病狀態或免審安全性，尚未計入模型衝突。無模型推論或正式規則變更。

### P1.24.45 Borderline Cardiomegaly 句型與送審反例

執行 `.venv/bin/python borderline_audit.py work/cxr-real-gmsmrqbv/{review-sample-28ml98di,review-floor-0wjglhjc,uncertain-audit-bapn5c8v,scope-routing-iftj0w6i}`。
本機輸出 borderline-audit-tzcywg6b/summary.json。重現 57,684 列含 borderline，
其中 41,109 列僅此詞種且沒有其他模型無關理由。後者完整句型
Borderline Cardiomegaly 31,927 列（正規化全文 28,369 種），Borderline heart size
5,083 列。句型按標點與換行切分、合併空白、忽略大小寫，其他描述另計。

僅模擬單次 Borderline Cardiomegaly 完整句，限定 unknown、Findings 或 Impression，
保留其他不確定詞、模型衝突及所有其他條件。開發集最低送審量從 130,446 降至
98,519（31.34%），未計模型額外攔截。31,927 為可減量上限。

醫師 100 份中有 17 份符合完整句型（16 種全文），模型全陽性，醫師陽性 16、
陰性 1。模擬送審 51→39，新增免審 12 份中 11 份全對、1 份 Cardiomegaly FP。
保留覆核，請醫師釐清判讀例外。該批無 Borderline heart size 對照，不能套用結論。

### P1.24.46 Borderline Cardiomegaly 反例對照

執行 `.venv/bin/python borderline_contrast.py work/cxr-real-gmsmrqbv/{scope-routing-iftj0w6i,borderline-audit-tzcywg6b}`。
輸出 borderline-contrast-8r48ofdv/summary.json。重播前次配對、核對來源。
View 僅供分組，醫師其他 15 欄（含 No Abnormalities）只作配對描述。

唯一陰性為 A-P，16 份陽性中 9 份 A-P、7 份 P-A。兩份陽性與陰性同為
A-P 且其他 15 欄標註完全相同，皆有 Consolidation、Pleural Effusion。
其中一份與陰性案例的模型 16 欄完全相同，皆有帶位置的 Consolidation 及
Pleural Effusion 明詞。取消該句覆核會同時放行這兩份。另一份模型僅
Effusion 預測不同，仍會送審。陰性案例有 degenerative 和 tortuosity，
陽性也分別有 5 和 10 份出現，尚無依據將這些詞作為判定例外。

重現 45,530 列完整句型和 31,927 列單一候選。後者排除醫師同文後 31,850 列，
其中 A-P、帶位置 Consolidation 與明確 Pleural Effusion 共現 1,821 列
（1,693 種正規化全文）。這是文字線索頻次，無獨立答案。維持人工覆核。

醫師討論題：同為 Borderline Cardiomegaly，若報告未另述心臟大小，
Cardiomegaly 應標 1、0 或保留覆核？請先盲判配對案例，再確認陰性是否為
有意保留的例外、需要影像或其他資訊，或需另存修訂。原標註與預測保留。

### P1.24.47 Cardiomegaly 醫師盲判

院內執行 `.venv/bin/python borderline_blind.py work/cxr-real-gmsmrqbv/{scope-routing-iftj0w6i,borderline-audit-tzcywg6b,borderline-contrast-8r48ofdv}`。
本批 borderline-blind-i7v74ns5/physician/Cardiomegaly-Blind-Review.xlsx 為唯一
醫師用檔。internal/key.json 及 manifest.json 留在院內分析端，勿隨表提供。
每次重跑會重新抽樣並亂序，回收時務必沿用同批 Case 對照。

3 份配對案例，加上排除醫師同文的 9 份相似 A-P、其他 A-P 與 P-A 各 6 份。
按正規化全文去重，共 24 份。保留 View、Report，先填 Blind Review 的
Cardiomegaly（1、0、Needs Review）及依據，再填 Instructions 通則與例外。
原始標註與預測未變。目的為釐清判讀界線，無法估計整體效能。

### P1.24.48 Cardiomegaly 回填匯入與一致性分析

醫師另存回填副本後，在院內本機執行
`.venv/bin/python borderline_import.py work/cxr-real-gmsmrqbv/borderline-blind-i7v74ns5 回填副本.xlsx`。
保留原始空白表、內部 key 和 manifest。核對同批雜湊、Case 順序、View、Report、
固定說明及欄位。公式、錯誤值、額外資料或無效選項會拒絕匯入。24 份答案與
Instructions!B6 均需填寫，說明欄選填。缺答回傳 INCOMPLETE 與位置（退出碼 2），
不產生比對檔。Needs Review 為有效選項。

完整回填每次另建 internal/response-*，保留原回填 response.xlsx、analysis.json、
comparison.xlsx、manifest.json。僅供院內分析，不能將解盲結果作為新一輪盲判表。
Distribution 依抽樣組列出答案，Agreement 對照 Original、Prediction 及 General，
Case Comparison 保留逐例差異與說明，Interpretation 保留通則與例外。
Original 和 Prediction 僅 paired 3 份有對照，其他 21 份標為 N/A。
一致率僅以雙方皆為 0 或 1 的案例計算，無可比案例則為 N/A。
與通則不同可能是例外，不能推定為錯誤。未寫回任何原標註或正式規則。
本次只完成空白檢查與暫存合成回填測試，未取得實際醫師回填。

### P1.24.49 單一醫師填寫檔

院內執行 `.venv/bin/python physician_packet.py`，本批僅交付
`work/cxr-real-gmsmrqbv/physician-packet-zyp9m1t1/physician/CXR-Physician-Review.xlsx`。
請保留原始空白表及 internal/manifest.json。導覽可跳至各工作表，黃色必填，
淺綠色選填。共 16 張，先填 24 份 Cardiomegaly 盲判，再填 100 份 Exam Scope、
51 份語意抽查及 10 項判讀界線。抽查依 Atelectasis、Pleural Thickening、
Combined 分成 24、23、4 份，每份三欄。Cardiomegaly 通則另填一格，共 388 格。
原始醫師回覆保留。原問題已重新編寫，移除舊標註分布、模型結果與提示答案。
未納入內部回測佇列、候選對照及開發集大量抽查表。保留原個別來源，不需分送。

回收後用 `.venv/bin/python physician_packet_import.py work/cxr-real-gmsmrqbv/physician-packet-zyp9m1t1 回填副本.xlsx`。
核對工作表、原文、Case、固定內容、選項及必填格。缺答回傳 INCOMPLETE，
不解盲。完整副本另存 internal/response-*，analysis.json 保存所有回覆及來源列，
Cardiomegaly-Comparison.xlsx 供內部對照。保留原 blind 批次作為解盲來源。
本次僅用暫存副本模擬回填，未代填正式表或傳送外部。
