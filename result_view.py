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
        if "review_version" in row:
            st.text(f"原始標籤　{row['label'] or '尚未判定'}")
        else:
            st.text(f"最終標籤　{row['label'] or '尚未判定'}")
        st.text(f"模型候選　{row['candidate_label'] or '無紀錄'}")
        if row["reason_code"] == "MODEL_RETRY_EXHAUSTED" and not row.get("review_version"):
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


REVIEW_STATUSES = {"全部待審與未決": None, "待審": "NEEDS_REVIEW", "未決": "UNRESOLVED"}
REVIEW_REASONS = {
    "全部原因": None, "推論失敗（重試耗盡）": "MODEL_RETRY_EXHAUSTED",
    "規則衝突": "RULE_CONFLICT", "模型候選待確認": "MODEL_SEMANTIC_REVIEW",
    "超出模型上下文": "CONTEXT_LIMIT", "缺少可靠規則": "NO_RELIABLE_RULE",
    "上游判定未完成": "UPSTREAM_NOT_RESOLVED",
}


def submit_review(store, key, version, token, candidate):
    """Bind the submission to the displayed result, even if the queue has moved."""
    state = st.session_state
    choice = state[token + "-choice"]
    reviewer = state[token + "-reviewer"]
    rationale = state[token + "-reason"]
    if not choice or not reviewer.strip() or not rationale.strip():
        state["review-message"] = ("error", "請選擇判定並填寫覆核人員及理由。")
        return
    accept = choice == "接受模型候選"
    try:
        saved = store.save_review(*key, expected_version=version, reviewer=reviewer,
                                  rationale=rationale, action="accept" if accept else "manual",
                                  label=None if accept else choice)
    except ValueError as exc:
        message = ("此欄位已有新版本，未儲存本次修改。請到已覆核清單查看最新紀錄。"
                   if str(exc) == "STALE_REVIEW" else "未儲存。請核對原始結果及規則包。")
        state["review-message"] = ("error", message)
        return
    state["review-message"] = ("success", f"已儲存 {key[1][:12]} · {key[2]} · 第 {saved} 版"
                               f"（{candidate if accept else choice}）")
    if not version:
        state["review-index"] = 0


def review_form(store, job, row):
    key = (job, row["report_id"], row["finding_id"])
    version = row["review_version"]
    history = store.review_history(*key)
    if len(history) != version:
        st.warning("覆核紀錄已更新，請重新整理。")
        return
    if history:
        st.subheader("覆核歷程")
        st.text(f"目前覆核標籤　{history[-1]['label']} · 第 {version} 版")
        st.dataframe([{"版本": h["version"], "時間（UTC）": h["created"], "覆核人員": h["reviewer"],
                       "方式": "接受候選" if h["action"] == "accept" else "人工判定",
                       "前值": h["previous_label"], "覆核標籤": h["label"], "理由": h["rationale"]}
                      for h in reversed(history)], hide_index=True)
    token = f"edit-{job}-{key[1]}-{key[2]}-{version}"
    labels = list(store.review_labels(job, key[2]))
    candidate = row["candidate_label"]
    if candidate in labels:
        labels.insert(0, "接受模型候選")
    with st.form(token):
        st.caption("新增覆核紀錄 · 原始結果會保留。請使用覆核人員代號，理由請勿填入個資。")
        left, right = st.columns(2)
        left.selectbox("覆核判定", labels, index=None, key=token + "-choice",
                       format_func=lambda value: f"接受模型候選（{candidate}）" if value == "接受模型候選" else value)
        right.text_input("覆核人員代號", key=token + "-reviewer")
        st.text_area("覆核理由", key=token + "-reason")
        st.form_submit_button("儲存覆核", type="primary", on_click=submit_review,
                              args=(store, key, version, token, candidate))


def review_queue(store, job):
    st.subheader("人工覆核")
    message = st.session_state.pop("review-message", None)
    if message:
        (st.success if message[0] == "success" else st.error)(message[1])
    reviewed = st.radio("覆核進度", ["尚未覆核", "已覆核"], horizontal=True) == "已覆核"
    st.caption("依原始判定狀態與原因篩選。覆核紀錄獨立保存，可在「結果與匯出」建立覆核 Excel 報表。")
    state_col, reason_col, finding_col = st.columns(3)
    status = REVIEW_STATUSES[state_col.selectbox("判定狀態", list(REVIEW_STATUSES))]
    reason = REVIEW_REASONS[reason_col.selectbox("覆核原因", list(REVIEW_REASONS))]
    finding = finding_col.text_input("病徵 ID 篩選", key="review-finding").strip() or None
    scope = (job, status, reason, finding, reviewed)
    if st.session_state.get("review-scope") != scope:
        st.session_state["review-scope"] = scope
        st.session_state["review-index"] = 0
    index = st.session_state["review-index"]
    result = store.review_item(job, finding=finding, status=status, reason=reason, offset=index, reviewed=reviewed)
    total = result["fields"]
    prefix = "原" if reviewed else ""
    for col, (title, key) in zip(st.columns(4), [
            ("符合報告", "reports"), ("待審欄位", "pending"),
            ("其中重試耗盡", "exhausted"), ("未決欄位", "unresolved")]):
        col.metric(prefix + title if key in ("pending", "unresolved") else title, f"{result[key]:,}")
    if result["job_status"] in ("PENDING", "RUNNING"):
        st.caption("任務尚在進行，新增提交可能改變順序。請以報告 ID 和病徵核對案件。")
    if not total:
        st.info("沒有符合條件的已提交欄位。請檢查判定狀態與覆核原因是否相符。")
        return

    def move(target):
        st.session_state["review-index"] = target

    if not result["row"]:
        st.button("回到第一筆", on_click=move, args=(0,))
        return
    row = result["row"]
    prev, position, following = st.columns([1, 4, 1])
    prev.button("上一筆", disabled=index == 0, on_click=move, args=(index - 1,), width="stretch")
    following.button("下一筆", disabled=index + 1 >= total, on_click=move, args=(index + 1,), width="stretch")
    position.text(f"第 {index+1:,} / {total:,} 欄 · 報告 {row['report_id'][:12]} · {row['finding_id']}")
    details(store, job, row)
    review_form(store, job, row)
