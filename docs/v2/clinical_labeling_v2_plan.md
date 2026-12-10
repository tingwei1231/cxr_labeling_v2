# 長庚醫療報告智慧分類系統 V2.0 開發企劃書

> Offline Rule-driven Clinical Report Labeling System  
> 整理日期：2026-12-08｜狀態：規劃草案，待院內驗證與核准

## 1. 專案背景與目標

短期陽性病徵蒐集已大致完成，下一階段以提高平均病例處理速度、降低技術債、建立可維護且跨科別重用的離線系統為主。第一階段以胸腔外科 CXR 英文報告為準，未來其他科別由醫師依統一格式提供規則與標籤定義。

- 處理規模由 39 萬筆提升至 500 萬筆。
- 保留醫師正式分類邏輯，降低逐筆人工標註及 LLM 推論需求。
- 規則、模型、資料處理與 UI 解耦；可替換模型及科別規則。
- 支援即時進度、部分結果、斷點續跑、錯誤追蹤及結果匯出。
- 非資訊人員可使用本機 Web UI，不必操作命令列。
- 所有正式功能在無 Internet 環境下運作。

## 2. 現有資源與限制

| 資源 | 現況 | 用途 |
|---|---|---|
| RTX 4090 24GB | 封閉離線 | 既有 31B 基準、真實資料運算、第二節點 |
| MSI EdgeXpert 128GB | GB10、ARM64 Linux；開發期可連網，正式部署斷網 | 主要研發及模型比較平台 |
| 390,000 筆報告 | 未標註 | 院內規則探勘、吞吐量及穩定性測試 |
| 100 筆醫師標註報告 | 真實標準答案 | 分類品質初步驗證；若已調參則屬開發集 |
| 500 筆附答案合成報告 | 測試資料 | 單元、整合、回歸測試；不能替代真實驗證 |
| Gemma 4 31B | 既有模型 | Baseline、選用複核 |
| Rule-based | 已有初步實作 | 審查並移植已驗證規則 |
| Classification Head | 尚未完成 | 暫時封存，保留擴充介面 |

既有分類頭曾規劃 `[B,15,3]` 與 `[B,3]`，但尚未完成且未證實有效，不列為 V2 必要元件。依醫師討論結果，暫不進行小模型 Fine-tuning；不能將未訓練的分類頭當作可靠分類器。

## 3. 基準效能與目標

39 萬筆純 31B 推論實測 468 小時（19.5 天），平均 4.32 秒/筆、833.33 筆/小時、0.23148 筆/秒。若吞吐量不變，500 萬筆需要 6,000 小時（250 天）。

| 整體加速倍數 | 等效秒/筆 | 39 萬筆 | 500 萬筆 |
|---:|---:|---:|---:|
| 1 | 4.32 | 19.5 天 | 250 天 |
| 5 | 0.864 | 3.9 天 | 50 天 |
| 10 | 0.432 | 1.95 天 | 25 天 |
| 20 | 0.216 | 23.4 小時 | 12.5 天 |
| 30 | 0.144 | 15.6 小時 | 8.33 天 |
| 50 | 0.0864 | 9.36 小時 | 5 天 |
| 100 | 0.0432 | 4.68 小時 | 2.5 天 |

20 倍為初期挑戰目標，50 倍為長期研究目標，非實測承諾。等效秒/筆為總時間除以完成數，不等於單筆請求延遲。應以端到端吞吐量及醫師認可的分類品質共同驗收；不能為速度犧牲重要病徵召回率。舊基準為純推論，正式比較另須重測相同資料、輸出及端到端條件。

## 4. 資安與離線部署原則

- 開發期 EdgeXpert 僅使用合成、公開授權或院內核准去識別化資料。原始 39 萬筆與 100 筆真實標註資料留在核准環境。
- 拆句不等於去識別化；原始句子仍可能含姓名、日期、罕見病史及可重新辨識資訊。禁止將拆句視為可自行攜出或上傳雲端的依據。
- 院內先執行章節解析、去識別化、實體替換與句型抽象化，例如 `Mild [FINDING] is noted over [LOCATION]`；對外交換仍須經院內資料與資安核准。雲端模型僅為選用開發輔助，非正式依賴。
- 本地 31B 或其他本地模型可在核准的離線環境分析真實語料；保留完整上下文供最終判斷，不以零散句子直接取代原報告。
- 正式環境預設無外網；內部 LAN 是否允許另行確認。模型、套件、字型、前端資源、向量索引與服務皆本地化。
- 權限控管、最小必要存取、核准媒介交換、雜湊校驗、日誌去敏、加密及保留期限依院內規範。禁止未核准遙測、外部 API 與自動下載。

