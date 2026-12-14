"""Small, dependency-free SpreadsheetML snapshot exporter (no formulas/macros)."""

import io
import re
import unicodedata
from datetime import datetime
from math import ceil
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
KEYS = [
    "deferrals",
    "deferralsApproved",
    "retakes",
    "pendingReview",
    "rejected",
    "retakesEnrolled",
    "archived",
    "passed",
    "passRate",
    "averageScore",
]
HEADERS = [
    "范围",
    "分组",
    "缓考申请数",
    "缓考通过数",
    "重修申请数",
    "待审核数",
    "驳回数",
    "已选课数",
    "归档数",
    "归档及格数",
    "归档通过率（分母=归档数）",
    "归档均分",
]


def xml(root):
    return tostring(root, encoding="utf-8", xml_declaration=True)


def clean(value):
    # XML 1.0 disallows controls and surrogates. Keep strings as literal cells.
    return re.sub(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", str(value))[
        :32767
    ]


def cell(row, index, value, style=0):
    column = ""
    number = index
    while number:
        number, digit = divmod(number - 1, 26)
        column = chr(65 + digit) + column
    node = SubElement(row, "c", r=f"{column}{row.attrib['r']}", s=str(style))
    if value is None:
        return
    if isinstance(value, (int, float)):
        SubElement(node, "v").text = str(value)
    else:
        node.set("t", "inlineStr")
        text = SubElement(
            SubElement(node, "is"), "t", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"}
        )
        text.text = clean(value.isoformat() if isinstance(value, datetime) else value)


def sheet(widths, frozen):
    root = Element("worksheet", xmlns=MAIN)
    SubElement(SubElement(root, "sheetPr"), "pageSetUpPr", fitToPage="1")
    views = SubElement(root, "sheetViews")
    view = SubElement(views, "sheetView", workbookViewId="0", showGridLines="0")
    SubElement(
        view,
        "pane",
        ySplit=str(frozen),
        topLeftCell=f"A{frozen + 1}",
        activePane="bottomLeft",
        state="frozen",
    )
    SubElement(root, "sheetFormatPr", defaultRowHeight="23")
    cols = SubElement(root, "cols")
    for i, width in enumerate(widths, 1):
        SubElement(cols, "col", min=str(i), max=str(i), width=str(width), customWidth="1")
    return root, SubElement(root, "sheetData")


def add_row(data, number, values, styles=None, height=25, widths=None):
    if widths:
        for value, width in zip(values, widths):
            if value is None:
                continue
            lines = sum(
                max(
                    1,
                    ceil(
                        sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
                        / max(1, width - 2)
                    ),
                )
                for text in clean(value).splitlines()
            )
            height = min(409, max(height, lines * 16 + 8))
    row = SubElement(data, "row", r=str(number), ht=str(height), customHeight="1")
    for index, value in enumerate(values, 1):
        cell(row, index, value, styles[index - 1] if styles else 0)


def styles():
    root = Element("styleSheet", xmlns=MAIN)
    formats = SubElement(root, "numFmts", count="1")
    SubElement(formats, "numFmt", numFmtId="164", formatCode="0.00%")
    fonts = SubElement(root, "fonts", count="3")
    for size, color, bold in [
        (11, "FF243F35", False),
        (20, "FF285C49", True),
        (11, "FFFFFFFF", True),
    ]:
        font = SubElement(fonts, "font")
        SubElement(font, "sz", val=str(size))
        SubElement(font, "color", rgb=color)
        SubElement(font, "name", val="Calibri")
        if bold:
            SubElement(font, "b")
    fills = SubElement(root, "fills", count="3")
    for pattern in ("none", "gray125", "solid"):
        node = SubElement(SubElement(fills, "fill"), "patternFill", patternType=pattern)
        if pattern == "solid":
            SubElement(node, "fgColor", rgb="FF285C49")
            SubElement(node, "bgColor", indexed="64")
    borders = SubElement(root, "borders", count="1")
    border = SubElement(borders, "border")
    for side in ("left", "right", "top", "bottom", "diagonal"):
        SubElement(border, side)
    base = SubElement(root, "cellStyleXfs", count="1")
    SubElement(base, "xf", numFmtId="0", fontId="0", fillId="0", borderId="0")
    formats = SubElement(root, "cellXfs", count="6")
    for font, fill, number in [(0, 0, 0), (1, 0, 0), (2, 2, 0), (0, 0, 1), (0, 0, 2), (0, 0, 164)]:
        node = SubElement(
            formats,
            "xf",
            numFmtId=str(number),
            fontId=str(font),
            fillId=str(fill),
            borderId="0",
            xfId="0",
            applyAlignment="1",
            applyNumberFormat="1",
            applyFont="1",
            applyFill="1",
        )
        SubElement(node, "alignment", vertical="center", wrapText="1")
    named = SubElement(root, "cellStyles", count="1")
    SubElement(named, "cellStyle", name="Normal", xfId="0", builtinId="0")
    return xml(root)


