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

目前以本節為準。15 個病徵各自累積原文證據。單一病徵發生不同判定或同時出現未解析的相關片段，只有該項轉待審。無完整命中時保留未決。含病史、否定、跨子句或錯字的局部命中不能自動確認陽性。整句需符合試驗語法才可定案，部分無標題的混合句仍可能漏判。

唯一的跨病徵判斷是 no_abnormalities，模型不直接填寫此欄。暫定有明確陽性則整體正常為陰性。明確正常敘述若伴隨陽性、不確定、待審或未解析描述，正常項轉待審。沒有整體正常敘述時，單靠 15 項缺少陽性不能推算正常。僅有正常敘述且其餘未提及時暫允許正常。上述判定仍供審核。

### 詞彙覆核

[候選詞表](../../configs/cxr-trial-terms.json) 包含 84 筆病徵與詞彙配對，其中 65 筆出現在本批。詞表由合成報告與補充候選組成，未經醫師確認。用詞與直接縮寫供受限句型比對。間接描述、縮寫線索、疑似錯字供定位及待審。部分固定整句另列於 cxr_trial.py 的 INDEX。無需上傳醫療資料。

執行下列指令另存新版，已有檔案不覆寫。先檢閱詞彙審核，再按詞號至原文索引核對否定、病史與語境。漏詞檢查列出 364 個未完整匹配的不同片段，其中 76 個無詞彙命中且不在裝置白名單。請在黃色欄建議新增、改歸類、適用限制或排除。回收後逐項審查，更新詞表和回歸案例，保留舊版本。請勿直接將原始詞表當作核准同義詞。

```bash
.venv/bin/python cxr_review.py --output work/cxr-review/CXR-v3-new.xlsx
.venv/bin/python cxr_trial.py --coverage
.venv/bin/python cxr_benchmark.py
.venv/bin/python cxr_benchmark.py --gemma-sample 24
```

### 本機計時

- 按來源列計 512 份。純規則含讀取及 JSONL 輸出共 0.0565 秒，每份 0.110 毫秒。直接 392 項、衍生 147 項、待審 34 項、未決 7,619 項。294 份至少定案一項，全部 16 項定案為零份。
- 使用固定亂數種子 42 不重複抽 24 份，單工呼叫已啟動的本機 vLLM Gemma 4 26B A4B。總計 88.51 秒，每份 3.69 秒。25 次請求含一次局部重試。每份僅送入 15 個病徵中的未決目標，模型產出 23 筆有唯一原文位置的候選，324 項空回覆留在未決。候選不自動定案。
- 計時從讀取合成 Excel 至關閉 JSONL 檔案，涵蓋規則、選用的本機請求、格式與引文檢查及重試。未納入載入模型、正式 worker 排隊、資料庫與人工複核。輸出在 work/cxr-benchmark。抽樣耗時不能代表全部 512 份實測；覆蓋率也不等於準確率。