## 5. V2 系統架構

採乾淨的新 repository，封存舊版並保留模型設定、結果與醫師規則作為基準。不直接覆寫原專案。

```mermaid
flowchart TD
    UI[本機 Web UI] --> J[Job Manager / Data Loader]
    J --> P[正式推論 Pipeline]
    J --> D[規則探勘 Pipeline]
    D --> M[句型統計 / 去重 / 分群 / LLM 歸納]
    M --> A[回測與醫師審核]
    A --> K[版本化 Rule Knowledge Base]
    P --> R[前處理 / Rule Engine / Cache]
    K --> R
    R --> Q{所有目標病徵均可靠完成?}
    Q -->|是| V[結果與 Evidence 驗證]
    Q -->|否| L[Local LLM 批次推論]
    K --> L
    L --> C[選用複核 / 無法判斷則保留待審]
    C --> V
    V --> S[結果庫 / Parquet / CSV]
    S --> E[評估與即時監控]
    E --> UI
    E --> D
```

三條獨立流程：正式推論、規則探勘、評估管理。規則候選不得由模型自動發布，須回測、審核與版本化後生效。任務啟動時固定規則及模型版本，避免途中混用。

## 6. 規則探勘與知識庫

1. 在封閉環境解析 39 萬筆報告的 Findings、Impression、History 等章節，切句並保留 Report ID、原文位置、上下文映射。
2. 擷取疾病實體、縮寫、同義詞、否定、不確定性、時間、解剖位置及例外句型。
3. 使用 N-gram、頻率統計、實體占位符與精確去重建立候選句型；保留出現次數，不刪除關鍵否定及時間語意。
4. 視需要使用本地 Embedding 與分群，優先挑選高頻未覆蓋句型、規則衝突、模型錯誤與罕見高風險案例。
5. 由本地 LLM 分析代表句型並產生候選規則、適用條件、反例及例外。分群相似不代表標籤相同。
6. 500 筆合成案例進行回歸測試；未標註語料回測命中數與衝突；由醫師抽樣確認真實 Precision，通過後發布。
7. 正式推論持續收集低信心及隨機高信心樣本，作為後續規則改善來源。

每條規則記錄 Rule ID、版本、病徵、作用範圍、優先序、支持度、覆蓋率、衝突率、LLM 一致率、醫師驗證結果、例外及審核狀態。LLM 一致率不是真實 Precision。

## 7. 科別 Rule Package

共用層負責否定、時間、病史、不確定性及作用範圍；科別層負責報告格式、病徵及標籤定義；專案層負責特殊標準與例外。

醫師可透過 Excel 或表單提供：病徵 ID、中英文名稱、縮寫、同義詞、各標籤定義、未提及處理方式、正反例、例外、適用章節及衝突優先序。系統轉成受驗證的 YAML/JSON，不需醫師寫程式。

```yaml
department: thoracic_surgery
report_type: CXR
version: '1.0.0'
findings:
  - id: pleural_effusion
    synonyms: [pleural effusion, pleural fluid]
    labels: [positive, negative, uncertain]
    rules:
      - id: CXR_PE_001
        pattern: is noted
        assertion: positive
        scope: target_entity
        status: candidate
    exceptions:
      - pattern: no significant change in
        action: evaluate_temporality
    not_mentioned_policy: doctor_defined
```

此為資料結構示意，不是已核准規則。詞組需綁定病徵及語意範圍。`No significant change in pleural effusion` 不可因 `no` 就判陰性。

內部區分 POSITIVE、NEGATIVE、UNCERTAIN、NOT_MENTIONED；另設決策狀態 UNRESOLVED、NEEDS_REVIEW，不將系統無法判斷誤當醫療不確定性。最終輸出依醫師 Schema 映射。規則缺少命中不等於陰性。

## 8. 離線 RAG

RAG 不需要 Internet，只需本地知識、檢索及推論模型。V2.0 優先使用 SQLite、病徵 ID、規則類型及全文檢索；V2.1 視規則量增加本地 Embedding + FAISS。

