import json
import os
import uuid
from contextlib import closing
from pathlib import Path

import streamlit as st
from evaluation_view import evaluation_page
from fixtures import synthetic_package
from knowledge import load_package, publish
from pipeline import control, create_job, summary
from result_view import explore, review_queue
from review_export import build as review_stats, export_review
from rule_mining import mine
from storage import Store, development_datasets
from validation_preflight import FIELDS, inspect_readiness, inventory, fingerprint
from validation_drift import compare

st.set_page_config(page_title="Clinical Labeling V2", layout="wide")
store = Store(os.environ.get("CLINICAL_WORK", "work"))


MODES = {"rule-only": "僅規則", "full": "完整分類", "benchmark": "效能驗證"}
STATUS = {"PENDING": "排隊中", "RUNNING": "執行中", "PAUSED": "已暫停",
          "COMPLETED": "已完成", "FAILED": "失敗", "CANCELLED": "已取消"}


def job_panel(stats):
    counts = stats["counts"]
    done, total = counts.get("reports", 0), stats["total_reports"]
    exhausted = counts.get("reason:MODEL_RETRY_EXHAUSTED", 0)
    review = counts.get("NEEDS_REVIEW", 0)
    state = stats["status"]
    title = (f"{stats['job_id'][:12]} · {MODES[stats['mode']]} · {STATUS[state]} · "
             f"{done:,} / {total:,} 份")
    if review:
        title += f" · 待審 {review:,} 欄"
    if exhausted:
        title += f" · 重試耗盡 {exhausted:,} 欄"
    with st.expander(title, expanded=state in ("RUNNING", "FAILED")):
        st.progress(done / total if total else 0, text=f"已提交 {done:,} / {total:,} 份報告")
        st.caption(f"工作單位 · 規則已提交 {stats['rule_units']:,} · 最終結果已提交 {stats['committed_units']:,}")
        if state == "RUNNING":
            speed = round((stats["recent_reports_per_second"] or 0) * 60)
            eta = stats["eta_seconds"]
            estimate = f"預估剩餘 {eta / 60:.1f} 分鐘" if eta is not None else "暫無法估算剩餘時間"
            st.caption(f"近 60 秒提交 {speed:,} 份 · {estimate}")
        if stats["error"]:
            st.error(f"工作失敗（{stats['error']}）")
        for col, (name, number) in zip(st.columns(3), [
                ("已判定欄位", counts.get("RESOLVED", 0)),
                ("待審欄位", review), ("未決欄位", counts.get("UNRESOLVED", 0))]):
            col.metric(name, f"{number:,}")
        if exhausted:
            st.warning(f"待審欄位中有 {exhausted:,} 欄已耗盡重試次數，請人工覆核。")
        if stats["mode"] != "rule-only":
            st.caption(f"模型請求 {counts.get('model_requests', 0):,} 次 · "
                       f"失敗嘗試 {counts.get('model_failed_attempts', 0):,} 次（含重試）")
        choices = {"pause": "暫停", "resume": "續跑", "cancel": "取消"}
        states = {"PENDING": ["pause", "cancel"], "RUNNING": ["pause", "cancel"],
                  "PAUSED": ["resume", "cancel"], "FAILED": ["resume", "cancel"]}
        for action in states.get(state, []):
            if st.button(choices[action], key=f"{stats['job_id']}-{action}"):
                control(store, stats["job_id"], action)
                st.rerun()
        if st.checkbox("顯示原始統計", key=f"{stats['job_id']}-counts"):
            st.json(counts)


def uploaded(file, action):
    folder = store.root / "uploads"
    folder.mkdir(exist_ok=True)
    path = folder / (uuid.uuid4().hex + Path(file.name).suffix.lower())
    try:
        path.write_bytes(file.getbuffer())
        return action(path)
    finally:
        path.unlink(missing_ok=True)


