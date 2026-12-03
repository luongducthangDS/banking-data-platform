"""Build and reconcile the self-contained CreditRisk Power BI project from local Berka files."""
from base64 import b64encode
from hashlib import sha1
from pathlib import Path
import argparse
import csv
import io
import json
import uuid
import zlib

import duckdb

ROOT = Path(__file__).resolve().parent
RAW = ROOT.parents[2] / "data" / "raw"
PROJECT = "CreditRisk"
FACT = "Loans"
MODEL = ROOT / f"{PROJECT}.SemanticModel"
REPORT = ROOT / f"{PROJECT}.Report"
BASE = "https://developer.microsoft.com/json-schemas/fabric"
VERSIONS = {"visual": "2.14.0", "report": "3.4.0", "page": "2.3.1"}

BANDS = [(1, "< 50 nghìn"), (2, "50–<150 nghìn"), (3, "150–<300 nghìn"), (4, "Từ 300 nghìn")]
SIGNALS = [(0, "Không ghi nhận"), (1, "Có lãi phạt")]
STATUSES = [("A", "Đã kết thúc", 0), ("B", "Đã kết thúc", 1),
            ("C", "Còn hiệu lực", 0), ("D", "Còn hiệu lực", 1)]
CHECKS = [
    (1, "Toàn danh mục", 0, "Tất cả", -1, 0),
    (2, "Không ghi nhận lãi phạt", 0, "Tất cả", 0, 0),
    (3, "Có lãi phạt trước cấp", 0, "Tất cả", 1, 0),
    (4, "Đã kết thúc", 0, "Đã kết thúc", -1, 0),
    (5, "Đã kết thúc · có lãi phạt", 0, "Đã kết thúc", 1, 0),
    (6, "Năm 1996 · đã kết thúc", 1996, "Đã kết thúc", -1, 0),
    (7, "Năm 1993 · còn hiệu lực", 1993, "Còn hiệu lực", -1, 0),
    (8, "Từ 300 nghìn CZK", 0, "Tất cả", -1, 4),
    (9, "Còn hiệu lực", 0, "Còn hiệu lực", -1, 0),
    (10, "Còn hiệu lực · có lãi phạt", 0, "Còn hiệu lực", 1, 0),
    (11, "Còn hiệu lực · không lãi phạt", 0, "Còn hiệu lực", 0, 0),
    (12, "Còn hiệu lực · từ 300 nghìn CZK", 0, "Còn hiệu lực", -1, 4),
]

def qa_measure(measure):
    return (
        "VAR CheckYear = SELECTEDVALUE ( 'Đối soát SQL'[CheckYear] )\n"
        "VAR CheckStage = SELECTEDVALUE ( 'Đối soát SQL'[CheckStage] )\n"
        "VAR CheckSignal = SELECTEDVALUE ( 'Đối soát SQL'[CheckSignal] )\n"
        "VAR CheckBand = SELECTEDVALUE ( 'Đối soát SQL'[CheckBand] )\n"
        "RETURN IF ( HASONEVALUE ( 'Đối soát SQL'[Kịch bản] ),\n"
        f"    CALCULATE ( [{measure}],\n"
        "        FILTER ( ALL ( 'Năm cấp vay'[Năm] ), CheckYear = 0 || 'Năm cấp vay'[Năm] = CheckYear ),\n"
        "        FILTER ( ALL ( 'Trạng thái'[Vòng đời] ), CheckStage = \"Tất cả\" || 'Trạng thái'[Vòng đời] = CheckStage ),\n"
        "        FILTER ( ALL ( 'Lãi phạt trước cấp vay'[SignalKey] ), CheckSignal = -1 || 'Lãi phạt trước cấp vay'[SignalKey] = CheckSignal ),\n"
        "        FILTER ( ALL ( 'Quy mô khoản vay'[BandKey] ), CheckBand = 0 || 'Quy mô khoản vay'[BandKey] = CheckBand )\n"
        "    )\n)"
    )

