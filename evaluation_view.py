"""Aggregate-only Streamlit presentation of a frozen evaluation."""
import json
import streamlit as st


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