def review_reports(job, finding):
    st.subheader("覆核統計與 Excel 報表")
    st.caption("統計依上方病徵篩選，留空可查看全任務。Excel 報表需指定單一病徵 ID。")
    left, right = st.columns(2)
    calculate = left.button("計算覆核統計")
    export = right.button("建立覆核 Excel 報表", disabled=not finding)
    if not (calculate or export):
        return
    if export:
        folder = store.root / "exports"
        folder.mkdir(exist_ok=True)
        path = folder / f"{job}-review-{uuid.uuid4().hex[:8]}.xlsx"
        try:
            report = export_review(store, job, finding, path)
        except ValueError as exc:
            messages = {"NO_MATCHING_RESULTS": "沒有符合篩選的已提交結果。",
                        "EXCEL_ROW_LIMIT": "工作表超過 Excel 列數上限。",
                        "EXCEL_CELL_LIMIT": "欄位文字超過 Excel 儲存格上限。"}
            if str(exc) not in messages:
                raise
            st.error(messages[str(exc)])
            return
        st.success(f"已寫入 {path}")
    else:
        report = review_stats(store, job, finding)
    meta = report["metadata"]
    st.caption(f"快照時間（UTC） {meta['snapshot_at']}")
    if meta["incomplete"]:
        st.warning("任務尚未完成，僅統計快照當下已提交的結果。")
    if not report["summary"]:
        st.info("目前沒有符合條件的已提交結果。")
        return

    def percent(rate):
        return "—" if rate is None else f"{rate:.2%}"

    st.dataframe([{"病徵": key, "總欄位": v["total"], "應覆核": v["eligible"],
                   "已覆核": v["reviewed"], "待覆核": v["pending"], "完成率": percent(v["completion"]),
                   "可比較": v["comparable"], "修正": v["changed"], "修正率": percent(v["correction"]),
                   "新增判定": v["added"]} for key, v in report["summary"].items()], hide_index=True)
    st.caption("完成率以原始待審及未決欄位為分母。修正率只比較有原始標籤或候選的已覆核欄位。"
               "沒有比較基準的覆核列為新增判定。— 表示分母為零。")


def environment_check(preferred):
    st.markdown("**模型與執行環境比對**")
    st.caption("比對開發任務與本機 worker 快照。只檢查設定與本機版本，不連線驗證模型權重，"
               "比對結果不改變正式核准狀態。")
    with closing(store.connect()) as db:
        jobs = [row[0] for row in db.execute("SELECT id FROM jobs ORDER BY created DESC")]
    choices = sorted(p.stem for p in (store.root / "validation-freezes").glob("*.json")
                     if fingerprint(p.stem))
    if not jobs or not choices:
        st.info("需要開發任務及凍結快照才能比對。")
        return
    job = st.selectbox("開發任務", jobs)
    identity = st.selectbox("比對快照", choices,
                            index=choices.index(preferred) if preferred in choices else None,
                            placeholder="選擇要比對的快照")
    if identity:
        check = compare(store, job, identity)
        if check["status"] == "MATCH":
            st.success("任務設定與目前執行環境符合所選快照。")
        elif check["status"] == "DRIFT":
            st.warning("與快照不符的欄位")
            st.code("\n".join(check["changes"]), language=None)
        else:
            st.warning(check["reason"])


def readiness_page():
    st.subheader("正式驗證準備度")
    st.button("重新檢查")
    result = inspect_readiness(store.root)
    blockers = result["blockers"]
    st.warning(f"目前禁止執行正式驗證（{result['status']}） · {len(blockers)} 項阻塞")
    st.caption("依目前工作目錄的 validation-evidence.json 檢查。雜湊格式相符仍須核實佐證內容，"
               "合成演練通過不代表正式核准。")
    if "record" in blockers:
        st.warning(blockers["record"])
    labels = {**FIELDS, "approval": "核准紀錄", "authority": "獨立授權驗證", "runner": "專用執行入口"}
    rows = []
    for key, title in labels.items():
        if key in blockers:
            state = "阻塞"
        elif key == "freeze":
            state = "快照已核對"
        elif key in ("development", "holdout"):
            state = "登記版本相符"
        elif key == "duplicate_audit":
            state = "查重紀錄相符"
        elif key == "approval":
            state = "核准範圍相符"
        else:
            state = "雜湊格式相符"
        rows.append({"檢查項目": title, "狀態": state, "阻塞原因": blockers.get(key, "—")})
    st.dataframe(rows, hide_index=True, height=425)
    st.markdown("**模型凍結版本（SHA-256）**")
    if result["freeze_id"]:
        st.code(result["freeze_id"], language=None)
    else:
        st.caption("尚無可核對的正式快照。")

    environment_check(result["freeze_id"])

    with st.expander("技術佐證清單"):
        st.caption("僅列出可核對的候選版本。下載不會變更正式清單或核准狀態。")
        report = inventory(store.root, result["datasets"])
        for key, values in report["candidates"].items():
            st.write(f"{FIELDS[key]} · {len(values)} 筆")
            if values:
                st.code("\n".join(values), language=None)
        st.download_button("下載技術佐證 JSON", json.dumps(report, indent=2),
                           "technical-inventory.json", "application/json")