MEASURES = {
    "Số khoản vay": ("COALESCE ( SUM ( Loans[LoanCount] ), 0 )", "#,0"),
    "Tiền gốc cấp vay (CZK)": ("SUM ( Loans[Principal] )", "#,0"),
    "Số khoản có trạng thái xấu": (
        "CALCULATE ( [Số khoản vay], KEEPFILTERS ( 'Trạng thái'[Adverse] = 1 ) ) + 0", "#,0"),
    "Tỷ lệ trạng thái xấu": ("DIVIDE ( [Số khoản có trạng thái xấu], [Số khoản vay] )", "0.0%"),
    "Tỷ lệ đủ mẫu": ("IF ( [Số khoản vay] >= 10, [Tỷ lệ trạng thái xấu] )", "0.0%"),
    "Tỷ lệ cùng bộ lọc": (
        "CALCULATE ( [Tỷ lệ trạng thái xấu], REMOVEFILTERS ( 'Lãi phạt trước cấp vay' ) )", "0.0%"),
    "Chênh lệch so với nền (đpt)": (
        "VAR SegmentRate = [Tỷ lệ đủ mẫu]\n"
        "VAR Baseline = [Tỷ lệ cùng bộ lọc]\n"
        "RETURN IF ( NOT ISBLANK ( SegmentRate ), 100 * ( SegmentRate - Baseline ) )", "+0.0;-0.0;0.0"),
    "Khoản còn hiệu lực": (
        "CALCULATE ( [Số khoản vay], KEEPFILTERS ( 'Trạng thái'[Vòng đời] = \"Còn hiệu lực\" ) )", "#,0"),
    "Khoản có nợ (D)": (
        "CALCULATE ( [Số khoản vay], KEEPFILTERS ( 'Trạng thái'[StatusKey] = \"D\" ) )", "#,0"),
    "Tỷ lệ có nợ đủ mẫu": (
        "IF ( [Khoản còn hiệu lực] >= 10, DIVIDE ( [Khoản có nợ (D)], [Khoản còn hiệu lực] ) )", "0.0%"),
    "Tiền gốc khoản D (CZK)": (
        "CALCULATE ( [Tiền gốc cấp vay (CZK)], KEEPFILTERS ( 'Trạng thái'[StatusKey] = \"D\" ) ) + 0", "#,0"),
    "Khoản vay DAX": (qa_measure("Số khoản vay"), "#,0"),
    "Trạng thái xấu DAX": (qa_measure("Số khoản có trạng thái xấu"), "#,0"),
    "Tỷ lệ hiện DAX": (qa_measure("Tỷ lệ đủ mẫu"), "0.0%"),
    "Kết quả QA": (
        "VAR Expected = SELECTEDVALUE ( 'Đối soát SQL'[Tỷ lệ hiện SQL] )\n"
        "VAR Actual = [Tỷ lệ hiện DAX]\n"
        "VAR RateMatches = IF ( ISBLANK ( Expected ), ISBLANK ( Actual ),\n"
        "    NOT ISBLANK ( Actual ) && ABS ( Actual - Expected ) < 0.0000001 )\n"
        "RETURN IF ( HASONEVALUE ( 'Đối soát SQL'[Kịch bản] ), IF (\n"
        "    [Khoản vay DAX] = SELECTEDVALUE ( 'Đối soát SQL'[Khoản vay SQL] ) &&\n"
        "    [Trạng thái xấu DAX] = SELECTEDVALUE ( 'Đối soát SQL'[Trạng thái xấu SQL] ) && RateMatches,\n"
        '    "Khớp", "Lệch" ) )', None),
}

def table(name, columns, rows):
    return name, {"columns": columns, "rows": rows}

def check_cases(db):
    db.execute("create table Cases (CaseKey int, Scenario varchar, CheckYear int, CheckStage varchar, CheckSignal int, CheckBand int)")
    db.executemany("insert into Cases values (?, ?, ?, ?, ?, ?)", CHECKS)
    return db.sql("""
        select c.CaseKey, c.Scenario, c.CheckYear, c.CheckStage, c.CheckSignal, c.CheckBand,
               count(r.LoanKey) as Loans,
               count(r.LoanKey) filter (where r.StatusKey in ('B','D')) as Adverse,
               case when count(r.LoanKey) >= 10 then Adverse::double / Loans end as VisibleRate
        from Cases c
        left join Risk r
          on (c.CheckYear = 0 or c.CheckYear = r.GrantYear)
         and (c.CheckStage = 'Tất cả' or
              c.CheckStage = case when r.StatusKey in ('A','B') then 'Đã kết thúc' else 'Còn hiệu lực' end)
         and (c.CheckSignal = -1 or c.CheckSignal = r.SignalKey)
         and (c.CheckBand = 0 or c.CheckBand = r.BandKey)
        group by c.CaseKey, c.Scenario, c.CheckYear, c.CheckStage, c.CheckSignal, c.CheckBand
        order by c.CaseKey
    """).fetchall()