檢索內容為核准規則、同義詞、例外及代表案例，而非預設向量化全部 39 萬或 500 萬份病例。強制規則及例外必須透過確定性查詢完整加入，不得因 Top-k 相似度低而漏掉。RAG 效益須與無 RAG 基準比較，含準確率、檢索命中與額外延遲。

## 9. 模型與硬體策略

MoE 是架構，GPT 是模型家族，並非互斥；gpt-oss 亦為 MoE。EdgeXpert 128GB 統一記憶體適合較大模型及批次空間，但不保證比 4090 更快。

| 候選 | 角色 | 初期設定 |
|---|---|---|
| Gemma 4 31B | 既有 Dense 基準、選用複核 | 原配置；EdgeXpert 同配置比較 |
| Gemma 4 26B A4B | 首選 MoE 候選 | NVFP4、BF16（相容時） |
| gpt-oss-20b | 第二優先 MoE 候選 | 原生量化配置、低 reasoning effort |
| Qwen3.5 35B A3B | 跨家族備選 | 相容量化格式 |
| gpt-oss-120b | 選用規則歸納、困難案例 | 量化版，檢查可用記憶體 |

優先 vLLM continuous batching；llama.cpp 為備援及量化比較，Ollama 用於快速測試，TensorRT-LLM 作後續最佳化。所有模型及 kernel 支援情況以實機驗證為準，不依參數大小決定品質。計入輸入、輸出與 reasoning tokens。

設備分工：開發期 EdgeXpert 單機建立 V2，4090 保留舊環境；兩台斷網後以真實資料進行公平 Benchmark；正式部署先單機穩定，再考慮雙機獨立資料分片。若允許封閉 LAN，可集中排程；否則依核准方式交換分片與結果。無須跨異質 GPU 做 tensor parallel。不同節點使用不同模型前必須驗證一致性與品質。

## 10. 正式推論與效能最佳化

- Stage A：CPU 前處理、精確快取、病徵擷取、核准規則、衝突及例外檢查；立即保存中間結果。
- Stage B：僅將尚未可靠完成的病徵交給本地 LLM；同一病例的待判斷病徵合併成一個請求，提供必要完整上下文與規則。
- Stage C：Evidence 驗證、規則衝突、格式錯誤及高風險案例複核；只有證明互補價值才增加第二模型；仍無法判斷則保留待審。

最佳化依序測試：精確結果快取、核准句型重用、病徵分流、精簡輸出、structured output、prefix caching、continuous batching、長度分桶、量化、CPU/GPU 串流。每次只調整可識別變因並記錄效益。

精確快取鍵包含報告內容雜湊、科別、規則及 Schema 版本、模型 revision、Prompt 版本、量化及生成設定、前處理版本。禁止僅依向量相似度直接複製標籤。Evidence 必須能對應原文位置，且語意支持標籤；字串存在不代表證據正確。

## 11. 資料分片、即時進度與續跑

| 層級 | 建議起始設定 | 用途 |
|---|---:|---|
| Shard | 10,000 筆 | 磁碟分片、分派、續跑；39 萬為 39 組，500 萬為 500 組 |
| Rule Chunk | 1,000 筆 | CPU 批次處理與即時提交 |
| LLM concurrency | 4、8、16、32、64 | 實測最適吞吐量及記憶體 |

提供 Rule-only、完整分類、規則探勘、效能驗證模式。Rule-only 可先快速取得完整篩選統計；完整分類則 CPU 完成一個 chunk 即入 GPU queue，不等待全量篩選。設有限佇列及 backpressure，避免堆積。

任務狀態：PENDING → RULE_PROCESSING → RULE_COMPLETED → COMPLETED 或 LLM_PENDING → LLM_PROCESSING → VALIDATING → COMPLETED。額外狀態 RETRY_PENDING、FAILED、NEEDS_REVIEW、CANCELLED。每個報告及病徵均具穩定 ID；使用原子提交、冪等寫入、重試上限、完成清單與缺漏檢查，防止斷電造成重複或遺失。

Dashboard 顯示總數、已篩選、規則直接完成、等待 LLM、LLM 進行中、完成、失敗、待審、各病徵標籤分布、規則命中率、GPU/記憶體、近期吞吐量與 ETA。部分結果可隨時查詢與匯出，明確標示未完成項目。停止與續跑不可依賴瀏覽器保持開啟。

