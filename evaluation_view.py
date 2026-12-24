"""Streamlit evaluation and on-demand local difference inspection."""
from hashlib import sha256
from itertools import islice
from uuid import uuid4
import json
import streamlit as st

from evaluation import CATEGORIES, comparisons, evaluate_snapshot
from evaluation_export import export_differences
from result_view import details


def percent(value):
    return "—" if value is None else f"{value:.2%}"


def bounds(ci):
    return "—" if ci is None else f"{ci[0]:.2%} – {ci[1]:.2%}"


def show_evaluation(report):
    meta = report["snapshot"]
    overall = report["overall"]
    st.caption(f"快照時間（UTC） {meta['snapshot_at']} · {report['reports']:,} 份報告 · "
               f"{report['gold_rows']:,} 筆標準答案")
    if meta["incomplete"]:
        st.warning("任務尚未完成，指標只反映本次快照，未提交的答案列計為缺失。")
    if report["missing_rows"] == report["gold_rows"]:
        st.error("未配對到任何標準答案。請核對任務、報告與病徵 ID。")
        return
    elif report["missing_rows"] or report["extra_rows"]:
        st.warning(f"有 {report['missing_rows']:,} 筆答案缺少對應結果，保留在分母。"
                   f"另有 {report['extra_rows']:,} 筆結果沒有標準答案，不計分。")
    if report["partial_gold_reports"]:
        st.warning(f"{report['partial_gold_reports']:,} 份報告只涵蓋本批部分病徵。")
    for col, (name, rate) in zip(st.columns(4), [
            ("欄位正確率", overall["accuracy"]), ("Micro F1", report["micro_f1"]),
            ("Macro F1", report["macro_f1"]), ("報告全對率", report["exact_match"])]):
        col.metric(name, percent(rate))
    st.caption(f"報告全對 {report['exact_reports']:,} / {report['reports']:,} 份，僅比對提供的答案。"
               f"95% Wilson 信賴區間 {bounds(report['exact_match_ci95'])}。"
               f"Macro F1 納入 {report['macro_findings']} / {len(report['findings'])} 項病徵。")
    rows = [("整體", overall), *report["findings"].items()]
    st.dataframe([{"病徵": name, "答案數": m["n"], "正確率": percent(m["accuracy"]),
                   "Precision": percent(m["precision"]), "Recall": percent(m["recall"]),
                   "Specificity": percent(m["specificity"]), "F1": percent(m["f1"]),
                   "不確定召回率": percent(m["uncertainty_recall"]),
                   **{k: m[k] for k in ("TP", "FP", "TN", "FN")}} for name, m in rows], hide_index=True)
    st.caption("TP、FP、TN、FN 只計明確陽性與陰性的配對。其他狀態仍計入適用的分母。— 表示分母為零。")
    st.subheader("未完成判定與樣本數")
    st.dataframe([{"病徵": name, "陽性答案": m["gold_positive"], "陰性答案": m["gold_negative"],
                   "不確定答案": m["gold_uncertain"], "缺失": m["missing"], "未決": m["unresolved"],
                   "待審（不含重試耗盡）": m["needs_review"], "重試耗盡": m["inference_failed"]}
                  for name, m in rows], hide_index=True)
    with st.expander("各病徵 95% Wilson 信賴區間"):
        st.dataframe([{"病徵": name, **{k: bounds(m[k + "_ci95"]) for k in (
            "accuracy", "precision", "recall", "specificity", "uncertainty_recall")}}
            for name, m in report["findings"].items()], hide_index=True)
    with st.expander("混淆矩陣明細"):
        st.dataframe([{"病徵": name, **cell} for name, m in report["findings"].items()
                      for cell in m["confusion"]], hide_index=True)
    st.download_button("下載評估報表 JSON", json.dumps(report, ensure_ascii=False, indent=2),
                       file_name=f"evaluation-{meta['job_id']}.json", mime="application/json", on_click="ignore")