def snapshot(raw_dir=RAW):
    with duckdb.connect() as db:
        for view, source in [("loans", "loan.asc"), ("transactions", "trans.asc")]:
            db.read_csv(str(raw_dir / source), delimiter=";", header=True, all_varchar=True).create_view(view)
        row_count = db.sql("select count(*) from transactions").fetchall()[0][0]
        assert row_count == 1056320, row_count
        rows = db.sql((ROOT / "extract.sql").read_text(encoding="utf-8")).fetchall()
        db.execute("create table Risk(LoanKey bigint, GrantYear int, BandKey int, SignalKey int, StatusKey varchar, Principal bigint)")
        db.executemany("insert into Risk values (?, ?, ?, ?, ?, ?)", rows)
        report = {}
        for label, fields, where in [
            ("overall", "0 as group_id", ""),
            ("by_signal", "SignalKey as group_id", ""),
            ("completed_by_signal", "SignalKey as group_id", "where StatusKey in ('A','B')"),
            ("by_year", "GrantYear as group_id", ""),
            ("by_band", "BandKey as group_id", ""),
            ("completed_1996_by_signal", "SignalKey as group_id", "where StatusKey in ('A','B') and GrantYear = 1996"),
        ]:
            report[label] = db.sql(f"""
                select {fields}, count(*) as loans,
                    count(*) filter (where StatusKey in ('B','D')) as adverse,
                    sum(Principal)::bigint as principal
                from Risk
                {where}
                group by group_id
                order by group_id
            """).fetchall()
        unique = db.sql("select count(distinct LoanKey) from Risk").fetchall()[0][0]
        cases = check_cases(db)
        review = {}
        for label, grouping in [("overall", "0"), ("by_signal", "SignalKey"), ("by_band", "BandKey")]:
            review[label] = db.sql(f"""
                select {grouping} as group_id, count(*) as active_loans,
                    count(*) filter (where StatusKey = 'D') as in_debt,
                    coalesce(sum(Principal) filter (where StatusKey = 'D'), 0)::bigint as original_principal_d,
                    case when count(*) >= 10 then in_debt::double / active_loans end as visible_rate
                from Risk
                where StatusKey in ('C', 'D')
                group by group_id
                order by group_id
            """).fetchall()
        cohorts = db.sql("""
            select GrantYear, BandKey, SignalKey, StatusKey, count(*) as LoanCount,
                   sum(Principal)::bigint as Principal
            from Risk
            group by GrantYear, BandKey, SignalKey, StatusKey
            order by GrantYear, BandKey, SignalKey, StatusKey
        """).fetchall()
    assert len(rows) == unique == 682
    assert len(cohorts) < len(rows)
    assert sum(cohort[4] for cohort in cohorts) == unique
    assert sum(cohort[5] for cohort in cohorts) == sum(row[5] for row in rows)
    assert report["by_signal"][0][:3] == (0, 653, 50), report["by_signal"]
    assert report["by_signal"][1][:3] == (1, 29, 26), report["by_signal"]
    assert set(r[4] for r in rows) == {"A", "B", "C", "D"}
    result = {}
    for label, groups in report.items():
        baseline = sum(g[2] for g in groups) / sum(g[1] for g in groups)
        result[label] = [
            {"group": index, "loans": count, "adverse": adverse, "principal": principal,
             "rate": round(adverse / count, 6),
             "display_rate": round(adverse / count, 6) if count >= 10 else None,
             "delta_pp": round(100 * (adverse / count - baseline), 6) if count >= 10 else None}
            for index, count, adverse, principal in groups
        ]
    result["qa_cases"] = [
        dict(zip(("id", "scenario", "year", "stage", "signal", "band", "loans", "adverse", "display_rate"), row, strict=True))
        for row in cases
    ]
    result["review_open"] = {
        label: [dict(zip(("group", "active_loans", "in_debt", "original_principal_d", "visible_rate"),
                         row, strict=True)) for row in values]
        for label, values in review.items()
    }
    return result, dict([
        table(FACT, [("GrantYear", "int64"), ("BandKey", "int64"), ("SignalKey", "int64"),
                     ("StatusKey", "string"), ("LoanCount", "int64"), ("Principal", "int64")], cohorts),
        table("Năm cấp vay", [("Năm", "int64")], [(y,) for y in range(1993, 1999)]),
        table("Quy mô khoản vay", [("BandKey", "int64"), ("Nhóm tiền gốc (CZK)", "string")], BANDS),
        table("Lãi phạt trước cấp vay", [("SignalKey", "int64"), ("Tín hiệu", "string")], SIGNALS),
        table("Trạng thái", [("StatusKey", "string"), ("Vòng đời", "string"), ("Adverse", "int64")], STATUSES),
        table("Đối soát SQL", [("CaseKey", "int64"), ("Kịch bản", "string"), ("CheckYear", "int64"),
                             ("CheckStage", "string"), ("CheckSignal", "int64"), ("CheckBand", "int64"),
                             ("Khoản vay SQL", "int64"), ("Trạng thái xấu SQL", "int64"),
                             ("Tỷ lệ hiện SQL", "double")], cases),
    ])