def export_xlsx(data):
    widths = [26, 38, *([14] * 8), 24, 16]
    summary, rows = sheet(widths, 4)
    add_row(rows, 1, ["缓考与重修 · 学情统计"], [1], 38)
    add_row(
        rows,
        2,
        [f"范围：{data['scope']}　生成时间（UTC）：{data['generatedAt'].isoformat()}　静态快照"],
        height=32,
    )
    add_row(rows, 4, HEADERS, [2] * 12, 42)
    metrics = [{"label": "合计", **data["total"]}, *data["groups"]]
    for number, item in enumerate(metrics, 5):
        values = [
            data["scope"],
            item["label"],
            *[item[k] / 100 if k == "passRate" and item[k] is not None else item[k] for k in KEYS],
        ]
        add_row(rows, number, values, [0, 0, *([3] * 8), 5, 4], 32, widths=widths)
    last = 4 + len(metrics)
    add_row(rows, last + 3, ["归档成绩段（分）", "归档记录数"], [2, 2], 32)
    for number, band in enumerate(data["scoreBands"], last + 4):
        add_row(rows, number, [band["label"], band["count"]], [0, 3])
    SubElement(summary, "autoFilter", ref=f"A4:L{last}")
    merges = SubElement(summary, "mergeCells", count="2")
    SubElement(merges, "mergeCell", ref="A1:L1")
    SubElement(merges, "mergeCell", ref="A2:L2")
    SubElement(
        summary,
        "pageMargins",
        left="0.25",
        right="0.25",
        top="0.5",
        bottom="0.5",
        header="0.2",
        footer="0.2",
    )
    SubElement(
        summary,
        "pageSetup",
        orientation="landscape",
        paperSize="9",
        fitToWidth="1",
        fitToHeight="0",
    )
    basis, rows = sheet([32, 112], 2)
    add_row(rows, 1, ["筛选与统计口径"], [1], 38)
    add_row(rows, 2, ["项目", "内容"], [2, 2], 30)
    values = [
        ("数据来源", "本系统申请记录及已归档重修成绩；演示数据不代表学校正式数据。"),
        ("查询范围", data["scope"]),
        ("生成时间（UTC）", data["generatedAt"]),
        ("分组维度", {"department": "院系", "course": "课程", "term": "学期"}[data["dimension"]]),
    ]
    labels = {
        "departmentId": "院系ID",
        "courseId": "课程ID",
        "term": "学期",
        "createdFrom": "申请提交起点（含）",
        "createdTo": "申请提交终点（不含）",
    }
    values += [(labels[k], v if v is not None else "未限定") for k, v in data["filters"].items()]
    values += [(f"口径 {i}", text) for i, text in enumerate(data["basis"], 1)]
    values += [
        (
            "数值说明",
            "仅已归档成绩作为均分及通过率分母，空样本留空；0分有效。单元格为导出时静态数值，不会随系统自动刷新。",
        ),
        ("刷新说明", "导出沿用页面已加载筛选并重新查询；若期间业务变化，应刷新页面后核对。"),
        ("统计简报（本地模板）", data["summary"]),
    ]
    for number, item in enumerate(values, 3):
        add_row(rows, number, item, height=46, widths=[32, 112])
    return pack_workbook([("统计汇总", summary), ("筛选与口径", basis)])


