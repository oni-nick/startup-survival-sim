"""저장소 루트에서 .venv의 Python으로 -m screening.merge 실행."""

import csv
import json
import random
from collections import Counter
from itertools import combinations
from math import ceil
from pathlib import Path
from statistics import median
from unicodedata import east_asian_width

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "stage1"
YC = ROOT / "data/yc_fall2026_239.jsonl"
PASS, CONDITIONAL, FAIL = "통과", "조건부", "탈락"
SCORES = "S1 S2 S3 S4".split()
FILTERS = "T1 T2 T3 T4".split()
FIELDS = ("id name sector kr_customer kr_version H1 H2 H3 condition verdict S1 S2 S3 S4 "
          "objective_score T1 T2 T3 T4 team_verdict competitors rationale source_urls "
          "variant_of is_variant changed team_memo").split()
SHORTLIST = "rank id name sector objective_score is_variant kr_version".split()
SEED, SAMPLE, CAP, LIMIT = 20261209, 20, 15, 40


def read_inputs():
    source = {str(y["id"]): y for line in YC.read_text(encoding="utf-8").splitlines()
              if (y := json.loads(line))}
    rows = []
    for path in [*sorted((STAGE / "batches").glob("b*.csv")), STAGE / "variants.csv"]:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                parent = row.setdefault("variant_of", "")
                row["sector"] = source[parent or row["id"]]["sector"]
                row["is_variant"] = int(bool(parent))
                row.update({key: int(row[key]) for key in SCORES})
                hard = [row[key] for key in ("H1", "H2", "H3")]
                verdict = FAIL if FAIL in hard else CONDITIONAL if CONDITIONAL in hard else PASS
                if (set(hard) - {FAIL, CONDITIONAL, PASS} or row["verdict"] != verdict
                        or not all(1 <= row[key] <= 5 for key in SCORES)
                        or float(row["objective_score"]) != objective(row)
                        or row["is_variant"] != int(path.name == "variants.csv")):
                    raise ValueError(f"{path.name}: 잘못된 배치 입력 {row['id']}")
                rows.append(row)
    originals = {r["id"] for r in rows if not r["is_variant"]}
    if (originals != set(source) or len({r["id"] for r in rows}) != len(rows)
            or any(r["is_variant"] and r["id"] not in {f"{r['variant_of']}-k1", f"{r['variant_of']}-k2"}
                   for r in rows)):
        raise ValueError("원본 누락, 중복 ID 또는 잘못된 변형 ID")
    return rows


def objective(row):
    return sum(row[key] * weight for key, weight in zip(SCORES, (6, 4, 5, 5), strict=True))


def score_text(row):
    return "".join(str(row[key]) for key in SCORES)


def apply_filters(row, judgments, memos):
    presale, regulated, offline, build = [group.get(row["id"], "") for group in judgments]
    t1 = row["S4"] >= 4 or (row["S4"] == 3 and bool(presale))
    row.update(dict(zip(FILTERS, (PASS if ok else FAIL for ok in
                                  (t1, not regulated, not offline, not build)), strict=True)))
    row["team_verdict"] = PASS if all(row[key] == PASS for key in FILTERS) else FAIL
    speed = ("배치·재검토 S4 기준 출시 후 3개월 내 결제 가능" if row["S4"] >= 4 else
             presale if t1 else "출시 후 3개월 내 결제 또는 적용 가능한 선판매 경로의 근거 부족")
    channel = ("원격 데모·검색 콘텐츠·셀프 신청 후보" if not offline else "현장 도입 의존")
    buyer = "동일 고객군에 판매하는 국내 기존 소프트웨어·서비스 사업자"
    memo = memos.get(row["id"], {})
    t2_note = regulated or memo.get("T2", "평가 범위에 규제 핵심 업무 및 직접 부담 없음")
    t3_note = offline or memo.get("T3", "판매·온보딩·운영을 원격으로 제공 가능")
    t4_note = build or memo.get("T4", "핵심 제공 기능은 개발자 2인 기준 중앙값 2개월 이내 구축 가능")
    row["team_memo"] = (
        f"추정 · T1 {speed} / T2 {t2_note} / T3 {t3_note} / T4 {t4_note}"
        f" / 콜드 채널 {channel} / 인수 후보군 {buyer}, 개별 기업 미검증"
    )


def shortlist(rows):
    selected, sectors, variants = [], Counter(), set()
    for row in rows:
        parent, sector = row["variant_of"], row["sector"]
        if (row["verdict"] == FAIL or row["team_verdict"] != PASS
                or sectors[sector] >= CAP or (parent and parent in variants)):
            continue
        sectors[sector] += 1
        if parent:
            variants.add(parent)
        selected.append({"rank": len(selected) + 1, **row})
        if len(selected) == LIMIT:
            break
    if len(selected) != LIMIT:
        raise ValueError(f"섹터·변형 한도를 충족하는 후보 부족 ({len(selected)}/{LIMIT})")
    return selected