def write(relative, content):
    dest = ROOT / relative
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8", newline="\n")

def write_json(relative, value, schema=None):
    if schema:
        value = {"$schema": f"{BASE}/{schema}/schema.json", **value}
    write(relative, json.dumps(value, ensure_ascii=False, indent=2) + "\n")

def q(name):
    return "'" + name.replace("'", "''") + "'"

def tag(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "berka-credit-risk/" + "/".join(parts)))

def table_definition(name, columns, rows):
    empty = io.StringIO(newline="")
    csv.writer(empty, lineterminator="\n").writerows(rows)
    compressor = zlib.compressobj(wbits=-15)
    packed = b64encode(compressor.compress(empty.getvalue().encode()) + compressor.flush()).decode("ascii")
    names = json.dumps([col for col, _ in columns], ensure_ascii=False)
    m_type = {"int64": "Int64.Type", "double": "type number", "string": "type text"}
    types = ", ".join('{"' + column + '", ' + m_type[dtype] + "}"
                      for column, dtype in columns)
    out = [f"table {q(name)}", f"\tlineageTag: {tag(name)}", ""]
    if name == FACT:
        for measure, (formula, fmt) in MEASURES.items():
            parts = formula.splitlines()
            declaration = f"\tmeasure {q(measure)} ="
            if len(parts) == 1:
                out.append(f"{declaration} {formula}")
            else:
                out.extend([declaration, *("\t\t\t" + part for part in parts)])
            if fmt:
                out.append(f"\t\tformatString: {fmt}")
            out.extend([f"\t\tlineageTag: {tag('measure', measure)}", ""])
    for column, dtype in columns:
        out.extend([f"\tcolumn {q(column)}", f"\t\tdataType: {dtype}"])
        if name == FACT or column in {"BandKey", "SignalKey", "StatusKey", "Adverse", "CaseKey"} or column.startswith("Check"):
            out.append("\t\tisHidden")
        order_column = {"Nhóm tiền gốc (CZK)": "BandKey", "Kịch bản": "CaseKey"}.get(column)
        if order_column:
            out.append(f"\t\tsortByColumn: {q(order_column)}")
        if column == "Tỷ lệ hiện SQL":
            out.append("\t\tformatString: 0.0%")
        out.extend(["\t\tsummarizeBy: none", f"\t\tsourceColumn: {column}",
                    f"\t\tlineageTag: {tag(name, column)}", ""])
    out.extend([f"\tpartition {q(name)} = m", "\t\tmode: import", "\t\tsource =",
                "\t\t\t\tlet",
                f'\t\t\t\t    Blob = Binary.Decompress(Binary.FromText("{packed}", BinaryEncoding.Base64), Compression.Deflate),',
                f"\t\t\t\t    Columns = {names.replace('[', '{').replace(']', '}')},",
                '\t\t\t\t    Rows = Csv.Document(Blob, [Delimiter=",", Columns=Columns, Encoding=65001, QuoteStyle=QuoteStyle.Csv]),',
                '\t\t\t\t    Nulls = Table.ReplaceValue(Rows, "", null, Replacer.ReplaceValue, Columns),',
                f'\t\t\t\t    Typed = Table.TransformColumnTypes(Nulls, {{{types}}}, "en-US")',
                "\t\t\t\tin Typed", "", "\tannotation PBI_ResultType = Table", ""])
    return "\n".join(out)

