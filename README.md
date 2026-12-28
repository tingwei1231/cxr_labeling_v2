# Clinical Labeling V2

以合成資料試行的單機離線分類專案。支援英文報告、中文操作介面、CSV／Parquet／XLSX 匯入、版本鎖定、規則與本地模型流程、候選探勘、評估與快照匯出。臨床 Schema 與規則目前待醫師核准。開發環境請使用合成資料。

## 第一次執行

部署到 MSI EdgeXpert 時，請依 [EdgeXpert 安裝與操作手冊](docs/edgexpert.md) 建立 Linux ARM64 環境、啟動介面及準備斷網安裝包。

在 V2 目錄使用 Python 3.12 及本地相依套件。已安裝 PyArrow、PyYAML、openpyxl 的環境可以先跑 CLI 演示。若目錄仍在舊版工作區內，可沿用上層虛擬環境。

    ..\.venv\Scripts\python.exe main.py demo --count 500
    ..\.venv\Scripts\python.exe -m pytest -q

演示寫入 work，並印出 job_id、狀態和提交統計。也可以分步進行。

    python main.py import configs/synthetic-reports.csv
    python main.py publish configs/synthetic-alpha.json --publisher demo
    python main.py create DATASET_ID PACKAGE_HASH --mode rule-only
    python main.py run JOB_ID
    python main.py status JOB_ID
    python main.py export JOB_ID work/results.csv

匯入可指定 --key 和 --text。來源列鍵採文字格式，例如 0001。相同鍵記為拒收，不同鍵即使報告相同也保留各自 ID。Excel 匯出加 --finding alpha。Pause、resume、cancel 分別用相同名稱的子命令，參數為 JOB_ID。

## 中文介面

在另一個程序啟動 worker，再啟動 Streamlit。Windows 也可雙擊 deployment/start-windows.cmd。Linux 可執行 sh deployment/start-linux.sh。

    python main.py worker
    python -m streamlit run app.py

瀏覽器開啟 127.0.0.1:8501。從「規則管理」發布合成規則，於「匯入與建任務」匯入 configs/synthetic-reports.csv 並加入佇列。總覽可以暫停、續跑和取消。結果頁支援病徵篩選與匯出。關閉瀏覽器後 worker 可繼續運作。介面與 worker 需使用相同的 CLINICAL_WORK 工作目錄。

## 推論、探勘與評估

- 完整分類和效能驗證可讀取 deployment/local-model.example.json 格式的模型設定。固定回覆可用作流程測試。本機 adapter 使用 loopback HTTP，模型及 tokenizer 的 revision 由部署人員鎖定。
- 缺少語意支持的模型候選留待審核。原文索引不足、輸出缺漏或格式錯誤進有限重試。規則衝突由既定優先序裁決，無裁決時保留待審。
- 以 main.py mine DATASET_ID 產出候選句型。main.py backtest DATASET_ID PACKAGE_PATH 列出命中、衝突及具原文位置的審核樣本。
- 評估使用 main.py evaluate JOB_ID GOLD.csv。CSV 欄位為 report_id、finding_id、label。含未決、待審、缺列的混淆矩陣會保留評估分母。
- 規則包可使用 JSON、YAML 或 Excel。Excel 的 Package 工作表第一列為欄名，後續 A 欄放欄位名、B 欄放值，findings 和 rules 放 JSON。規則生命週期以候選檔、合成發布、退役及固定過往版本為主。

## 離線安裝與復原

每個平台在相同架構的準備機器上建立自己的 wheelhouse 與 requirements.lock。將 wheels、requirements.lock、模型、tokenizer、引擎和授權檔放入對應平台資產目錄，使用 deployment/assets.py create BUNDLE TARGET 登記 SHA256。linux-arm64 與 linux-x86_64 可使用 deployment/install-linux.sh BUNDLE 校驗及離線安裝。Windows 以同一支 assets.py 的 verify 子命令校驗，再用 pip install --no-index --find-links BUNDLE/wheels -r BUNDLE/requirements.lock 安裝。要驗證完整斷網部署，需在目標設備以網路隔離環境執行。