## 12. 效能模擬

令 N 為病例總數、c 為所有病徵均由規則可靠完成的病例比例、r 為規則吞吐量、g 為 LLM 吞吐量、u 為有效運行率。

- CPU 天數 = N / (r × 86400 × u)
- LLM 天數 = N × (1-c) / (g × 86400 × u)
- 理想平行流水線下限約為兩者最大值；另加啟停、複核、重試、I/O 與排程成本。

假設 N=5,000,000、r=200、g=2、u=90%：

| 病例直接完成率 | LLM 病例數 | LLM 階段天數 |
|---:|---:|---:|
| 0% | 5,000,000 | 32.15 |
| 50% | 2,500,000 | 16.08 |
| 70% | 1,500,000 | 9.65 |
| 80% | 1,000,000 | 6.43 |
| 90% | 500,000 | 3.22 |
| 95% | 250,000 | 1.61 |

上述全為假設，不是 EdgeXpert 實測結果。病徵級覆蓋率與病例級直接完成率應分別統計。雙機吞吐量僅在獨立分片且品質相當時可近似相加。

## 13. 資料庫、輸出與 UI

| 元件 | 初期選型 |
|---|---|
| 任務與規則管理 | SQLite + YAML，單機受控寫入 |
| 大量報告與結果 | Parquet / JSONL |
| 分析 | DuckDB / Polars |
| 語意索引 | FAISS（選用） |
| 匯出 | CSV、篩選後 Excel、Parquet |
| UI | Streamlit MVP；成熟後 FastAPI + React/Vue（按需求） |
| 任務執行 | 獨立 Background Worker，UI 輪詢或 SSE |

結果至少包含 report_id、finding_id、label、decision_status、source、rule_id、evidence 原文位置、model_revision、rule_version、prompt_version、processing_time、review_status。以長表保存，必要時轉成每病例一列的寬表。500 萬列不適合單一 Excel 工作表。

UI 頁面：總覽 Dashboard、建立任務、規則管理、規則探勘、推論佇列、結果查詢、評估、模型管理、匯出。操作流程：匯入資料 → 選科別與核准規則 → 選模型及模式 → 執行 → 暫停/續跑 → 查詢 → 匯出。提供中文介面、錯誤訊息與操作說明，預設本機位址 `127.0.0.1`，不對外暴露服務。

## 14. 測試、Benchmark 與品質驗證

| 資料量 | 用途 |
|---|---|
| 500 合成 | 單元、整合、回歸、格式與邊界條件 |
| 100 醫師標註 | 初步真實品質比較；若已調參則不得當獨立測試 |
| 1,000–10,000 核准報告 | 模型、batch、快取、分流及吞吐量 |
| 50,000 | 長時間穩定、斷電恢復、資料完整性 |
| 390,000 | 正式驗證與規則探勘 |
| 5,000,000 | 規模化部署與漂移監控 |

Benchmark：4090 原 31B、EdgeXpert 相同 31B、26B A4B NVFP4/BF16、gpt-oss-20b（兩台）、Qwen MoE；120b 選用。固定測試資料、任務定義與輸出，記錄模型版本、引擎、量化、Prompt、concurrency、輸入輸出 Token、總耗時、P95 延遲、記憶體、錯誤及重試率。分離冷啟動與穩態，記錄快取命中。

品質指標：每病徵混淆矩陣、Precision、Recall、Specificity、F1、Macro F1、不確定性召回率、Evidence 正確率；系統指標：病例/病徵覆蓋率、LLM 呼叫率、abstention、衝突率、reports/sec、缺漏及重複。醫師成本指標：審核時間、每小時確認量。未標註資料不能直接計算 Accuracy，合成資料不能代表臨床品質。新增獨立醫師測試集，按病人及時間隔離，罕見類別補足樣本，門檻由醫師共同制定。

## 15. 建議專案目錄

```text
clinical-labeling-v2/
├── app/                 # UI、任務與結果頁面
├── core/                # schemas, preprocessing, rule_engine, router, validator
├── inference/           # model adapter, vLLM, llama.cpp, batch scheduler
├── knowledge/           # universal/, thoracic_surgery/, retriever, vector index
├── rule_mining/         # sentence extractor, pattern miner, clustering, evaluator
├── pipeline/            # production, discovery, evaluation, job manager, checkpoint
├── storage/             # SQLite, Parquet, cache, exporter
├── tests/               # unit, integration, regression, benchmark, synthetic fixtures
├── deployment/          # offline install, model manifest, startup scripts
├── configs/
├── docs/
├── requirements.lock
├── README.md
└── main.py
```