def model(tables):
    write_json(MODEL / "definition.pbism", {"version": "4.0", "settings": {}}, "item/semanticModel/definitionProperties/1.0.0")
    d = MODEL / "definition"
    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1606\n")
    order = json.dumps(list(tables), ensure_ascii=False)
    header = ("model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
              f"\tsourceQueryCulture: en-US\n\nannotation PBI_QueryOrder = {order}\n\n"
              "annotation __PBI_TimeIntelligenceEnabled = 0\n\n")
    write(d / "model.tmdl", header + "".join(f"ref table {q(t)}\n" for t in tables))
    relationships = [("GrantYear", "Năm cấp vay", "Năm"), ("BandKey", "Quy mô khoản vay", "BandKey"),
                     ("SignalKey", "Lãi phạt trước cấp vay", "SignalKey"), ("StatusKey", "Trạng thái", "StatusKey")]
    write(d / "relationships.tmdl", "\n".join(
        f"relationship {tag('rel', col)}\n\tfromColumn: {FACT}.{col}\n\ttoColumn: {q(dim)}.{q(key)}\n"
        for col, dim, key in relationships))
    for name, spec in tables.items():
        write(d / "tables" / f"{name}.tmdl", table_definition(name, **spec))

def literal(value):
    return {"expr": {"Literal": {"Value": value}}}

def string(value):
    return literal(q(value))

def field(entity, property_name):
    kind = "Measure" if entity == FACT else "Column"
    return {kind: {"Expression": {"SourceRef": {"Entity": entity}}, "Property": property_name}}

def role(*fields, active=False):
    projections = []
    for item in fields:
        attr = next(iter(item.values()))
        entity, name = attr["Expression"]["SourceRef"]["Entity"], attr["Property"]
        projection = {"field": item, "queryRef": f"{entity}.{name}", "nativeQueryRef": name}
        if active:
            projection["active"] = True
        projections.append(projection)
    return {"projections": projections}

def visual(name, kind, box, roles, title=None, sort_by=None, objects=None):
    x, y, width, height = box
    node = {"name": name, "position": {"x": x, "y": y, "width": width, "height": height}}
    query = {"queryState": {key: role(*refs, active=key == "Category" or kind == "slicer")
                            for key, refs in roles.items()}}
    if sort_by:
        query["sortDefinition"] = {"sort": [{"field": sort_by, "direction": "Ascending"}]}
    node["visual"] = {"visualType": kind, "query": query, "drillFilterOtherVisuals": True}
    if title:
        node["visual"]["visualContainerObjects"] = {
            "title": [{"properties": {"show": literal("true"), "text": string(title)}}],
            "subTitle": [{"properties": {"show": literal("false")}}],
        }
    if objects:
        node["visual"]["objects"] = objects
    return node

def text_box(name, box, *lines):
    x, y, width, height = box
    paragraphs = []
    for value, size, bold in lines:
        paragraphs.append({"textRuns": [{"value": value, "textStyle": {
            "fontSize": f"{size}pt", "fontWeight": "bold" if bold else "normal", "color": "#17323D",
            "fontFamily": "Segoe UI",
        }}]})
    return {"name": name, "position": {"x": x, "y": y, "width": width, "height": height},
            "visual": {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]}}}