def evaluation_page(store, job, uploaded):
    st.subheader("標註評估")
    st.caption("使用任務原始 FINAL 結果，不含人工修訂。CSV 必須包含 report_id、finding_id、label。")
    file = st.file_uploader("標準答案 CSV", type=["csv"], key=f"gold-{job}")
    physician = st.checkbox("將預測的 NOT_MENTIONED 視為 NEGATIVE", key=f"mapping-{job}")
    scope = (job, physician, sha256(file.getbuffer()).hexdigest() if file else None)
    state = st.session_state
    if state.get("evaluation-cache", {}).get("scope") != scope:
        state.pop("evaluation-cache", None)
    if st.button("計算指標", disabled=file is None):
        state.pop("evaluation-cache", None)
        snapshot = store.snapshot(job)
        report = uploaded(file, lambda path: evaluate_snapshot(
            store, job, path, physician=physician, snapshot=snapshot))
        state["evaluation-cache"] = dict(scope=scope, report=report, snapshot=snapshot)
    if "evaluation-cache" not in state:
        return
    report = state["evaluation-cache"]["report"]
    show_evaluation(report)
    if report["matched_rows"]:
        show_differences(store, state["evaluation-cache"]["snapshot"], report, file, uploaded)


def show_differences(store, snapshot, report, file, uploaded):
    meta = report["snapshot"]
    st.subheader("差異分析")
    st.dataframe([{"病徵": name, **{title: m["categories"][code] for code, title in CATEGORIES.items()}}
                  for name, m in report["findings"].items()], hide_index=True)
    finding = st.selectbox("差異明細病徵", list(report["findings"]), index=None,
                           placeholder="選擇病徵以查閱明細或建立 Excel", key=f"diff-{meta['snapshot_at']}")
    if not finding:
        return
    counts = report["findings"][finding]["categories"]
    categories = {"全部差異": None, **{v: k for k, v in CATEGORIES.items()}}
    left, right = st.columns([2, 1])
    code = categories[left.selectbox("差異類型", list(categories))]
    total = sum(counts.values()) - counts["MATCH"] if code is None else counts[code]
    st.caption("Excel 包含所選病徵的所有類型與所有頁面。原文只在選取案件後顯示。")
    if st.button("建立差異 Excel 報表"):
        folder = store.root / "exports"
        folder.mkdir(exist_ok=True)
        target = folder / f"{meta['job_id']}-differences-{uuid4().hex}.xlsx"
        uploaded(file, lambda path: export_differences(store, snapshot, report, path, finding, target))
        st.success(f"已寫入 {target}")
    if not total:
        st.info("這個病徵沒有符合條件的欄位。")
        return
    token = f"{meta['snapshot_at']}-{finding}-{code}"
    pages = (total + 24) // 25
    page = right.number_input("明細頁碼", 1, pages, 1, key=f"diff-page-{token}")
    offset = 25 * (page - 1)

    def page_rows(path):
        rows = comparisons(store, snapshot, report, path, finding)
        filtered = (r for r in rows if (r["category"] != "MATCH" if code is None else r["category"] == code))
        return list(islice(filtered, offset, offset + 25))

    rows = uploaded(file, page_rows)
    st.caption(f"第 {page} / {pages} 頁 · 共 {total:,} 筆")
    st.dataframe([{"序號": i, "報告 ID": r["report_id"][:12], "分類": CATEGORIES[r["category"]],
                   "標準答案": r["gold"], "原始標籤": r.get("label") or "—", "計分值": r["scored"],
                   "模型候選": r.get("candidate_label") or "—", "原因": r.get("reason_code") or "—"}
                  for i, r in enumerate(rows, offset + 1)], hide_index=True)
    selection = st.selectbox("查閱差異證據", range(len(rows)), index=None, key=f"diff-case-{token}-{page}",
                             format_func=lambda i: f"{offset+i+1} · {rows[i]['report_id'][:12]} · "
                                                   f"{CATEGORIES[rows[i]['category']]}")
    if selection is not None:
        row = rows[selection]
        st.text(f"標準答案　{row['gold']}　　計分值　{row['scored']}")
        if row["category"] == "MISSING":
            st.info("這筆標準答案在評估快照中沒有對應結果，無可查閱的判定證據。")
        else:
            details(store, meta["job_id"], row)