保留舊醫師規則、標籤映射、基準輸出、測試資料及已驗證評估程式；重新審查 Prompt 與資料流程，避免直接移植高度耦合程式。真實資料及敏感日誌不得進 Git。

## 16. 斷網前準備清單

- [ ] 下載並驗證主要模型、量化權重、tokenizer、config、chat template、選用 Embedding 模型。
- [ ] 確認 GB10/ARM64 與 RTX 4090/x86（實機確認）各自適用的 CUDA、PyTorch、推論引擎及容器。
- [ ] 保存 Docker images、Python wheels、系統套件、前端資源、授權文件與安裝指南；鎖定版本及 SHA256。
- [ ] 使用合成資料完成離線安裝、啟動、推論、RAG、UI、匯出與中斷續跑測試。
- [ ] 確認 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1` 等離線設定與 local files 載入；以網路隔離實測，而非只靠環境變數。
- [ ] 完成院內資安、資料使用及模型授權核准；確認儲存容量、備份、還原及操作權限。

## 17. 開發 Roadmap（建議 12 週）

| 時程 | 工作 | 交付物 |
|---|---|---|
| 第 1 週 | 封存舊版、盤點規則、建立 V2 與測試 | Baseline、需求及測試框架 |
| 第 2 週 | EdgeXpert 模型環境與 Benchmark；斷網包優先 | 可重現模型比較、離線安裝包 |
| 第 3–4 週 | Rule Engine、Schema、Rule-only | 可獨立運行的規則引擎 |
| 第 5–6 週 | 院內語料探勘、候選規則回測 | 規則探勘報告與候選清單 |
| 第 7 週 | 知識庫、確定性檢索、選用 RAG | 版本化本地知識庫 |
| 第 8–9 週 | 批次推論、分片、Cache、Checkpoint | 可續跑的正式 Pipeline |
| 第 10–11 週 | UI、即時進度、匯出、評估 | 可操作 MVP |
| 第 12 週起 | 離線全量驗證、雙機比較及跨科別示範 | 部署方案、驗收報告、操作手冊 |

若斷網日期提前，模型、套件及離線復原測試優先於其他工作。時程受醫師與資安核准影響，非承諾工期。

## 18. 驗收標準與待決事項

- [ ] 完全斷網可安裝、啟動及執行所有核心功能。
- [ ] 醫師核准的每病徵品質門檻達標，關鍵漏判與待審結果可追蹤。
- [ ] 端到端吞吐量以 20 倍為挑戰目標，與舊基準公平比較。
- [ ] 強制終止後可恢復，輸出無缺漏及重複，版本可追溯。
- [ ] 可用第二份合成科別 Rule Package 驗證核心不需重寫；真實跨科別品質另行驗證。
- [ ] 非資訊人員不需 Terminal 即可啟動、操作、查看進度與匯出。

待決事項：原始碼與規則尚未檢查、目前規則覆蓋率未知、31B 量化與引擎配置待確認、EdgeXpert 實測未知、資料交換及 LAN 權限待核准、獨立醫師測試集與各病徵門檻待制定。Fine-tuning 僅在剩餘 LLM 成本過高且有足夠可靠標註時重新評估。

## 19. 參考資源（供後續核對）

- [NVIDIA DGX Spark vLLM](https://build.nvidia.com/spark/vllm/advanced)
- [vLLM 文件](https://docs.vllm.ai/)
- [Gemma 4 26B A4B](https://huggingface.co/google/gemma-4-26B-A4B-it)
- [gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b)
- [NegBio](https://github.com/ncbi-nlp/NegBio)
- [CheXpert Labeler](https://github.com/stanfordmlgroup/chexpert-labeler)
- [RadText](https://radtext.readthedocs.io/en/latest/)
- [Snorkel](https://snorkelproject.org/)

本文件為前述企劃的整理，未重新查證模型版本、外部連結或硬體相容性，亦未執行院內實驗。所有模型選型、分片大小及效能目標皆屬待驗證設計。