def pack_workbook(worksheets):
    workbook = Element("workbook", {"xmlns": MAIN, "xmlns:r": REL})
    sheets = SubElement(workbook, "sheets")
    relationships = Element("Relationships", xmlns=PACKAGE)
    content = Element("Types", xmlns="http://schemas.openxmlformats.org/package/2006/content-types")
    SubElement(
        content,
        "Default",
        Extension="rels",
        ContentType="application/vnd.openxmlformats-package.relationships+xml",
    )
    SubElement(content, "Default", Extension="xml", ContentType="application/xml")
    parts = {"/xl/workbook.xml": "sheet.main", "/xl/styles.xml": "styles"}
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for i, (name, root) in enumerate(worksheets, 1):
            SubElement(sheets, "sheet", name=name, sheetId=str(i), **{"r:id": f"rId{i}"})
            SubElement(
                relationships,
                "Relationship",
                Id=f"rId{i}",
                Type=REL + "/worksheet",
                Target=f"worksheets/sheet{i}.xml",
            )
            parts[f"/xl/worksheets/sheet{i}.xml"] = "worksheet"
            archive.writestr(f"xl/worksheets/sheet{i}.xml", xml(root))
        SubElement(
            relationships, "Relationship", Id="styles", Type=REL + "/styles", Target="styles.xml"
        )
        for path, kind in parts.items():
            SubElement(
                content,
                "Override",
                PartName=path,
                ContentType=f"application/vnd.openxmlformats-officedocument.spreadsheetml.{kind}+xml",
            )
        root_relationship = Element("Relationships", xmlns=PACKAGE)
        SubElement(
            root_relationship,
            "Relationship",
            Id="rId1",
            Type=REL + "/officeDocument",
            Target="xl/workbook.xml",
        )
        for path, value in [
            ("[Content_Types].xml", xml(content)),
            ("_rels/.rels", xml(root_relationship)),
            ("xl/workbook.xml", xml(workbook)),
            ("xl/_rels/workbook.xml.rels", xml(relationships)),
            ("xl/styles.xml", styles()),
        ]:
            archive.writestr(path, value)
    return output.getvalue()