def write_pages(definition, pages):
    page_schema = "item/report/definition/page/2.1.0"
    visual_schema = "item/report/definition/visualContainer/2.13.0"
    d = definition / "pages"
    order = [key for key, _, _ in pages]
    write_json(d / "pages.json", {"pageOrder": order, "activePageName": order[0]},
               "item/report/definition/pagesMetadata/1.1.0")
    for key, title, visuals in pages:
        page = d / key
        visual_names = {node["name"] for node in visuals}
        for old in (page / "visuals").glob("*/visual.json"):
            if old.parent.name not in visual_names and old.resolve().is_relative_to(ROOT):
                old.unlink()
                if not any(old.parent.iterdir()):
                    old.parent.rmdir()
        write_json(page / "page.json", {
            "name": key, "displayName": title, "displayOption": "FitToPage", "height": 760, "width": 1280,
            "objects": {"background": [{"properties": {"color": {"solid": {"color": string("#EEF3F4")}}}}]},
        }, page_schema)
        for index, node in enumerate(visuals):
            node["position"].update({"z": index, "tabOrder": index})
            write_json(page / "visuals" / node["name"] / "visual.json", node, visual_schema)

def report_pages():
    year = field("Năm cấp vay", "Năm")
    lifecycle = field("Trạng thái", "Vòng đời")
    band = field("Quy mô khoản vay", "Nhóm tiền gốc (CZK)")
    signal = field("Lãi phạt trước cấp vay", "Tín hiệu")
    count, adverse, rate, filtered, baseline, delta, principal = (field(FACT, x) for x in [
        "Số khoản vay", "Số khoản có trạng thái xấu", "Tỷ lệ trạng thái xấu",
        "Tỷ lệ đủ mẫu", "Tỷ lệ cùng bộ lọc", "Chênh lệch so với nền (đpt)", "Tiền gốc cấp vay (CZK)"])
    open_count, open_debt, open_rate, open_principal = (field(FACT, name) for name in [
        "Khoản còn hiệu lực", "Khoản có nợ (D)", "Tỷ lệ có nợ đủ mẫu", "Tiền gốc khoản D (CZK)"])
    check = field("Đối soát SQL", "Kịch bản")
    check_columns = [check, field("Đối soát SQL", "Khoản vay SQL"), field(FACT, "Khoản vay DAX"),
                     field("Đối soát SQL", "Trạng thái xấu SQL"), field(FACT, "Trạng thái xấu DAX"),
                     field("Đối soát SQL", "Tỷ lệ hiện SQL"), field(FACT, "Tỷ lệ hiện DAX"), field(FACT, "Kết quả QA")]
    dropdown = {"data": [{"properties": {"mode": string("Dropdown")}}]}
    cards = {"value": [{"properties": {"labelDisplayUnits": literal("1D")}, "selector": {"id": "default"}}]}
    straight = {"lineStyles": [{"properties": {"lineChartType": string("straight")}}]}
    def slicers():
        return [visual(name, "slicer", (x, 112, width, 62), {"Values": [value]}, objects=dropdown)
                for name, x, width, value in [("filter_year", 24, 214, year), ("filter_stage", 254, 214, lifecycle),
                                             ("filter_band", 484, 252, band)]]
    def header(title, subtitle):
        return text_box("header", (24, 18, 1232, 76), (title, 24, True), (subtitle, 11, False))
    def notes(*lines):
        return text_box("notes", (24, 644, 1232, 92), *((line, 11, i == 0) for i, line in enumerate(lines)))
    overview = [
        header("Danh mục khoản vay", "Berka · 1993–1998 · Phân tích danh mục trước khi đi sâu vào tín hiệu."),
        *slicers(),
        visual("kpis", "cardVisual", (24, 188, 1232, 105), {"Data": [count, adverse, rate, principal]}, objects=cards),
        visual("volume_by_year", "clusteredColumnChart", (24, 309, 605, 318),
               {"Category": [year], "Y": [count], "Tooltips": [adverse, rate]}, "Quy mô danh mục theo năm cấp", year),
        visual("risk_by_band", "clusteredColumnChart", (645, 309, 611, 318),
               {"Category": [band], "Y": [filtered], "Tooltips": [count, adverse]}, "Tỷ lệ trạng thái xấu theo tiền gốc", band),
        notes("Đọc cùng số đếm và tỷ lệ.",
              "B: đã kết thúc và chưa trả hết. D: còn hiệu lực và có nợ. Tỷ lệ = số khoản B hoặc D / số khoản trong phạm vi lọc.",
              "Biểu đồ phân nhóm chỉ hiện tỷ lệ khi có ít nhất 10 khoản. Mỗi trang có bộ lọc riêng."),
    ]
    drivers = [
        header("Tín hiệu trước cấp vay", "So sánh các khoản có và không ghi nhận lãi phạt trước ngày cấp."),
        *slicers(),
        visual("signal_rates", "clusteredBarChart", (24, 188, 605, 230),
               {"Category": [signal], "Y": [filtered], "Tooltips": [count, adverse, baseline]}, "Tỷ lệ theo tín hiệu", signal),
        visual("vintage_rates", "lineChart", (645, 188, 611, 230),
               {"Category": [year], "Y": [filtered], "Series": [signal], "Tooltips": [count, adverse]},
               "Tỷ lệ theo năm cấp và tín hiệu", year, straight),
        visual("driver_detail", "tableEx", (24, 434, 1232, 192), {"Values": [signal, count, adverse, filtered, baseline, delta]},
               "Số đếm, tỷ lệ nhóm và chênh lệch so với nền", signal),
        notes("Kiểm tra độ nhạy bằng bộ lọc Vòng đời → Đã kết thúc.",
              "Nền giữ bộ lọc năm, vòng đời và tiền gốc, bỏ chiều lãi phạt. Dưới 10 khoản, tỷ lệ nhóm và chênh lệch để trống.",
              "Kết quả mô tả trên dữ liệu quan sát. Cần so sánh các nhóm cùng thời gian theo dõi trước khi dùng tín hiệu."),
    ]
    review = [
        header("Ưu tiên rà soát", "Khoản vay còn hiệu lực tại thời điểm chốt dữ liệu · Ưu tiên theo số khoản loại D và tiền gốc cấp ban đầu."),
        visual("review_year", "slicer", (24, 112, 214, 62), {"Values": [year]}, objects=dropdown),
        visual("review_band", "slicer", (254, 112, 252, 62), {"Values": [band]}, objects=dropdown),
        visual("review_signal", "slicer", (522, 112, 270, 62), {"Values": [signal]}, objects=dropdown),
        visual("review_kpis", "cardVisual", (24, 188, 1232, 105),
               {"Data": [open_count, open_debt, open_rate, open_principal]}, objects=cards),
        visual("review_amount", "clusteredColumnChart", (24, 309, 466, 318),
               {"Category": [band], "Y": [open_principal], "Tooltips": [open_debt, open_count]},
               "Tiền gốc cấp ban đầu của khoản loại D", band),
        visual("review_queue", "tableEx", (506, 309, 750, 318),
               {"Values": [signal, open_count, open_debt, open_rate, open_principal]},
               "So sánh hai nhóm theo lãi phạt trước cấp", signal),
        notes("Loại D là khoản còn hiệu lực và có nợ tại thời điểm chốt.",
              "Tiền gốc là số tiền cấp ban đầu. Tỷ lệ loại D chỉ hiện khi nhóm có ít nhất 10 khoản còn hiệu lực.",
              "Xem đồng thời số khoản có nợ và tiền gốc để xác định nhóm cần rà, sau đó xác minh ở cấp từng hồ sơ."),
    ]
    quality = [
        header("Đối soát SQL và DAX", "12 trường hợp kiểm tra từ dữ liệu nguồn đến kết quả trên báo cáo."),
        text_box("workflow", (24, 108, 1232, 68), ("Từ giao dịch đến chỉ số", 15, True),
                 ("SQL đọc 1.056.320 giao dịch. Chỉ lấy lãi phạt phát sinh trước ngày cấp và giữ một dòng cho mỗi khoản vay.", 11, False),
                 ("Power Query nạp số liệu đã tổng hợp theo nhóm. Mô hình sao áp bộ lọc. DAX tính lại từng kịch bản.", 11, False)),
        visual("qa_checks", "tableEx", (24, 180, 1232, 455), {"Values": check_columns},
               "Kết quả SQL, kết quả DAX và trạng thái đối soát", check,
               {"total": [{"properties": {"show": literal("false")}}]}),
        notes("Thử ba trường hợp dễ làm sai báo cáo.",
              "Lọc đồng thời năm và vòng đời. Mẫu có 8 khoản phải ẩn tỷ lệ. Mẫu rỗng phải có 0 khoản và tỷ lệ để trống.",
              "Bảng đối soát dùng kịch bản cố định để kiểm tra DAX độc lập với bộ lọc trên các trang phân tích."),
    ]
    return [("credit_risk", "Danh mục", overview), ("risk_drivers", "Tín hiệu trước cấp", drivers),
            ("review_queue", "Ưu tiên rà soát", review),
            ("data_validation", "Đối soát SQL và DAX", quality)]

