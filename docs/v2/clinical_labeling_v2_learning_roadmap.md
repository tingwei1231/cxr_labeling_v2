# 長庚醫療報告智慧分類系統 V2.0 技術學習清單

> 整理日期：2026-12-08｜搭配 `clinical_labeling_v2_plan.md` 使用

## 1. 學習定位

適合具資工碩士、資料結構及程式開發背景，但尚未完整修習 AI/NLP 課程的開發者。以目前長庚專案的實作需求為主，從基礎原理逐步進入醫療 NLP、規則探勘、模型推論、資料工程與離線部署。採邊學邊實作，不必先學完所有理論才開始開發。

目前不以訓練小模型為必要目標；優先掌握推論、規則與系統整合。所有練習使用合成資料或院內核准資料，原始病例不得自行帶出。

## 2. 學習優先順序

| 順序 | 技術領域 | 優先度 | 專案對應產出 |
|---:|---|---|---|
| 0 | Linux、ARM64、CUDA、離線套件 | P0 | EdgeXpert 可重現環境 |
| 1 | LLM、Transformer、MoE、量化 | P0 | 能解釋模型與硬體選型 |
| 2 | 軟體重構、Git、pytest | P0 | V2 專案及回歸測試 |
| 3 | 醫療 NLP、Rule Engine | P0 | Rule-only 分類引擎 |
| 4 | AI 評估與醫師標註驗證 | P0 | 混淆矩陣及品質報告 |
| 5 | vLLM 與 Benchmark | P0 | 模型選型、吞吐量實測 |
| 6 | Rule Mining 與 Embedding | P1 | 39 萬筆規則候選庫 |
| 7 | 離線 RAG | P1 | 可版本化規則檢索 |
| 8 | 大量資料工程、Cache、Queue | P0 | 分片、續跑、即時進度 |
| 9 | Streamlit、背景任務與 UI | P1 | 非資訊人員操作 MVP |
| 10 | 雙機部署、資安與壓力測試 | P1 | 可離線部署及驗收 |
| 11 | Fine-tuning、分類頭與進階推論 | P2 | 未來瓶頸研究，非 V2 前置 |

P0：必須掌握；P1：依開發階段學習；P2：先理解概念，必要時再深入。因 EdgeXpert 未來斷網，環境與模型下載應立即平行進行，不必等其他課程完成。

## 3. Linux 與 AI 硬體環境（P0）

### 待學習
- [ ] Linux 檔案系統、權限、程序、環境變數、磁碟與記憶體監控。
- [ ] x86-64 與 ARM64 的套件、Docker image 及編譯差異。
- [ ] CUDA driver、CUDA Toolkit、PyTorch、GPU kernel 與 Compute Capability。
- [ ] 專用 VRAM 與統一記憶體、記憶體頻寬、GPU 利用率及溫度。
- [ ] Python venv、pip wheel、版本鎖定、Docker image save/load、SHA256。

### 實作練習

```bash
uname -m
cat /etc/os-release
lscpu
free -h
nvidia-smi
df -h
docker --version
```

整理兩台設備的環境差異；在 EdgeXpert 執行最小本地推論範例；保存完整模型及套件後，在斷網環境重新安裝及啟動。

**完成標準：** 能自行判斷套件不相容、記憶體不足與模型載入失敗原因；產出 `environment.md`、模型 manifest 及離線安裝清單。

