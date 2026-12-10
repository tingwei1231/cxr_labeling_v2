# 舊版基準與遷移對照

舊 repo commit 5530251174ad05a90aec22e761a515fb590966fb。規則、提示詞與基準資料的查核起點為該 commit。院內結果與權重保留於原環境。

| 核對項目 | 舊版參照 | V2 對照 |
| --- | --- | --- |
| 歷史吞吐量 | 39 萬筆／468 小時，約 0.2315 報告／秒 | A4 待用相同輸入及最終輸出條件重測 |
| 模型及設定 | Gemma 4 31B IT，HF，v4n 0-shot，基準操作指令指定 Batch 2 | 權重、tokenizer revision、量化及實際歷史批次待院內校對 |
| 提示詞 | prompts/v4n/system_prompt.txt | inference.py 的提示詞雜湊、結構化逐病徵回覆與原文索引 |
| 規則 | rule/cxr_rules.py 的 label_report、audit_report | 缺少命中保留未決。臨床規則逐條簽核後移植 |
| 標籤 | cxr/label_contract.json 的 15 病徵、Other、No abnormalities | configs/cxr-draft.json 列出待核准 ID |
| 匯入 | cxr/preprocess.py 及院內 XLSX | 明確指定穩定來源列鍵和報告欄。Excel 識別欄須儲存為文字 |
| 結果 | cxr/stage1.py、cxr/export_stage1.py 的 JSONL 與寬表 | 工作快照長表，未定案 label 留空 |
| 評估 | cxr/evaluate.py、cxr/bench.py | 獨立標準答案長表，逐病徵分母及缺列獨立統計 |

首批語義差異案例包括 possible 病徵、No significant change、未提及、單純病史、矛盾、正常與 Other 的上游未決。臨床結果預期值依醫師核准的 Schema。