def review(rows, initial, evidence):
    blind = {key: (score, reason) for key, score, reason in evidence["blind"]}
    specific = {key: (score, reason) for key, score, reason in evidence["reconciled"]}
    sample = random.Random(SEED).sample(rows, SAMPLE)
    if [r["id"] for r in sample] != list(blind):
        raise ValueError("표본이 바뀌어 독립 재채점이 필요하다.")
    entries = []
    for row in sample:
        key = row["id"]
        score, reason = blind[key]
        final, decision = specific.get(key, (score, ""))
        row.update(zip(SCORES, map(int, final), strict=True))
        if initial[key] != final:
            row["rationale"] = (f"W12 수정 근거(추정) — {reason} {decision} "
                                f"/ 배치 기록(수정 전) — {row['rationale']}")
        url = row["source_urls"].split(" | ")[0]
        entries.append(f"| {key} | {initial[key]} | {score} | {final} | {reason} {decision} | [제품 원문]({url}) |")
    before = sum(initial[r["id"]] != blind[r["id"]][0] for r in sample)
    after = sum(score_text(r) != blind[r["id"]][0] for r in sample)
    return before, after, entries


def peer_review(rows, initial, evidence):
    by_id = {r["id"]: r for r in rows}
    notes = dict(evidence["peer_notes"])
    seen, entries = set(), []
    for group in evidence["peer_groups"]:
        for a, b in combinations(group.split(), 2):
            one, two = by_id[a], by_id[b]
            pair = frozenset((a, b))
            if one["sector"] != two["sector"] or pair in seen:
                continue
            seen.add(pair)
            before = (initial[a], initial[b])
            after = (score_text(one), score_text(two))
            marked = [key for i, key in enumerate(SCORES)
                      if max(abs(int(x[i]) - int(y[i])) for x, y in (before, after)) >= 2]
            if marked:
                note = notes[f"{a}/{b}"]
                entries.append(f"| {one['sector']} | {a} {one['name']} / {b} {two['name']} | "
                               f"{', '.join(marked)} | {' / '.join(before)} → {' / '.join(after)} | {note} |")
    return len(seen), entries


def sector_summary(rows, selected):
    for sector in sorted({r["sector"] for r in rows}):
        group = [r for r in rows if r["sector"] == sector]
        points = [r["objective_score"] for r in group]
        hist = [" / ".join(str(Counter(r[key] for r in group)[i]) for i in range(1, 6)) for key in SCORES]
        yield (sector, len(group), min(points), median(points), max(points), *hist,
               sum(r["verdict"] != FAIL and r["team_verdict"] == PASS for r in group),
               sum(r["sector"] == sector and r["rank"] <= 30 for r in selected),
               sum(r["sector"] == sector and r["rank"] > 30 for r in selected))


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_sheet(sheet, headers, body):
    sheet.append(headers)
    for values in body:
        sheet.append(values)
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[1].height = 20
    for cell in sheet[1]:
        cell.font = Font(name="맑은 고딕", size=10, color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="274457")
    for column in sheet.columns:
        field = column[0].value
        width = max(12, len(str(field)) + 3)
        if field in {"kr_customer", "kr_version", "rationale", "source_urls", "team_memo", "competitors", "changed"}:
            width = 52
        elif field in {"name", "condition"}:
            width = 37
        elif "분포" in field:
            width = 20
        sheet.column_dimensions[get_column_letter(column[0].column)].width = width
        for cell in column[1:]:
            cell.font = Font(name="맑은 고딕", size=10)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if cell.data_type == "f":
                cell.data_type = "s"
            if field == "source_urls" and cell.value:
                cell.hyperlink = cell.value.split(" | ")[0]
                cell.font = Font(name="맑은 고딕", size=10, color="165781", underline="single")
            if width >= 37 and cell.value:
                length = sum(2 if east_asian_width(char) in "WF" else 1 for char in str(cell.value))
                dimension = sheet.row_dimensions[cell.row]
                dimension.height = max(dimension.height or 17, 15 * ceil(length / (width - 7)) + 4)