def detail_workbook(data, *, population=False):
    if population:
        title, name = "原修读队列 · 缓考率与重修率", "修读率统计"
        keys = [
            "label",
            "populationUnits",
            "uniqueStudents",
            "deferralUnits",
            "retakeUnits",
            "deferralRate",
            "retakeRate",
        ]
        headers = [
            "分组",
            "修读单元（分母）",
            "去重学生数",
            "缓考通过单元",
            "重修通过单元",
            "缓考率",
            "重修率",
        ]
        widths = [40, 22, 20, 20, 20, 20, 20]
        items = [{"label": "合计", **data["total"]}, *data["groups"]]
    else:
        title, name = "缓考与重修 · 逐人名单", "逐人名单"
        keys = [
            "source",
            "id",
            "status",
            "studentNumber",
            "studentName",
            "department",
            "courseCode",
            "course",
            "originalTerm",
            "term",
            "teacherName",
            "className",
            "enrolledAt",
            "archivedScore",
            "examStartsAt",
            "examRoom",
            "createdAt",
        ]
        headers = [
            "类别",
            "申请ID",
            "状态",
            "学号",
            "姓名",
            "院系",
            "课程代码",
            "课程名称",
            "原修读学期",
            "办理学期",
            "授课教师",
            "重修班级",
            "选课时间（UTC）",
            "已归档分数",
            "缓考开始（UTC）",
            "缓考教室",
            "提交时间（UTC）",
        ]
        widths = [14, 12, 24, 22, 18, 26, 20, 30, 30, 30, 18, 30, 34, 18, 34, 22, 34]
        items = data["items"]
    root, rows = sheet(widths, 4)
    add_row(rows, 1, [title], [1], 38)
    add_row(
        rows,
        2,
        [f"{data['scope']} · {data['generatedAt'].isoformat()} · {len(items)}行 · 静态快照"],
        height=32,
    )
    add_row(rows, 4, headers, [2] * len(headers), 48)
    for n, item in enumerate(items, 5):
        values = [item.get(key) for key in keys]
        formats = [0] * len(keys)
        for i, key in enumerate(keys):
            if key in ("deferralRate", "retakeRate"):
                values[i] = values[i] / 100 if values[i] is not None else None
                formats[i] = 5
            elif key == "archivedScore":
                formats[i] = 4
            elif key.endswith("Units") or key == "uniqueStudents" or key == "id":
                formats[i] = 3
        add_row(rows, n, values, formats, widths=widths)
    end = "G" if population else "Q"
    SubElement(root, "autoFilter", ref=f"A4:{end}{max(4, 4 + len(items))}")
    merges = SubElement(root, "mergeCells", count="2")
    for n in (1, 2):
        SubElement(merges, "mergeCell", ref=f"A{n}:{end}{n}")
    basis, rows = sheet([32, 112], 2)
    add_row(rows, 1, ["筛选与口径"], [1], 38)
    add_row(rows, 2, ["项目", "内容"], [2, 2])
    labels = {
        "departmentId": "院系ID",
        "courseId": "课程ID",
        "term": "办理学期",
        "originalTerm": "原修读学期",
        "source": "类别",
        "status": "状态",
        "classId": "班级ID",
        "className": "班级名称关键词",
        "studentNumber": "学号（精确）",
        "createdFrom": "提交起点（含）",
        "createdTo": "提交终点（不含）",
    }
    entries = [("查询范围", data["scope"]), ("生成时间（UTC）", data["generatedAt"])]
    entries += [(labels[k], v if v is not None else "未限定") for k, v in data["filters"].items()]
    entries += [(f"口径 {i}", v) for i, v in enumerate(data["basis"], 1)]
    if population:
        entries.append(
            (
                "分组维度",
                {"department": "院系", "course": "课程", "term": "原修读学期"}[data["dimension"]],
            )
        )
    for n, entry in enumerate(entries, 3):
        add_row(rows, n, entry, height=40, widths=[32, 112])
    sheets = [(name, root), ("筛选与口径", basis)]
    if population:
        widths = [46, 22, 22, 18, 21]
        flags, flag_rows = sheet(widths, 3)
        rule = data["retakeFlagRule"]
        add_row(flag_rows, 1, ["课程重修率标记"], [1], 38)
        add_row(
            flag_rows,
            2,
            [f"至少 {rule['minimumUnits']} 个修读单元，且重修率达到 {rule['thresholdPercent']}%"],
            height=32,
        )
        add_row(flag_rows, 3, ["课程", "修读单元", "重修通过单元", "重修率", "标记"], [2] * 5, 36)
        flag_names = {"HIGH": "高重修率", "LOW_SAMPLE": "样本不足", "NORMAL": "未达阈值"}
        for index, course in enumerate(data["courseFlags"], 4):
            add_row(
                flag_rows,
                index,
                [
                    course["label"],
                    course["populationUnits"],
                    course["retakeUnits"],
                    course["retakeRate"] / 100,
                    flag_names[course["flag"]],
                ],
                [0, 3, 3, 5, 0],
                widths=widths,
            )
        SubElement(flags, "autoFilter", ref=f"A3:E{3 + len(data['courseFlags'])}")
        flag_merges = SubElement(flags, "mergeCells", count="2")
        for number in (1, 2):
            SubElement(flag_merges, "mergeCell", ref=f"A{number}:E{number}")
        sheets.append(("课程重修率标记", flags))
    return pack_workbook(sheets)