停止 worker 並關閉介面後備份整個工作目錄。還原到新路徑後，指定該工作目錄使用 status 和 run 驗證 SQLite 清單與已登記 Parquet 的雜湊。中斷時若仍有工作租約，預設等候最長十分鐘。較舊未登記的結果會在重領單位時移到 quarantine。可用下列合成演練核對提交邊界。

    python deployment/recovery_check.py work/recovery-50000

工作包與驗收狀態見 [進度與驗收](docs/acceptance.md)。舊版追溯見 [基準與遷移對照](docs/baseline.md)。

醫師標註轉換、評估指令及後續進度見 [CXR 開發與驗收計畫](docs/v2/cxr_physician_plan.md)。

### P1.24.13 GB10 部署前檢查

於 GB10 Linux 專案目錄使用現有工作區及本機模型設定，兩種來源擇一。

    .venv/bin/python -B gb10_check.py --root work --job JOB_ID
    .venv/bin/python -B gb10_check.py --root work --model MODEL.json

預設工作目錄沿用 CLINICAL_WORK 或 work。輸出 JSON，八項全通過才回傳 PASS
及退出碼 0，其餘為 BLOCKED 及退出碼 1。沒有指定設定或設定無效時只探測預設
127.0.0.1:8000 的健康端點，不比對模型名稱。範例設定須先替換 verified- 開頭的值。
本檢查依 GB10 範例要求明列 temperature 與 max_tokens，使用本機 /v1/chat/completions 路徑。

- 檢查 Linux ARM64、nvidia-smi 是否列出 NVIDIA GB10、SQLite 必要資料表與 quick_check。
- 依 Linux /proc 核對標準啟動指令 main.py [--root 目錄] worker 與工作目錄。
  程序存在不能證明佇列持續前進。Streamlit 使用 /_stcore/health，可用 --ui-port 調整 8501。
- 只以本機 GET 檢查 /health，成功後才比對 /v1/models 的服務名稱。
  連線失敗時可在授權終端執行下列唯讀檢查，容器名稱依現有基準設定。

      sudo docker inspect --format '{{.State.Status}}' cxr-gemma26b-v2
      curl --noproxy '*' --max-time 3 http://127.0.0.1:8000/health

不啟停容器、不送推論、不領取任務。PASS 未涵蓋權重內容、實際生成品質、
Web UI 各功能或正式臨床驗證授權。

### P1.24.14 既有 GB10 服務啟動與合成驗收

在專案目錄執行，確認啟動期間不新增任務。Docker 權限不足時須由操作員在終端輸入 sudo 密碼。

    bash deployment/start-gb10.sh && .venv/bin/python -B gb10_smoke.py

只針對 cxr-gemma26b-v2，核對既有映像 ID 前綴 db59febc6c47 及單一
127.0.0.1:8000 映射。已在執行則不重啟。停止狀態下先查看當前工作區佇列，
有 PENDING 或 RUNNING 時拒絕啟動。健康等待上限約 20 分鐘，逾時不自動停機。
此操作不建立或替換容器，啟動後服務會持續占用 GPU。

可單獨執行第二個命令。核對 /health 與服務名稱後在暫存工作區跑兩份合成報告。
一份走規則，另一份要求模型傳回 Alpha detected 的陽性證據與正確字元範圍。
兩份完成且一次模型請求即通過證據檢查才算 PASS。失敗時不放寬驗收條件。
只印出狀態及計數。模型與 tokenizer revision、量化設定未核實，結果僅供流程驗收。

### P1.24.14b GB10 合成證據位置對照

    .venv/bin/python -B gb10_smoke.py
    .venv/bin/python -B gb10_smoke.py --clause-offsets

2026-12-28 實機驗收，原設定兩次回覆均缺少必要目標，基線 FAIL。
第二條命令額外要求依 targets 回答，由 REPORT 自動列出全部子句與字元位置，
無標籤或答案。相同合成案例連續三輪 PASS，每輪兩份報告、一次模型請求、
一筆證據通過、零失敗。未修改 validate_reply 判定，不能據此推估臨床效能。

clause_offsets 預設關閉。增加的文字會占用上下文，長報告尚未驗收。
模型設定雜湊涵蓋此選項，附加提示詞由 inference.py 的來源雜湊追蹤。
本次修改會使舊快照顯示來源差異。保留原快照，後續定版需重啟 worker 並重新凍結。