def report(base_theme_source):
    theme = "CreditRisk.json"
    base_name = base_theme_source.stem
    assert base_name == "Fluent2-CY26SU10", base_name
    resources = REPORT / "StaticResources"
    write(resources / "SharedResources" / "BaseThemes" / f"{base_name}.json", base_theme_source.read_text(encoding="utf-8-sig"))
    write_json(resources / "RegisteredResources" / theme, {
        "name": "Credit risk", "dataColors": ["#236D65", "#A65027", "#346486", "#6656A1"],
        "background": "#FFFFFF", "foreground": "#172A34", "tableAccent": "#236D65",
    })
    write_json(REPORT / "definition.pbir", {"version": "4.0", "datasetReference": {"byPath": {"path": f"../{PROJECT}.SemanticModel"}}},
               "item/report/definitionProperties/2.0.0")
    d = REPORT / "definition"
    write_json(d / "version.json", {"version": "2.0.0"}, "item/report/definition/versionMetadata/1.0.0")
    write_json(d / "report.json", {
        "themeCollection": {
            "baseTheme": {"name": base_name, "reportVersionAtImport": VERSIONS, "type": "SharedResources"},
            "customTheme": {"name": theme, "reportVersionAtImport": VERSIONS, "type": "RegisteredResources"}},
        "resourcePackages": [
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": base_name, "path": f"BaseThemes/{base_name}.json", "type": "BaseTheme"}]},
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": theme, "path": theme, "type": "CustomTheme"}]}],
        "settings": {"useEnhancedTooltips": True, "exportDataMode": "AllowSummarized"}
    }, "item/report/definition/report/3.3.0")
    write_pages(d, report_pages())
    write_json(f"{PROJECT}.pbip", {"version": "1.0", "artifacts": [{"report": {"path": f"{PROJECT}.Report"}}],
                                   "settings": {"enableAutoRecovery": True}}, "pbip/pbipProperties/1.0.0")

def validate(cache):
    from jsonschema import validators
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT7

    def schema_for(uri):
        return json.loads((cache / sha1(uri.encode()).hexdigest()).read_text(encoding="utf-8-sig"))

    registry = Registry(retrieve=lambda uri: Resource.from_contents(schema_for(uri), default_specification=DRAFT7))
    paths = [ROOT / f"{PROJECT}.pbip", MODEL / "definition.pbism", REPORT / "definition.pbir",
             *(REPORT / "definition").rglob("*.json")]
    for path in paths:
        doc = json.loads(path.read_text(encoding="utf-8"))
        schema = schema_for(doc["$schema"])
        validators.validator_for(schema)(schema, registry=registry).validate(doc)
    print(f"{len(paths)} Power BI JSON files passed Microsoft schema validation")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    packaged_theme = REPORT / "StaticResources" / "SharedResources" / "BaseThemes" / "Fluent2-CY26SU10.json"
    parser.add_argument("--base-theme", type=Path, default=packaged_theme,
                        help="Power BI Desktop base theme, defaults to the packaged copy")
    parser.add_argument("--schema-cache", type=Path, help="Optional Microsoft JSON schemas cached by URI SHA-1")
    parser.add_argument("--raw-dir", type=Path, default=RAW, help="Directory containing local Berka source files")
    args = parser.parse_args()
    stats, tables = snapshot(args.raw_dir)
    model(tables)
    report(args.base_theme)
    write_json("validation.json", stats)
    if args.schema_cache:
        validate(args.schema_cache)
    for key in ("overall", "by_signal", "completed_by_signal", "completed_1996_by_signal"):
        print(key, stats[key])

if __name__ == "__main__":
    main()
