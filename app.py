import json
import os
import uuid
from contextlib import closing
from pathlib import Path

import streamlit as st
from evaluation import evaluate
from fixtures import synthetic_package
from knowledge import load_package, publish
from pipeline import control, create_job, summary
from rule_mining import mine
from storage import Store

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


def render():
    st.title("臨床報告分類 V2")
    st.caption("離線開發環境 · 使用合成資料")
    page = st.sidebar.radio("功能", ["任務總覽", "匯入與建任務", "規則管理", "規則探勘",
                                     "結果與匯出", "評估", "模型"])
    with closing(store.connect()) as db:
        datasets = [row[0] for row in db.execute("SELECT id FROM datasets")]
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
        if page == "評估":
            file = st.file_uploader("標準答案 CSV", type=["csv"])
            if file and st.button("計算指標"):
                st.json(uploaded(file, lambda path: evaluate(store, job, path)))
        else:
            finding = st.text_input("病徵 ID 篩選").strip() or None
            rows, counts = store.query(job, finding)
            st.dataframe(rows)
            with st.expander("病徵標籤分布"):
                st.dataframe(counts)
            suffix = st.radio("匯出格式", ["csv", "parquet", "xlsx"], horizontal=True)
            if st.button("建立匯出快照"):
                folder = store.root / "exports"
                folder.mkdir(exist_ok=True)
                path = folder / f"{job}-{uuid.uuid4().hex[:8]}.{suffix}"
                meta = store.export(job, path, finding)
                st.success(f"已寫入 {path}" + ("（部分結果）" if meta["incomplete"] else ""))
    else:
        st.info("請先建立任務。")


try:
    render()
except (ValueError, OSError, KeyError) as exc:
    st.error(f"操作未完成（{type(exc).__name__}）。請核對欄位、檔案格式與任務狀態。")