def main():
    rows = read_inputs()
    evidence = json.loads(Path(__file__).with_name("reviews.json").read_text(encoding="utf-8"))
    initial = {r["id"]: score_text(r) for r in rows}
    before, after, audit = review(rows, initial, evidence)
    if after / SAMPLE > 0.15:
        raise ValueError("보정 후 표본 불일치율이 15%를 초과했다.")
    judgments = [{key: reason for ids, reason in evidence[group] for key in ids.split()}
                 for group in ("presale", "regulated", "offline", "build")]
    memos = {}
    for criterion, ids, reason in evidence["filter_memos"]:
        for key in ids.split():
            memos.setdefault(key, {})[criterion] = reason
    if any(group.keys() - initial.keys() for group in [*judgments, memos]):
        raise ValueError("팀 조건 판정표에 유효하지 않은 ID가 있다.")
    for row in rows:
        row["objective_score"] = objective(row)
        apply_filters(row, judgments, memos)
    rows.sort(key=lambda r: (-r["objective_score"], int(r["variant_of"] or r["id"]), r["id"]))
    chosen = shortlist(rows)
    summary = list(sector_summary(rows, chosen))
    total_pairs, peers = peer_review(rows, initial, evidence)
    headers = ("섹터", "행 수", "최저", "중앙값", "최고",
               *(f"{key} 분포" for key in SCORES), "자격 충족", "본후보", "예비")
    changed = sum(initial[r["id"]] != score_text(r) for r in rows)
    md = [
        "# 1단계 채점 일관성", "",
        "채점·필터·선정 기준은 [실행 계획 1-2~1-4](../plan/execution_plan.md), 원본 섹터와 제품 범위는 "
        "[YC 사본](../data/yc_fall2026_239.jsonl), 기존 점수는 [배치](batches/) 및 [변형](variants.csv)을 따랐다.",
        "시장 규모, 경쟁 강도, 단가와 도입 시점에 새로 적용한 가정은 추정이며, 행별 최초 출처 URL은 [전체 선별표](screening.csv)에 남겼다.", "",
        f"기존 점수를 가린 상태에서 배치 파일명·행 순서 뒤에 변형을 붙인 모집단에서 시드 `{SEED}`로 {SAMPLE}행을 뽑았다.",
        "YC의 설명·예시와 한국 고객 및 한국화 범위를 읽고 각 항목을 재채점했다. S1~S4 중 하나라도 다르면 해당 행을 불일치로 집계했다.",
        f"**최초 독립 재채점 불일치 {before}/{SAMPLE} ({before / SAMPLE:.0%}).** "
        f"{changed}행을 수정한 뒤 같은 독립 점수와 최종표를 대조한 불일치는 **{after}/{SAMPLE} ({after / SAMPLE:.0%})**다.",
        "보정 후 수치는 같은 표본에 대한 사후 대조다. 최초 독립 측정치는 위에 별도로 남겼다.", "",
        "## 독립 재채점 및 수정 결과", "",
        "| ID | 배치 S1~S4 | 독립 S1~S4 | 최종 S1~S4 | 재채점 및 조정 근거 (추정) | 출처 |",
        "| --- | --- | --- | --- | --- | --- |", *audit, "", "## 섹터별 분포", "",
        "객관 점수는 가중합 환산 점수다. S1~S4 분포는 1~5점 순서의 행 수이며, 행 수 출처는 [전체 선별표](screening.csv)다.",
        "변형은 원본의 YC 섹터를 사용했다. 동점은 원본 숫자 ID가 빠른 순서, 같은 원본 내 원본 우선이다. "
        "섹터 상한은 예비를 포함해 적용했다. 본후보는 1~30위, 예비는 31~40위다. [선정 기준 및 결과](shortlist_pre.csv)", "",
        "| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |",
        *("| " + " | ".join(map(str, record)) + " |" for record in summary), "",
        "## 유사 아이디어 간 점수 차이", "",
        f"구매자·업무가 겹치는 후보군을 중심으로 같은 섹터의 {total_pairs}쌍을 대조했다. "
        f"배치 또는 최종의 S1~S4 중 하나라도 2점 이상 차이 난 {len(peers)}쌍을 검토했다. "
        "수치와 제품 출처 URL은 [전체 선별표](screening.csv)에서 해당 ID로 확인할 수 있다.", "",
        "| 섹터 | 대조한 두 행 | 차이가 난 지표 | 배치 → 최종 | 검토 근거 (추정 포함) |",
        "| --- | --- | --- | --- | --- |", *peers, "",
    ]
    book = Workbook()
    book.active.title = "선별"
    for sheet, fields, body in [(book.active, FIELDS, ([r.get(k, "") for k in FIELDS] for r in rows)),
                                (book.create_sheet("숏리스트"), SHORTLIST, ([r[k] for k in SHORTLIST] for r in chosen)),
                                (book.create_sheet("섹터 요약"), headers, summary)]:
        write_sheet(sheet, fields, body)
    write_csv(STAGE / "screening.csv", FIELDS, rows)
    write_csv(STAGE / "shortlist_pre.csv", SHORTLIST, chosen)
    (STAGE / "consistency.md").write_text("\n".join(md), encoding="utf-8")
    book.save(STAGE / "screening.xlsx")


if __name__ == "__main__":
    main()
