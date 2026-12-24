"""Read-only explorer for committed clinical labeling results."""
from html import escape

import streamlit as st


def highlight(text, evidence):
    """Merge overlapping half-open spans. Never render report markup."""
    spans = []
    invalid = 0
    for item in evidence or []:
        start, end = (item.get("start"), item.get("end")) if isinstance(item, dict) else (None, None)
        if type(start) is int and type(end) is int and 0 <= start < end <= len(text):
            spans.append((start, end))
        else:
            invalid += 1
    merged = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    parts, cursor = [], 0
    for start, end in merged:
        parts.extend([escape(text[cursor:start]), "<mark>", escape(text[start:end]), "</mark>"])
        cursor = end
    parts.append(escape(text[cursor:]))
    return "".join(parts), invalid


def details(store, job, row):
    original, decision = st.columns([3, 2], border=True)
    with original:
        st.subheader("報告原文")
        text = store.report_text(job, row["report_id"])
        evidence = row["evidence"] or []
        body, invalid = highlight(text, evidence)
        if invalid:
            st.warning(f"有 {invalid} 段證據位置無效，已略過。")
        if not evidence:
            st.caption("此結果沒有原文位置紀錄。")
        st.html(f'<div style="white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.9">{body}</div>')
        if evidence:
            with st.expander("證據位置與來源"):
                st.caption("位置由 0 起算，結束位置不含在引文中。")
                st.dataframe(evidence, hide_index=True)
    with decision:
        st.subheader("判定詳情")
        st.text(f"病徵　{row['finding_id']}")
        st.text(f"最終標籤　{row['label'] or '尚未判定'}")
        st.text(f"模型候選　{row['candidate_label'] or '無紀錄'}")
        if row["reason_code"] == "MODEL_RETRY_EXHAUSTED":
            st.warning("模型重試耗盡，需人工覆核。")
        st.text(f"狀態　{row['decision_status']}\n來源　{row['source']}\n原因　{row['reason_code']}")
        st.text(f"規則版本　{row['rule_version']}\n命中規則　{', '.join(row['rule_ids'] or []) or '無'}"
                f"\n模型版本　{row['model_revision'] or '無紀錄'}")
        with st.expander("完整識別碼與提示版本"):
            st.text(f"任務　{job}\n報告　{row['report_id']}\n提示版本　{row['prompt_version']}")


def explore(store, job):
    left, middle, right = st.columns([3, 1, 1])
    finding = left.text_input("病徵 ID 篩選", key=f"finding-{job}").strip() or None
    size = middle.selectbox("每頁筆數", [25, 50, 100])
    page = right.number_input("頁碼", min_value=1, step=1, key=f"page-{job}-{finding!r}-{size}")
    offset = (page - 1) * size
    rows, counts = store.query(job, finding, size, offset=offset)
    total = sum(c["count"] for c in counts if finding is None or c["finding_id"] == finding)
    if rows:
        pages = (total + size - 1) // size
        st.caption(f"第 {page} / {pages} 頁 · 第 {offset+1}–{offset+len(rows)} 筆，共 {total:,} 筆標註")
        entries = {}
        table = []
        for i, row in enumerate(rows, offset + 1):
            short = row["report_id"][:12]
            key = (row["report_id"], row["finding_id"])
            entries[key] = (f"{i} · {short} · {row['finding_id']} · {row['decision_status']}", row)
            table.append({"序號": i, "報告 ID": short, "病徵": row["finding_id"],
                          "最終標籤": row["label"], "模型候選": row["candidate_label"],
                          "狀態": row["decision_status"], "來源": row["source"], "原因": row["reason_code"]})
        st.dataframe(table, hide_index=True)
        selected = st.selectbox("查看報告與證據", list(entries), index=None,
                                placeholder="選取本頁的一筆標註", format_func=lambda k: entries[k][0],
                                key=f"detail-{job}-{finding!r}-{size}-{page}")
        if selected in entries:
            details(store, job, entries[selected][1])
    elif total:
        st.info(f"頁碼超出範圍，請輸入 1 至 {(total + size - 1) // size}。")
    else:
        st.info("目前沒有符合條件的已提交標註。")
    with st.expander("全任務病徵標籤分布"):
        st.dataframe(counts)
    st.caption("匯出涵蓋符合病徵篩選的所有頁面，以建立快照當下的已提交結果為準。")
    return finding
