# Clinical Labeling V2 架構設計原理

本文件以目前的 V2 原始碼與驗收紀錄為準。V2 把一篇英文胸部 X 光文字報告拆成多個病徵判定。規則先處理可解釋的案例，模型只補充指定的未決病徵，驗證器再決定能否採納。每個判定都可以回溯資料、規則、理由及原文位置。現行可執行版本以合成資料與規則包驗證流程，院內分類政策與簽核見 [驗收紀錄](acceptance.md)。

程式碼區塊依所在章節節錄現行實作，保留變數名稱，可透過連結查看完整函式。第 6 節另有可直接執行的合成範例。

## 1. 整體架構

```mermaid
flowchart LR
    U["操作者"] --> UI["Streamlit / CLI"]
    UI --> I["匯入與建立任務"]
    UI --> K["規則包發布"]
    I --> P[("輸入 Parquet")]
    I --> S[("SQLite 任務、租約與提交清單")]
    K --> S
    S --> W["背景 worker"]
    P --> W
    W --> A["Stage A 規則判定"]
    A --> R[("RULE 中間提交")]
    R --> B["Stage B 未決病徵推論"]
    B <--> M["本機 Gemma 服務"]
    B --> C["Stage C 回覆與證據驗證"]
    C --> D["衍生判定與結果鍵檢查"]
    D --> F[("FINAL 結果 Parquet")]
    F --> Q["DuckDB 查詢 / 匯出 / 評估"]
    S --> Q
    Q --> UI
```

介面建立任務、下達暫停或取消指令並讀取已提交進度。背景 worker 輪詢 SQLite 中的待執行任務，依序領取工作單位。EdgeXpert 的 Linux 啟動器同時啟動這兩個程序，因此關閉瀏覽器後，仍由背景程序繼續處理。CLI 的 `demo` 則直接呼叫流水線，在同一程序中完成合成試跑。這兩條入口共用匯入、規則、分類及儲存程式。 [介面](../app.py) · [CLI 與 worker](../main.py) · [Linux 啟動器](../deployment/start-linux.sh)

| 元件 | 責任 | 採用理由 |
| --- | --- | --- |
| Streamlit | 匯入、下單、任務狀態、結果與匯出 | 讓操作人員能從瀏覽器使用同一套 Python 流程 |
| SQLite | 保存任務狀態、版本清單、工作租約、規則索引、快取和提交紀錄 | 小筆狀態更新可使用交易與唯一鍵 |
| PyArrow／Parquet | 寫入報告分片、規則中間結果及最終結果 | 欄式儲存適合批次處理，單一分片可以獨立校驗 |
| DuckDB | 查已登記的結果檔，做病徵篩選和分布聚合 | 直接查詢 Parquet，減少先載入另一個結果資料庫的成本 |
| 本機模型服務 | 按要求回傳逐病徵判定與原文區間 | 分類流程和模型推論環境可獨立部署、更換與測試 |

### 程式碼 · worker 如何接單