def render():
    st.title("臨床報告分類 V2")
    st.caption("離線開發環境 · 使用合成資料")
    page = st.sidebar.radio("功能", ["任務總覽", "匯入與建任務", "規則管理", "規則探勘",
                                     "結果與匯出", "人工覆核", "評估", "模型", "驗證準備度"])
    if page != "評估":
        st.session_state.pop("evaluation-cache", None)
    if page == "驗證準備度":
        return readiness_page()
    with closing(store.connect()) as db:
        datasets = [row[0] for row in development_datasets(db)]
        packages = {f"{r['department']} · {r['version']}": r["hash"] for r in db.execute(
            "SELECT * FROM packages WHERE status='PUBLISHED'")}
        jobs = [r[0] for r in db.execute("SELECT id FROM jobs ORDER BY created DESC")]
    if page == "規則管理":
        st.write(list(packages))
        file = st.file_uploader("合成規則包", type=["yaml", "json", "xlsx"])
        name = st.text_input("發布者")
        if st.button("發布合成規則"):
            package = uploaded(file, load_package) if file else synthetic_package()
            with closing(store.connect()) as db:
                st.success(f"已發布 {publish(db, package, name)[:12]}")
    elif page == "匯入與建任務":
        st.caption("此頁只匯入開發資料。請勿上傳獨立驗證資料。")
        with st.form("import"):
            file = st.file_uploader("報告資料", type=["csv", "parquet", "xlsx"])
            key = st.text_input("來源列鍵欄位", "source_key")
            body = st.text_input("報告欄位", "report")
            if st.form_submit_button("匯入") and file:
                data = uploaded(file, lambda path: store.import_data(path, key, body))
                st.success(f"受理 {data['accepted']} 筆，拒收 {data['rejected']} 筆")
                st.json(data["errors"])
                datasets = list(dict.fromkeys([*datasets, data["dataset_id"]]))
        if datasets and packages:
            with st.form("job"):
                dataset = st.selectbox("資料集", datasets)
                package = st.selectbox("已發布規則包", packages)
                mode = st.radio("模式", list(MODES), format_func=MODES.get, horizontal=True)
                model_file = st.file_uploader("本機模型設定 JSON", type=["json"])
                if st.form_submit_button("加入佇列"):
                    model = None if mode == "rule-only" else (
                        json.load(model_file) if model_file else {"adapter": "fixed"})
                    st.success(f"已加入佇列 {create_job(store, dataset, packages[package], mode, model)}")
        else:
            st.info("建立任務前請匯入資料並發布合成規則。")
    elif page == "規則探勘":
        if datasets:
            dataset = st.selectbox("資料集", datasets)
            if st.button("產生候選"):
                path = mine(store, dataset)
                st.dataframe(json.loads(path.read_text(encoding="utf-8"))["patterns"])
        else:
            st.info("請先匯入資料。")
    elif page == "模型":
        st.write("模型設定於建立任務時載入。留空會使用合成固定回覆。")
        st.code(Path("deployment/local-model.example.json").read_text(encoding="utf-8"), language="json")
    elif page == "任務總覽":
        @st.fragment(run_every="3s")
        def queue():
            with closing(store.connect()) as db:
                current = [row[0] for row in db.execute("SELECT id FROM jobs ORDER BY created DESC")]
            if current:
                st.caption("每 3 秒更新一次。欄位統計只計入已提交的最終結果。")
            for job in current:
                job_panel(summary(store, job))
            if not current:
                st.info("目前沒有任務。")
        queue()
    elif jobs:
        job = st.selectbox("任務", jobs)
        if page == "人工覆核":
            review_queue(store, job)
        elif page == "評估":
            evaluation_page(store, job, uploaded)
        else:
            finding = explore(store, job)
            st.subheader("原始標註匯出")
            suffix = st.radio("匯出格式", ["csv", "parquet", "xlsx"], horizontal=True)
            if suffix == "xlsx" and not finding:
                st.info("請在上方指定單一病徵 ID 後再匯出 Excel。")
            if st.button("建立匯出快照", disabled=suffix == "xlsx" and not finding):
                folder = store.root / "exports"
                folder.mkdir(exist_ok=True)
                path = folder / f"{job}-{uuid.uuid4().hex[:8]}.{suffix}"
                meta = store.export(job, path, finding)
                st.success(f"已寫入 {path}" + ("（部分結果）" if meta["incomplete"] else ""))
            review_reports(job, finding)
    else:
        st.info("請先建立任務。")


try:
    render()
except (ValueError, OSError, KeyError) as exc:
    messages = {
        "INVALID_GOLD_COLUMNS": "標準答案需各含一欄 report_id、finding_id 和 label。",
        "INVALID_GOLD_ROW": "標準答案含空白識別碼、重複鍵或不支援的標籤。",
        "EMPTY_GOLD": "標準答案沒有可評估的資料列。",
        "ANSWER_COLUMN_MAPPING": "匯入欄位疑似包含答案，請核對來源列鍵與報告欄位。",
        "AMBIGUOUS_INPUT_COLUMNS": "選取的欄名重複或過於相似，請先修正來源檔。",
        "DATASET_ROLE_CONFLICT": "來源檔已登記為其他用途，無法重複匯入。",
        "CROSS_ROLE_REPORT_OVERLAP": "報告與保留集重疊，已拒絕整批匯入。",
    }
    st.error(messages.get(str(exc), f"操作未完成（{type(exc).__name__}）。請核對欄位、檔案格式與任務狀態。"))
