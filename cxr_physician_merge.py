"""Consolidate the two local development review sheets without editing either."""
from pathlib import Path
from tempfile import mkdtemp

from openpyxl import Workbook, load_workbook

from cxr_enhance import BASE
from cxr_induction import sheet


def questions(path):
    book = load_workbook(path, read_only=True)
    try:
        return list(book["醫師待確認"].values)[1:]
    finally:
        book.close()


def merge(first, second):
    if ([r[0].split()[-1] for r in first] !=
            "編碼 心臟大小 胸膜增厚 無異常 不確定語氣 病史與當前 腫塊與結節 乳頭影".split()
            or [r[0] for r in second] != "無異常 胸膜與無異常 肺不張 心臟大小 候選規則".split()):
        raise ValueError("Unexpected review topics or order")
    rows = []
    for i in (3, 2, 1, 7, 0, 4, 5, 6):
        title, evidence, question, lines, opinion = first[i]
        links = {3: 0, 2: 1, 1: 3, 7: 4}
        j = links.get(i)
        source = f"A{i+2}"
        notes = [f"A{i+2} {opinion}"] if opinion else []
        if j is not None:
            source += f" / B{j+2}"
            if second[j][-1]:
                notes.append(f"B{j+2} {second[j][-1]}")
        if i == 3:
            lines = second[0][1] + "、77"
            evidence += " 第 58、81 列均有骨折否定語句，無異常分別為 0、1。"
            question = "第 58、81 列的判定差異依據為何？術後、器材、舊骨折或退化各在何種條件下排除無異常？請對照第 49 列。"
        if i == 2:
            question += " 第 77 列是否維持無異常為 1？"
        rows.append([title.split()[-1], lines, evidence, question, source, "\n".join(notes), None])
    _, lines, question, note = second[2]
    rows.insert(3, ["肺不張", lines, "原標註有氣胸與實變。", question.split("。")[-1], "B4", note, None])
    rows.insert(4, ["胸腔積液", second[4][1].split(" 及 ")[0], "模擬加入此條件後修正 4 筆漏判。",
                    "肋膈角消失能否單獨作為積液依據？請指出例外。", "B6", second[4][-1], None])
    return rows


def run():
    rows = merge(questions(BASE / "induction-7_gh88x8/physician-questions.xlsx"),
                 questions(BASE / "enhance-g_v7ar_0/review.xlsx"))
    book = Workbook()
    book.remove(book.active)
    sheet(book, "醫師待確認", ["議題", "原始 reports 列號", "既有觀察", "請確認判定界線",
          "來源列", "既有意見", "醫師回覆"], [18, 28, 48, 54, 15, 22, 42], rows)
    sheet(book, "說明", ["項目", "說明"], [20, 90], [
        ["填寫", "請在醫師回覆欄填寫原則與例外。列號只對應原醫師檔 reports，不可跨批次使用。"],
        ["來源 A", "physician-questions.xlsx 的醫師待確認工作表"],
        ["來源 B", "review.xlsx 的醫師待確認工作表。B6 分列乳頭影及胸腔積液。"],
        ["限制", "同批 100 份開發集，模擬結果尚未獨立驗證。Other 僅供事後對照。"]])
    dest = Path(mkdtemp(prefix="review-", dir=BASE)) / "questions.xlsx"
    book.save(dest)
    if len(questions(dest)) != len(rows):
        raise ValueError("Incomplete export")
    print(dest)


if __name__ == "__main__":
    run()