`worker()` 查詢可執行任務，再把每筆工作 ID 交給 `run()`。下方節錄包含輪詢、錯誤狀態更新和等待間隔。 [main.py](../main.py#L37)

```python
def worker(store):
    while True:
        with closing(store.connect()) as db:
            jobs = db.execute("""SELECT id FROM jobs WHERE status IN ('PENDING','RUNNING')
                ORDER BY created""").fetchall()
        for job in jobs:
            try:
                run(store, job["id"])
            except (OSError, ValueError, RuntimeError) as exc:
                with closing(store.connect()) as db, db:
                    db.execute("""UPDATE jobs SET status='FAILED',error=? WHERE id=? AND status IN
                                ('PENDING','RUNNING')""", (type(exc).__name__, job["id"]))
        time.sleep(2)
```

## 2. 匯入、識別與版本鎖定

`Store.import_data()` 支援 CSV、Parquet 和 XLSX。匯入時指定來源列鍵與報告欄位。來源鍵必須是文字，例如 `0001`，以保存前導零。空白報告、無效鍵或重複來源鍵會拒收並統計原因。報告原文依批寫成 Parquet，預設每個輸入分片最多 10,000 筆。任務再把分片切成預設 1,000 筆的工作單位，讓一次載入、一次提交與中斷重算的範圍都有限。 [匯入與檔案驗證](../storage.py) · [任務建立](../pipeline.py)

| 識別欄位 | 來源 | 用途 |
| --- | --- | --- |
| `dataset_id` | 來源檔 SHA256、欄位映射、分片大小與輸入格式 | 識別一次匯入所使用的資料與設定 |
| `report_id` | 資料集 ID 與來源列鍵 | 區分原文相同、來源鍵不同的報告 |
| `content_hash` | 報告原文 SHA256 | 支援完全相同原文的規則結果快取 |
| `job_id` | 建立任務時產生的 ID | 區分對同一資料執行的不同任務 |
| `finding_id` | 規則包定義的病徵 ID | 作為單篇報告內各項判定的鍵 |

例如 `0001` 和 `0002` 有相同報告文字時，兩筆有不同的 `report_id`，也能共用同一份規則判定快取。來源檔或映射改變時，資料集 ID 也會變，報告 ID 的穩定範圍因此是同一資料集。

任務清單（manifest）固定資料集、規則包、病徵 Schema、模型設定、工作單位大小，以及前處理、驗證器、流水線和提示詞版本。worker 啟動或續跑時會重新比對清單與檔案雜湊。規則更新後要以新版本建立任務，讓舊結果仍能追溯原本採用的規則。模型與 tokenizer revision 是部署端填入的設定，服務背後實際載入哪份權重仍需由部署端核對。 [任務版本與續跑](../pipeline.py) · [模型設定範例](../deployment/local-model.example.json)

### 程式碼 · 三種識別值與任務清單

`source_hash` 描述整個來源檔，`mapping` 描述如何解析它。兩者連同分片及檔案格式一起納入資料集 ID。 [storage.py](../storage.py#L115)

```python
path = Path(path)
source_hash = hash_file(path)
mapping = dict(version="text-columns/1", key=key, body=body)
dataset_id = digest(canonical([source_hash, mapping, shard_size, path.suffix.lower()]))
```

在逐列匯入的位置，來源列鍵用來區分報告，而原文雜湊供後續快取查找。 [storage.py](../storage.py#L145)

```python
buffer.append(dict(report_id=digest(canonical([dataset_id, source_key])),
                   source_key=source_key, text=report, content_hash=digest(report)))
```

任務建立時再把資料集、規則和模型設定固定到同一份清單。 [pipeline.py](../pipeline.py#L44)

```python
manifest = dict(mode=mode, dataset_hash=digest(dataset["manifest"]), dataset_id=dataset_id,
                package_hash=package_hash, schema_hash=schema_hash(package),
                model=model, chunk_size=chunk_size, versions=VERSIONS)
```

## 3. 規則、模型與證據

### Stage A · 用規則先行分類

規則包定義病徵、允許的標籤、適用章節、正規表示式、例外及優先序。報告以 Findings、Impression、History、Comparison 等標頭定位章節，規則只在允許的區域內比對。符合例外的句子跳過該規則。若最高優先序的規則給出相同標籤，就保存匹配的原文區間與規則 ID。若這一層的規則互相衝突，保留待審。找不到可靠規則時，通常留下未決。包設定了未提及政策且整篇也找不到病徵提及時，才可輸出 `NOT_MENTIONED`。 [規則核心](../core.py) · [合成規則包](../configs/synthetic-alpha.json)

快取以原文雜湊加上執行設定摘要為鍵。Stage A 只寫入規則已完整定案的報告，取用時重新綁定當前任務和報告 ID。這讓重複文字能節省規則運算，同時保留每筆報告的來源身分。 [規則快取與結果綁定](../pipeline.py)

以下節錄從已命中的規則中取最高優先序，並用標籤集合的大小區分定案與衝突。留在同一優先序的所有證據一併保存。 [core.py](../core.py#L137)

```python
priority = max(hit[0] for hit in hits)
winning = [hit for hit in hits if hit[0] == priority]
labels = {hit[1] for hit in winning}
evidence = [hit[2] for hit in winning]
ids = sorted({span["source"] for span in evidence})
decisions[finding] = (result(labels.pop(), "RULE_MATCH", evidence=evidence, rule_ids=ids)
                      if len(labels) == 1 else result(reason="RULE_CONFLICT",
                      evidence=evidence, rule_ids=ids, review=True))
```

Stage A 在每筆報告進入分類前，用設定摘要與原文摘要查快取。固定模式、規則、Schema、模型設定與版本均參與執行摘要。 [pipeline.py](../pipeline.py#L194)

```python
execution = digest(canonical({key: manifest[key] for key in ("mode", "package_hash", "schema_hash",
                                                           "model", "versions")}))
rows, stats = [], Counter()
for report in reports:
    started = time.perf_counter()
    key = digest(canonical([report["content_hash"], execution]))
    cached = db.execute("SELECT payload FROM cache WHERE key=?", (key,)).fetchone()
```

### Stage B · 把未決病徵交給模型

「完整分類」及「效能驗證」共用分類流程。模型階段只收集狀態為 `UNRESOLVED` 的病徵，同一篇報告的目標一起送出。提示包含原文、目標病徵、對應規則及可選的全文搜尋（FTS）代表例。章節衝突若已標為 `NEEDS_REVIEW`，會直接保留待審。「僅規則」會跳過模型請求。

`fixed` adapter 用預存回覆測試管線。實際推論用 `local` adapter，對同一台主機的 loopback HTTP 端點送出 OpenAI 相容請求，並要求 JSON 回覆。Gemma 26B A4B 和 31B 的部署差異集中在模型服務、權重和任務設定。測試時，`model_requests` 顯示 adapter 嘗試次數，要確認真實 GPU 路徑還需核對本次任務用的是 `local`，並查看模型服務端的請求紀錄。 [模型介面與提示](../inference.py) · [模型分流與統計](../pipeline.py) · [EdgeXpert 部署](edgexpert.md)

這段分流只從當前報告的 `UNRESOLVED` 結果抽出目標。同一篇報告在每次嘗試時共用一份請求。 [pipeline.py](../pipeline.py#L225)

```python
stats = Counter()
for report in reports:
    pending = [row for row in grouped[report["report_id"]] if row["decision_status"] == "UNRESOLVED"]
    if not pending or manifest["mode"] == "rule-only":
        continue
    renew(store, unit)
    targets = [row["finding_id"] for row in pending]
```

本機 adapter 將目標與規則上下文放入 HTTP 請求，然後從模型的訊息內容讀取 `findings`。 [inference.py](../inference.py#L39)

```python
def request(settings, report, targets, context):
    if settings["adapter"] == "fixed":
        return settings.get("replies", {}).get(report, [])
    body = dict(settings.get("generation", {}))
    body.update(model=settings["model"], messages=[{"role": "system", "content": PROMPT},
                {"role": "user", "content": canonical(dict(report=report, targets=targets, rules=context))}],
                stream=False, response_format={"type": "json_object"})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    query = Request(settings["endpoint"], canonical(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"})
    with opener.open(query, timeout=60) as response:
        payload = json.load(response)
    return json.loads(payload["choices"][0]["message"]["content"])["findings"]
    return json.loads(payload["choices"][0]["message"]["content"])["findings"]
```

### Stage C · 把候選判定轉為可稽核結果

1. 檢查回覆是否完整覆蓋目標病徵，且每個病徵只出現一次。再檢查標籤是否合法，以及原文區間的型別、邊界和章節。
2. Evidence 使用 Python 字串的零起算 Unicode 字元索引 `[start, end)`。例如合成句 `Findings: Alpha is present.` 的 `report[10:26]` 為 `Alpha is present`。同一字串一旦被重新排版，位置可能改變，因此證據始終對原始報告切片。
3. 目前模型自動定案還要求證據位在 Findings 或 Impression，同一句與引用內容均符合該標籤設定的語意樣式，且規則包允許自動定案。證據格式正確但未通過語意判定時，保留 `candidate_label` 並標記待審。
4. 請求或格式錯誤最多嘗試兩次。超過報告字元上限、或兩次仍失敗時，保留待審與原因。字元上限是應用端防護，模型服務仍有自己的 token 上限。
5. 流水線最後依規則包執行衍生判定，例如以既有病徵狀態推導合成摘要。提交前核對預期與實際的「報告 × 病徵」鍵集合，並檢查列數。

[回覆驗證](../inference.py) · [衍生政策](../core.py) · [鍵集合檢查](../pipeline.py)

| 概念 | 意義 |
| --- | --- |
| `POSITIVE`／`NEGATIVE` | 按規則包語義標為存在或明確否定 |
| `UNCERTAIN` | 原文表達不確定，且這個語義已定案 |
| `NOT_MENTIONED` | 未提及政策成立 |
| `UNRESOLVED` | 系統缺少足夠判定依據，正式標籤留空 |
| `NEEDS_REVIEW` | 規則衝突或模型候選需要審查，正式標籤留空 |

回覆已通過欄位與原文範圍檢查後，這段程式再檢查章節、整句及引用文字。語意樣式成立時採用模型標籤，否則把回覆留在 `candidate_label`。最後以病徵 ID 的集合確認每個目標都有回覆。 [inference.py](../inference.py#L78)

```python
    policy = package["findings"][finding]
    semantic_patterns = policy.get("model_evidence_patterns", {})
    pattern = semantic_patterns.get(label)
    if evidence and pattern and section in ("findings", "impression") and not policy.get("always_review", False):
        for clause in re.finditer(r"[^.!?\n]+", report[section_start:section_end]):
            if (section_start + clause.start() <= start < end <= section_start + clause.end() and
                    re.fullmatch(pattern, clause[0].strip(), re.IGNORECASE) and
                    re.fullmatch(pattern, report[start:end].strip(), re.IGNORECASE)):
                entries[finding] = result(label, "MODEL_EVIDENCE_SUPPORTED", "MODEL", evidence)
                break
        if finding in entries:
            continue
    decision = result(reason="MODEL_SEMANTIC_REVIEW", source="MODEL", evidence=evidence, review=True)
    decision["candidate_label"] = label
    entries[finding] = decision
if entries.keys() != set(targets):
    raise ValueError("MODEL_TARGET_MISSING")
return entries
```

### 用三筆資料走一遍

| 合成報告 | Stage A | 完整分類的後續行為 |
| --- | --- | --- |
| `Findings: Alpha is present.` | `POSITIVE`，保存原文位置及規則 ID | 直接保留規則結果 |
| `Findings: Alpha is present. No alpha.` | 同優先序衝突，`NEEDS_REVIEW` | 保留兩處證據，交由審查 |
| `History: Alpha is present.` | 原文有提及，章節不符合斷言規則，`UNRESOLVED` | 送模型。若證據仍只有病史，保留待審 |

`COMPLETED` 表示所有工作單位已提交，仍可包含待審列。報告數量、結果列數和可靠判定數應分別核對。以所有報告都對應三個必要病徵且沒有額外衍生欄位的規則包為例，500 篇報告會產生 1,500 筆長表結果。

## 4. 儲存與中斷恢復

worker 用 SQLite 交易取得工作單位，記錄持有者、執行世代（generation）與租約到期時間。世代放進輸出檔名。提交當下會重新驗證租約和世代，避免較早的執行程序晚到後覆蓋較新的結果。過期工作單位可由 worker 重領，預設租約 600 秒，模型處理期間接近到期時才續約。暫停會停止派發下一個單位，正在執行的單位可完成提交。 [租約、狀態與提交實作](../pipeline.py)

```mermaid
sequenceDiagram
    participant W as Worker
    participant P as Parquet
    participant S as SQLite
    W->>S: 取得工作租約與世代
    W->>P: 寫暫存檔、同步寫入、同目錄更名
    W->>S: 驗證租約並登記路徑、雜湊及統計
    Note over P,S: 讀取方只認 SQLite 已登記提交
    W->>W: RULE 後進模型與驗證
    W->>P: 寫入 FINAL 檔案
    W->>S: 登記 FINAL 並釋放租約
```

檔案存在與正式可查詢之間有一條清楚的界線。先讓 Parquet 完整寫入，再用 SQLite 交易登記。主鍵 `(job_id, unit, stage)` 使每個工作單位的同一階段只有一筆正式提交。

| 中斷位置 | 續跑行為 |
| --- | --- |
| RULE 檔案已寫、SQLite 未登記 | 重領後隔離舊世代的未登記檔，重新做規則階段 |
| RULE 已登記、FINAL 尚未登記 | 讀取已驗證的 RULE 結果，重做尚未正式提交的後半段 |
| FINAL 檔案已寫、SQLite 未登記 | 只承認已登記的 RULE，未登記的 FINAL 依世代隔離 |
| FINAL 已登記 | 領取時跳過已完成單位，保留原本結果 |

這套設計提供**結果提交的冪等性**。若恰好停在模型回覆後、FINAL 登記前，該工作單位的部分模型呼叫可能重做。若服務的輸出具有隨機性，重做後的候選也可能不同。50,000 筆恢復演練使用固定回覆，檢驗程序終止後的列鍵、證據與原因一致性。實際斷電與真實模型恢復見部署驗收項目。 [檔案寫入與讀取](../storage.py) · [恢復演練](../deployment/recovery_check.py) · [驗收紀錄](acceptance.md)

### 程式碼 · 先寫檔，再登記提交

`write_parquet()` 將資料寫到同目錄的暫存檔，完成同步後才更名。 [storage.py](../storage.py#L53)

```python
def write_parquet(path, rows, schema):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("xb") as handle:
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
```

`commit()` 先取得檔案雜湊，再開始 SQLite 交易。租約仍有效且任務可提交時，寫入提交紀錄。下面的 `fault()` 是恢復演練用來注入中斷的位置。 [pipeline.py](../pipeline.py#L127)

```python
def commit(store, unit, stage, rows, stats, fault):
    job_id, number = unit["job_id"], unit["unit"]
    path = store.root / "results" / job_id / stage.lower() / f"{number}-{unit['generation']}.parquet"
    checksum = write_parquet(path, rows, RESULT_SCHEMA)
    fault(f"{stage}_BEFORE_COMMIT")
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute("""
            SELECT 1 FROM units WHERE job_id=? AND unit=? AND owner=? AND generation=? AND expires>?
            """, (job_id, number, unit["owner"], unit["generation"], time.time())).fetchone()
        status = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()[0]
        if not active or status == "CANCELLED":
            raise ValueError("LEASE_LOST_OR_CANCELLED")
        db.execute("INSERT INTO commits VALUES (?,?,?,?,?,?,?,?)",
                   (job_id, number, stage, path.relative_to(store.root).as_posix(), checksum,
                    len(rows), canonical(stats), now()))
        if stage == "FINAL":
            db.execute("UPDATE units SET owner=NULL,expires=NULL WHERE job_id=? AND unit=?", (job_id, number))
    fault(f"{stage}_AFTER_COMMIT")

```

續跑時，已登記的 RULE 會經過檔案驗證後重新載入。只有首次做規則階段時才寫入新的 RULE 提交。 [pipeline.py](../pipeline.py#L285)

```python
reports = reports_for(verified_inputs[unit["shard"]], unit["offset"], unit["size"])
with closing(store.connect()) as db:
    prior = db.execute("SELECT * FROM commits WHERE job_id=? AND unit=? AND stage='RULE'",
                       (job_id, unit["unit"])).fetchone()
if prior:
    rows = pq.read_table(store.checked_path(prior)).to_pylist()
    stats = Counter(json.loads(prior["stats"]))
else:
    with closing(store.connect()) as db, db:
        rows, stats = stage_a(db, reports, manifest, package, job_id)
    commit(store, unit, "RULE", rows, stats, fault)
stats.update(stage_b_c(store, unit, reports, rows, manifest))
```

## 5. 規則演進、查詢與評估

規則探勘從報告抽取帶章節和來源位置的句型，做頻率、N-gram 與數字占位統計。候選可用回測計算命中與衝突，並產生少量帶位置的樣本。正式任務只能選已發布的規則包雜湊。發布的包可退役，歷史任務依其清單保留可追溯性。現行發布入口接受合成規則包，CXR 臨床規則移植及簽核仍列於驗收。 [規則探勘](../rule_mining.py) · [發布與查詢](../knowledge.py) · [CXR 草案](../configs/cxr-draft.json)

查詢與匯出只使用 SQLite 已登記的 FINAL 檔案。匯出會固定當下的提交快照，攜帶任務狀態、時間戳、工作指紋及未完成旗標。結果採長表，一列代表一個報告內的一個病徵，方便用 DuckDB 聚合、用 CSV 或 Parquet 交換。XLSX 匯出要求指定病徵，並檢查列數上限。 [儲存、查詢和匯出](../storage.py)

評估依 `(report_id, finding_id)` 對齊標準答案。Gold 中沒有預測的列記為 `MISSING`，已有結果但留空的列保留其決策狀態。系統逐病徵輸出混淆矩陣、精確率、召回率、特異度、F1、不確定性召回與召回率信賴區間，並計算已定義 F1 的病徵平均。程式中的特異度以明確標為 `NEGATIVE` 的 gold 列為分母。院內盲測還需要病例和時間隔離、Evidence 審查政策與事前定義的門檻。 [評估實作](../evaluation.py) · [驗收紀錄](acceptance.md)

### 程式碼 · 候選、發布、查詢與評估

探勘保留原文區間，再把數字替換成 `[NUMBER]` 以統計共通句型。標準化文字用於聚合，原文區間仍可定位回原報告。 [rule_mining.py](../rule_mining.py#L34)

```python
offset = start + sentence.start() + len(raw) - len(raw.lstrip())
evidence = canonical(dict(report_id=row["report_id"], start=offset,
                          end=offset + len(text)))
normalized = re.sub(r"\b\d+(?:[.,]\d+)?\b", "[NUMBER]", text.casefold())
words = re.findall(r"\[NUMBER\]|[\w'-]+", normalized)
candidates = [("sentence", normalized)]
candidates.extend(("ngram", " ".join(words[index:index + ngram]))
                  for index in range(len(words) - ngram + 1))
db.executemany("""INSERT INTO patterns VALUES (?, ?, ?, 1, ?)
    ON CONFLICT(kind,section,pattern)
    DO UPDATE SET occurrences=occurrences+1""",
    ((kind, section, pattern, evidence) for kind, pattern in candidates))
```

發布以內容雜湊比較傳入規則包和既有版本。同科別與版本已有不同內容時，會拒絕發布。 [knowledge.py](../knowledge.py#L39)

```python
payload = canonical(package)
fingerprint = digest(payload)
with db:
    db.execute("INSERT OR IGNORE INTO packages VALUES (?, ?, ?, ?, ?, 'PUBLISHED')",
               (fingerprint, package["department"], package["version"], payload, publisher))
    row = db.execute("SELECT hash,status FROM packages WHERE department=? AND version=?",
                     (package["department"], package["version"])).fetchone()
    if row["hash"] != fingerprint:
        raise ValueError("PACKAGE_VERSION_ALREADY_EXISTS")
    if row["status"] != "PUBLISHED":
        raise ValueError("PACKAGE_RETIRED")
```

查詢和匯出從 `snapshot()` 取得任務狀態及已登記清單。SQL 的 `stage='FINAL'` 是進入查詢路徑的依據。 [storage.py](../storage.py#L166)

```python
def snapshot(self, job_id):
    with closing(self.connect()) as db:
        db.execute("BEGIN")
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if job is None:
            raise ValueError("UNKNOWN_JOB")
        commits = db.execute("SELECT * FROM commits WHERE job_id=? AND stage='FINAL' ORDER BY unit",
                             (job_id,)).fetchall()
        return dict(job), [dict(row) for row in commits], now()
```

評估以 gold 的每個鍵為主，沒有同鍵結果時會計入 `MISSING`。 [evaluation.py](../evaluation.py#L39)

```python
matrices = defaultdict(Counter)
for (report, finding), label in gold.items():
    matrices[finding][label, predicted.get((report, finding), "MISSING")] += 1
```

## 6. 設計取捨與實機驗證

| 設計選擇 | 收益 | 代價與查核方式 |
| --- | --- | --- |
| 規則優先，未決才送模型 | 規則命中可回溯，減少模型請求 | 規則覆蓋率依資料而變。一起看 `rule_resolved_findings`、`model_reports` 和待審原因 |
| 快取只重用相同原文與版本 | 保留決策一致性 | 小幅改寫也可能不命中，應依實際重複率估計效益 |
| 以工作單位保存 RULE 和 FINAL | 可續跑並保留中間稽核記錄 | 需要額外磁碟與校驗時間，模型階段目前逐報告同步執行 |
| 本機模型服務獨立部署 | 可按任務替換模型和對照設定 | EdgeXpert 的模型效能、JSON 成功率與記憶體使用需實測 |
| 語意閘門與待審 | 證據不足時保留原文與候選 | 待審率可能較高，應與判定品質和審閱成本一起量測 |

EdgeXpert 上已回報 6 筆與 500 筆合成流程完成。這支持應用端通路驗收。要評估 Gemma，可用同一資料集和規則包各建一個模型任務，固定提示、生成與硬體設定，記錄模型實際呼叫筆數、重試率、JSON 驗證、待審比例和時間，再用具人工標註的資料比較分類品質。若要重現舊 31B 基準，還要沿用當時的 revision、量化及推論條件。 [舊版基準](baseline.md) · [EdgeXpert 操作](edgexpert.md)

遇到問題時，可以沿資料流定位。網頁有 `PENDING` 任務而進度未動，核對 worker 是否啟動及工作目錄是否相同。完整分類已完成而 `model_requests` 為零時，查看是否存在 Stage A 未決目標，並檢查報告長度限制。若有請求卻出現 `MODEL_RETRY_EXHAUSTED`，再檢查本機 API、實際模型名稱及 JSON 格式。

### 可執行範例 · 追蹤三筆報告的規則判定

在 V2 專案根目錄，用 Python 3.12 執行下方程式。輸入是三篇合成報告，輸出依序為決策狀態、正式標籤、原因與從原文切出的證據。這段範例只呼叫 Stage A，可以直接對照第 3 節的流程表。 [core.py](../core.py#L108) · [fixtures.py](../fixtures.py#L14)

```python
from core import classify_rules
from fixtures import synthetic_package

package = synthetic_package()
for report in (
    "Findings: Alpha is present.",
    "Findings: Alpha is present. No alpha.",
    "History: Alpha is present.",
):
    row = classify_rules(report, package)["alpha"]
    evidence = [report[span["start"]:span["end"]] for span in row["evidence"]]
    print(row["decision_status"], row["label"], row["reason_code"], evidence)
```

```text
RESOLVED POSITIVE RULE_MATCH ['Alpha is present']
NEEDS_REVIEW None RULE_CONFLICT ['Alpha is present', 'No alpha']
UNRESOLVED None NO_RELIABLE_RULE []
```

## 7. 對照原始碼的閱讀順序

1. 從 [合成報告](../configs/synthetic-reports.csv)、[合成規則包](../configs/synthetic-alpha.json) 和 [規則核心](../core.py) 開始，手算一筆陽性、一筆衝突和一筆病史案例。
2. 讀 [流水線](../pipeline.py) 的 `create_job()`、`stage_a()`、`stage_b_c()` 和 `run()`，了解資料如何進入兩個提交階段。
3. 讀 [模型驗證](../inference.py) 和 [儲存](../storage.py)，追蹤同一筆 Evidence 如何從模型回覆保留到匯出。
4. 讀 [合成契約測試](../tests/test_contracts.py)、[恢復演練](../deployment/recovery_check.py) 與 [原始實作規格](v2/clinical_labeling_v2_spec.md)，對照已實作行為及正式部署的驗收範圍。

可以用兩個問題自我檢查。為什麼模型回覆正確的 JSON 後仍可能待審？如果查詢端直接掃描結果目錄，工作程序中途終止時會讀到哪些本應隔離的檔案？
