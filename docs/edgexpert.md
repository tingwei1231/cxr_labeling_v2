# MSI EdgeXpert 安裝與操作手冊

先以 Python 3.12 跑通合成資料和中文介面，再接 GPU 模型。EdgeXpert 的 DGX OS 使用 Linux ARM64。請複製整個 `clinical-labeling-v2/`，保留 `configs/`、`deployment/` 與隱藏目錄 `.streamlit/`。Linux 端重新建立 `.venv/`，並從空的 `work/` 開始。[MSI EdgeXpert 規格](https://ipc.msi.com/product_detail/Industrial-Computer-Box-PC/AI-Supercomputer/EdgeXpert-MS-C931)

## 1. 確認系統與套件

```bash
uname -m
cat /etc/os-release
python3.12 --version
python3.12 -m venv --help
getconf GNU_LIBC_VERSION
```

預期架構為 `aarch64`。專案固定版本的 PyArrow ARM64 wheel 需要 glibc 2.28 以上，DuckDB 也提供 Linux ARM64 的 CPython 3.12 wheel。[PyArrow 26.0.1](https://pypi.org/project/pyarrow/26.0.1/#files) · [DuckDB 2.0.1](https://pypi.org/project/duckdb/2.0.1/#files)

如果機器使用 Ubuntu 24.04 套件來源且缺少 Python 或 venv，在可連網的準備階段執行下面兩行。已有可建立 venv 的 Python 3.12 時可直接進到下一步。

```bash
sudo apt update
sudo apt install python3.12 python3.12-venv
```

應用相依套件由 `requirements.txt` 管理。

| 套件 | 用途 |
| --- | --- |
| PyArrow 26.0.1 | Parquet 匯入與提交 |
| PyYAML 6.0.3 | YAML 規則包 |
| openpyxl 3.1.5 | Excel 匯入與匯出 |
| Streamlit 1.68.0 | 中文 Web 介面 |
| DuckDB 2.0.1 | 查詢已提交的 Parquet 結果 |

SQLite 由 Python 標準庫提供，專案使用 FTS5。下列煙霧測試中的 `demo` 會建立 SQLite 資料庫並驗證這條路徑。僅規則和固定回覆模式都能用 CPU 執行。

## 2. 安裝與試跑

可連網時，在 EdgeXpert 專案目錄執行。

```bash
cd ~/clinical-labeling-v2
python3.12 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python main.py demo --count 6
sh deployment/start-linux.sh
```

合成試跑應印出 `COMPLETED` 和 6 筆已提交報告。啟動器會在同一個 terminal 啟動 worker 與 Streamlit。在 EdgeXpert 的瀏覽器開啟 `http://127.0.0.1:8501`。用筆電操作時，在筆電執行 SSH 轉送，並用筆電瀏覽器開啟同一網址。將帳號和主機名稱換成實際值。

```bash
ssh -N -L 8501:127.0.0.1:8501 帳號@EdgeXpert主機
```

### 介面操作

1. 在「任務總覽」確認剛才的合成任務已完成。
2. 自行建任務時，在「規則管理」填寫發布者並載入 `configs/synthetic-alpha.json`，按「發布合成規則」。
3. 到「匯入與建任務」，選擇 `configs/synthetic-reports.csv`。若從筆電瀏覽器操作，請選筆電上專案副本的檔案。欄位保留 `source_key` 和 `report`，匯入後選擇資料集與規則包，以「僅規則」加入佇列。
4. 到「結果與匯出」選取已完成任務。輸出寫入 EdgeXpert 專案的 `work/exports/`。匯出 XLSX 時先填病徵 ID，例如 `alpha`。
5. 在啟動器的 terminal 按 Ctrl+C 關閉介面和 worker。再次啟動時使用相同的 `work/`，便可查閱既有任務。

## 3. EdgeXpert 已斷網時

在另一台可連網且相容的 Linux ARM64 準備機，用 Python 3.12 從同一版專案目錄建立 wheelhouse。下列指令在專案旁建立獨立資產目錄。

```bash
bundle="$PWD/../clinical-v2-linux-arm64"
prepare_env="$PWD/../.clinical-v2-bundle-venv"
python3.12 -m venv "$prepare_env"
"$prepare_env/bin/python" -m pip install --only-binary=:all: -r requirements.txt
mkdir -p "$bundle/wheels"
"$prepare_env/bin/python" -m pip freeze > "$bundle/requirements.lock"
"$prepare_env/bin/python" -m pip download --only-binary=:all: \
  -r "$bundle/requirements.lock" -d "$bundle/wheels"
python3.12 deployment/assets.py create "$bundle" linux-arm64
```

把專案與 `clinical-v2-linux-arm64/` 一起移到 EdgeXpert。先確認已安裝 Python 3.12 與 venv，且 `python3 --version` 顯示 3.12，因為離線安裝器使用系統的 `python3`。若離線機還缺系統套件，需另準備與 DGX OS 版本相容的 ARM64 系統套件。專案附的 `requirements.lock` 是 Windows 開發環境紀錄，離線安裝請以 ARM64 資產目錄內新產生的 lock 為準。

```bash
cd ~/clinical-labeling-v2
sh deployment/install-linux.sh ~/clinical-v2-linux-arm64
.venv/bin/python -m pip check
.venv/bin/python main.py demo --count 6
sh deployment/start-linux.sh
```

## 4. 接上 GPU 模型

只有要用真實模型跑完整分類時，才需要準備相容於 GB10 的模型服務。先用 `nvidia-smi` 確認機器能看見 GPU。若採容器部署，另外確認 Docker 與 NVIDIA 容器執行環境，並在斷網前備齊相容的 Linux ARM64 推論映像、模型權重、tokenizer 和模型設定。引擎與模型的搭配依 NVIDIA 的單機指引選擇。[NVIDIA vLLM 單機指引](https://build.nvidia.com/spark/vllm)

在 EdgeXpert 上把模型 API 綁定至本機，例如 `http://127.0.0.1:8000/v1/chat/completions`。先確認模型服務支援此端點與 JSON 回覆，再依 `deployment/local-model.example.json` 填入實際端點、模型名稱、模型與 tokenizer revision、量化及生成參數。透過「匯入與建任務」上傳設定，選擇「完整分類」，用少量合成資料驗證。這份手冊依原始碼、下載資產資訊及官方文件核對，EdgeXpert 實機與院內斷網驗收仍待執行。