資源：[NVIDIA DGX Spark](https://build.nvidia.com/spark)｜[Docker 文件](https://docs.docker.com/)｜[PyTorch 文件](https://pytorch.org/docs/stable/index.html)

## 4. LLM 與 Transformer 基礎（P0）

### 待學習
- [ ] Token、Tokenizer、Embedding、Attention、Transformer、Context Window。
- [ ] Decoder-only 模型、自回歸生成、Prefill 與 Decode。
- [ ] KV Cache、Prefix Caching、Batching、Prompt/Chat Template。
- [ ] Dense 與 MoE：Router、Experts、總參數與啟用參數；GPT 家族與 MoE 架構的差別。
- [ ] BF16、FP16、INT8、INT4、NVFP4、MXFP4、GGUF 等精度或儲存格式差別。
- [ ] Temperature、max tokens、reasoning effort、structured output。

### 實作練習

以同一份合成 CXR 報告比較短 Prompt 與長 Prompt、不同輸出長度及不同模型；紀錄 input/output/reasoning tokens 與耗時。比較 Gemma 31B、26B A4B、gpt-oss-20b（實際可用模型及版本先確認）。

**完成標準：** 能說明為何 128GB 不一定比 24GB 更快、MoE 不一定更準、量化可能影響品質，以及模型吞吐量與單筆延遲的差異。

資源：[Hugging Face LLM Course](https://huggingface.co/learn/llm-course/chapter1/1)｜[Transformers](https://huggingface.co/docs/transformers/index)

## 5. 軟體架構與測試（P0）

### 待學習
- [ ] Git branch、tag、diff、版本封存與依賴管理。
- [ ] 模組化、介面隔離、設定與程式分離、資料 schema。
- [ ] Python typing、dataclass、Pydantic、logging、exception handling。
- [ ] pytest、fixtures、parameterized tests、mock、unit/integration/regression tests。
- [ ] 可重現實驗：固定資料版本、模型 revision、Prompt、規則版本與設定。

### 實作練習

建立 `clinical-labeling-v2`，以合成資料建立讀取、分類、驗證、輸出四個可獨立測試的介面。將 500 筆附答案合成資料用於回歸測試；模型介面先使用 mock，不必等待 GPU。

**完成標準：** 任何單一模組修改都能獨立執行測試；舊版可回溯；敏感資料不進 Git；更換模型不需修改核心流程。

資源：[pytest](https://docs.pytest.org/)｜[Pydantic](https://docs.pydantic.dev/)｜[Pro Git](https://git-scm.com/book/en/v2)

## 6. 醫療 NLP 與 Rule Engine（P0）

### 待學習
- [ ] Regex、文字正規化、斷句、報告章節解析與醫療縮寫。
- [ ] Named Entity Recognition（NER）、同義詞與詞典匹配。
- [ ] Negation、Uncertainty、Temporality、Experiencer、語意作用範圍。
- [ ] Dependency Parsing、NegEx、ConText、NegBio、CheXpert Labeler、RadText 的設計思路。
- [ ] 規則優先序、例外、衝突處理、abstention 與 YAML/JSON Rule Package。
- [ ] Clinical Status 與 Decision Confidence 的區分；未提及不等於陰性。

### 實作練習

以合成例句建立單病徵分類器，再擴展為多病徵。至少涵蓋 `No pleural effusion`、`Possible pleural effusion`、`No significant change in pleural effusion`、歷史病史、檢查目的及跨句衝突。輸出病徵、標籤、證據位置、Rule ID 與待判斷原因。

**完成標準：** Rule-only 可執行；每條規則可測試且可追溯；不確定病例不強制分類；能以另一份合成科別規則驗證 schema 可替換。

資源：[NegBio](https://github.com/ncbi-nlp/NegBio)｜[CheXpert Labeler](https://github.com/stanfordmlgroup/chexpert-labeler)｜[RadText](https://radtext.readthedocs.io/en/latest/)｜[medspaCy](https://github.com/medspacy/medspacy)

## 7. 模型與規則評估（P0）

### 待學習
- [ ] Multi-label 與 multi-class 分類差異、混淆矩陣、TP/FP/TN/FN。
- [ ] Precision、Recall、Specificity、F1、Macro/Micro 平均。
- [ ] 類別不平衡、罕見疾病樣本不足、信賴區間、分層抽樣。
- [ ] 開發集、測試集、資料洩漏、按病人及時間隔離。
- [ ] Rule Coverage、LLM Invocation Rate、Conflict Rate、Abstention Rate。
- [ ] 真實醫師標註、合成資料、弱標註與 pseudo labels 的差異。

### 實作練習

使用 500 筆合成資料先完成評估程式，再在核准環境使用 100 筆醫師標註資料產出每病徵混淆矩陣。比較 Rule-only、純 LLM、Rule+LLM；列出錯誤類型及待審比例。不得把 39 萬筆無標註資料直接當真實 Accuracy，也不得把 LLM 一致率當醫師正確率。

**完成標準：** 能輸出可供醫師閱讀的評估表，辨識關鍵病徵漏判，與醫師共同制定驗收門檻；知道何時需要新增獨立測試資料。

資源：[scikit-learn Model Evaluation](https://scikit-learn.org/stable/modules/model_evaluation.html)

## 8. vLLM 與推論效能最佳化（P0）

### 待學習
- [ ] Offline inference、OpenAI-compatible local API、model adapter。
- [ ] Continuous batching、PagedAttention、prefix caching、KV cache 管理。
- [ ] Concurrency、max model length、max batched tokens、結構化輸出。
- [ ] 模型量化、GB10/ARM64 kernel 相容性、llama.cpp 備援。
- [ ] Reports/sec、tokens/sec、P50/P95 latency、冷啟動與穩態。

### 實作練習

固定 500 筆合成資料，測試不同模型與 concurrency（1、4、8、16、32、64，依記憶體調整）。再用核准資料進行 1,000–10,000 筆測試，比較逐筆與批次、快取開關、全病徵與待判斷病徵輸出。以 0.23148 筆/秒的歷史純推論基準為參考，另建立公平端到端基準。

**完成標準：** 產出 `benchmark.csv` 及分析報告，記錄版本、量化、tokens、錯誤率、品質與吞吐量；不只比較 tokens/sec。

資源：[vLLM 文件](https://docs.vllm.ai/)｜[DGX Spark vLLM](https://build.nvidia.com/spark/vllm/advanced)｜[llama.cpp](https://github.com/ggml-org/llama.cpp)

## 9. Rule Mining、Embedding 與弱監督（P1）

### 待學習
- [ ] N-gram、頻率統計、正規化、hash 去重、TF-IDF。
- [ ] 語意向量、cosine similarity、sentence-transformers。
- [ ] K-means、HDBSCAN 等分群概念、代表樣本選擇與群組品質。
- [ ] Pattern mining、support、coverage、規則衝突與例外探勘。
- [ ] Weak supervision、Labeling Functions、Snorkel、主動學習與醫師抽樣。

### 實作練習

先用 500 筆合成資料擷取句型、將實體替換為占位符、統計高頻句型；建立候選規則表，再用本地 Embedding 對去重句型分群，讓 LLM 產生候選規則及反例。在核准封閉環境逐步擴展至 39 萬筆。保留原始位置及上下文，不以相似度直接傳播標籤。

**完成標準：** 每條候選規則具有命中數、代表案例、例外及回測結果；醫師核准前不發布；能量化規則增加後的 LLM 呼叫率變化。

資源：[Sentence Transformers](https://sbert.net/)｜[scikit-learn Clustering](https://scikit-learn.org/stable/modules/clustering.html)｜[Snorkel](https://snorkelproject.org/)

## 10. Local RAG 與知識庫（P1）

### 待學習
- [ ] Retrieval-Augmented Generation：知識索引、檢索、Prompt 組裝與生成。
- [ ] SQLite 查詢、全文檢索、metadata filtering、BM25 概念。
- [ ] FAISS、本地 Embedding、向量索引儲存與版本管理。
- [ ] 檢索 Recall@k、規則適用性、強制規則與例外完整性。
- [ ] RAG 與 Fine-tuning、規則引擎及結果快取的用途差異。

### 實作練習

建立包含病徵 ID、規則、例外及代表案例的 SQLite 知識庫；先以確定性條件檢索，再選擇性加入 FAISS。比較全部規則 Prompt、確定性檢索與語意檢索的速度、準確率及漏規則情況。斷網後重啟確認仍可運作。

**完成標準：** 所有必要規則均能檢索到；更換規則版本後索引正確更新；不需要外部 API；非必要時不將全量病例向量化。

資源：[SQLite FTS5](https://www.sqlite.org/fts5.html)｜[FAISS](https://github.com/facebookresearch/faiss)

## 11. 大量資料工程與任務排程（P0）

### 待學習
- [ ] CSV、JSONL、Parquet、PyArrow、Polars、DuckDB。
- [ ] Chunk、Shard、streaming、lazy loading、記憶體控制。
- [ ] Producer-consumer、有限佇列、backpressure、背景 Worker。
- [ ] SQLite transaction、WAL、冪等寫入、唯一鍵、原子提交。
- [ ] Checkpoint、retry、timeout、任務狀態機、失敗恢復。
- [ ] Exact cache、版本化 cache key、快取失效策略。

### 實作練習

以合成資料生成 10,000 筆壓力測試報告，切成 1,000 筆 chunk。CPU 完成即寫入中間結果，再送入 LLM queue；故意中止 worker 並重啟，驗證不遺失、不重複。測試規則版本更新後不會沿用舊快取。

**完成標準：** 不等整批完成即可查詢部分結果；可重現斷點續跑；任務計數一致；能以實測吞吐量估算 39 萬與 500 萬筆耗時。

資源：[PyArrow](https://arrow.apache.org/docs/python/)｜[DuckDB](https://duckdb.org/docs/)｜[Polars](https://docs.pola.rs/)｜[Python queue](https://docs.python.org/3/library/queue.html)

## 12. 本機 Web UI 與系統整合（P1）

### 待學習
- [ ] HTTP、REST API、JSON、前後端分離、localhost。
- [ ] Streamlit 表單、session state、表格、圖表、下載按鈕。
- [ ] 背景任務與 UI 分離、polling、SSE/WebSocket 基礎。
- [ ] FastAPI 與 React/Vue（正式介面需要時再學）。
- [ ] 資料分頁、查詢與匯出、錯誤提示及操作權限。

### 實作練習

建立四頁 MVP：建立任務、即時進度、結果查詢、評估。支援選擇 Rule-only/完整分類、科別與規則版本、模型及資料檔案；可中止、續跑及匯出。關閉瀏覽器再開啟，任務仍持續且狀態正確。建立桌面捷徑或核准的自動啟動服務，避免使用者打指令。

**完成標準：** 非資訊人員可獨立操作；完全離線使用；結果可篩選並辨識未完成與待審項目；不把 500 萬筆全部載入瀏覽器。

資源：[Streamlit](https://docs.streamlit.io/)｜[FastAPI](https://fastapi.tiangolo.com/)

## 13. 雙機與離線部署（P1）

### 待學習
- [ ] Data Parallel 分片與 Tensor Parallel 的差別。
- [ ] 兩台獨立節點的工作分派、結果合併、manifest 與 checksum。
- [ ] Docker Compose、本地服務啟動、備份與恢復。
- [ ] 離線模型載入、停用遙測及外部下載、網路隔離測試。
- [ ] 醫療資料去識別化、再識別風險、資料最小化、存取控制。

### 實作練習

先以 EdgeXpert 單機穩定運作，再將合成資料切成互斥分片分派至兩台設備（依核准交換方式）。比較吞吐量及標籤一致性；合併時檢查 Report ID 缺漏、重複與版本。完成乾淨環境離線復原測試。

**完成標準：** 不依賴 Internet，並可在核准環境重現部署；清楚知道拆句並不等於去識別化，不自行帶出真實病例。

## 14. 暫緩但值得理解的技術（P2）

- [ ] Fine-tuning、LoRA、QLoRA、PEFT、訓練/驗證/測試集。
- [ ] Classification Head、CE/BCE Loss、logits、softmax/sigmoid、masking、信心校正。
- [ ] Teacher-student distillation、pseudo labels、弱標註噪音。
- [ ] TensorRT-LLM、進階量化、自訂 GPU kernel。
- [ ] 分散式排程、PostgreSQL、Redis、Kubernetes（有實際規模需求再導入）。

目前分類頭尚未完成，且醫師決議暫不訓練。只有在規則與批次最佳化後仍存在明確瓶頸、累積足夠可靠標註並經討論核准時，才重新評估。不要為了學習而增加正式系統依賴。

## 15. 建議 12 週學習與實作安排

| 週次 | 學習主題 | 當週應產出 |
|---|---|---|
| 1 | Linux、GPU、ARM64、Git、測試 | 環境盤點、乾淨 repo、測試框架 |
| 2 | Transformer、MoE、量化、vLLM | 模型 Benchmark、離線安裝包 |
| 3 | Regex、報告章節、醫療 NLP | 前處理及病徵擷取 |
| 4 | 規則引擎、評估、混淆矩陣 | Rule-only、500 筆回歸測試 |
| 5 | N-gram、去重、頻率統計 | 句型候選表 |
| 6 | Embedding、分群、弱監督 | 候選規則與回測流程 |
| 7 | SQLite 檢索、Local RAG | 版本化規則知識庫 |
| 8 | Parquet、DuckDB、Queue | 資料分片與串流處理 |
| 9 | Cache、Checkpoint、效能測試 | 續跑驗證與吞吐量報告 |
| 10 | Streamlit、背景 Worker | 建立任務及即時進度 UI |
| 11 | 結果查詢、評估、匯出 | 完整操作 MVP |
| 12 | 離線部署、雙機、壓力測試 | 驗收報告及操作手冊 |

順序可因斷網日期、醫師驗證或資安核准調整；斷網準備優先。真實資料實驗只能在院內核准條件具備後進行。

## 16. 避免 AI 協助開發造成學習不足

每個模組依照「先理解原理 → 自己寫最小範例 → 使用 AI 協助擴展 → 閱讀關鍵程式 → 測試 → 記錄學習」執行。

- [ ] 能不看 AI 答案說明模組輸入、輸出及錯誤情境。
- [ ] 能解釋關鍵參數、時間與空間複雜度或實際效能影響。
- [ ] 自行完成一個最小可運作版本及至少一個邊界測試。
- [ ] 對 AI 產出的程式進行 review，檢查版本相容性及敏感資料處理。
- [ ] 保留每週實驗紀錄：假設、方法、結果、失敗原因、下一步。

學習成果應以可執行模組、測試及 Benchmark 衡量，而非單純看完課程。上述資源為建議入口，本次未逐一重新查證網址及版本；使用前需確認目前環境的相容性，避免下載未核准資源。
