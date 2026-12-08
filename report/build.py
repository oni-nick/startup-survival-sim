"""사업 아이디어 결과를 오프라인 HTML로 빌드한다 (`python -m report.build`)."""

from collections import Counter, defaultdict
from html import escape
import csv
import json
import math
from pathlib import Path
import re
from urllib.parse import quote

import numpy as np
import plotly.graph_objects as go
from plotly.io import to_html
import pyarrow.parquet as pq
import yaml


ROOT = Path(__file__).resolve().parents[1]
SNAP = 'stage3/config_snapshot/w39'
RANKING = 'stage4/final_ranking.csv'
SCREENING = 'stage1/screening.csv'
SHORTLIST = 'stage1/shortlist.csv'
SUMMARY = 'stage3/summary.csv'
TOP10 = 'stage3/top10_v1.csv'
PLAN = 'plan/execution_plan.md'
GUIDE = 'stage4/interview_guide.md'
FINAL = 'final_report.md'
ACQUIRERS = 'runs/acquirers.csv'
FAILURES = f'{SNAP}/failure_counts.csv'
SENSITIVITY = f'{SNAP}/sensitivity.csv'
SCENARIO = '100000000_A'
HORIZON = 18
MONTHS = list(range(1, HORIZON + 1))
PALETTE = ('#144e86', '#16715e', '#705096')
NEUTRAL = '#586877'
INK = '#192b3b'
RISK = '#a52b35'
HONESTY = '이 결과는 가정에 따른 비교이며 매출 예측이 아니다. 고객 인터뷰로 확인이 필요하다.'
CP3_SCOPE = ('CP3 보정 실행의 참고 비교 · 시작 잔고 1억 원, 급여 A, 지원금 신청 허용, 단순 규칙. '
             '표지와 최종 순위에는 외부 자금 유입이 없는 CP4 매출 주도 시나리오를 사용했다.')
CAUSES = {
    'weak_demand': '수요 부족', 'churn': '고객 이탈', 'platform_entry': '플랫폼 무료 기능 진입',
    'competitor_price_cut': '경쟁사 가격 인하', 'collection_delay': '대금 회수 지연',
    'regulation': '규제', 'grant_rejected': '지원금 미선정', 'channel_cost': '고객 유입비 상승',
    'team_burnout': '팀 과부하', 'unknown': '미분류',
}
LABELS = ('안 될 때', '보통', '잘될 때')
QUESTIONS = {
    '233': ('최근 목표 납입을 건너뛴 가계부 사용자',
            '무료 양식에서 유료 계획표로 바꾸는 이유와 실제 결제 의사를 확인한다.',
            '단건 매출총이익으로 고객 획득비를 감당할 수 있는지 확인한 뒤 확대를 결정한다.'),
    '185': ('최근 결제 연동을 출시한 개발·검수 담당자와 예산 승인자',
            '무료 테스트 환경이 놓치는 검수 항목과 유료 팩의 구입 절차를 확인한다.',
            '공통 수요가 있는 응답 묶음의 실제 결제, 재사용, 지원 시간을 보고 추가 제작을 결정한다.'),
    '178': ('같은 종류의 문서를 반복 작성하는 실무자와 좌석 구독 승인자',
            '허가된 예시 자료로 초안 작성과 검토 시간이 줄어드는지 확인한다.',
            '검토 시간 절감과 다음 달 실제 갱신을 함께 관측한 뒤 문서 유형 확대를 결정한다.'),
}


def read_text(path):
    file = ROOT / path
    return file.read_text(encoding='utf-8-sig') if file.is_file() else ''


def read_csv(path):
    return list(csv.DictReader(read_text(path).splitlines(keepends=True)))


def read_yaml(path):
    return yaml.safe_load(read_text(path)) or {}


def read_jsonl(path):
    return [json.loads(line) for line in read_text(path).splitlines() if line.strip()]


def num(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def money(value):
    amount = num(value)
    if amount is None:
        return '미확인'
    if abs(amount) >= 100_000_000:
        return f'{amount / 100_000_000:,.2f}억 원'
    return f'{amount / 10_000:,.4f}'.rstrip('0').rstrip('.') + '만 원'


def pct(value):
    return '미확인' if value is None else f'{value * 100:.3g}%'


def odds(value):
    return '미확인' if value is None else f'10번 중 {value * 10:.3g}번({pct(value)})'


def month_label(value):
    return '미관측' if value is None else f'{value:g}개월째'


def source(path, label=None):
    target = path if path.startswith(('https://', 'http://')) else '../' + quote(Path(path).as_posix())
    return f'<a href="{escape(target, quote=True)}">{escape(label or path)}</a>'


def sources(*items):
    links = ' · '.join(source(*item) if isinstance(item, tuple) else source(item) for item in items)
    return f'<p class="source">출처 · {links}</p>' if links else ''


def missing(work, detail=''):
    suffix = f' <span>{escape(detail)}</span>' if detail else ''
    return f'<p class="missing">데이터 없음 (작업 {work} 실패){suffix}</p>'


def table(headers, rows):
    headings = ''.join(f'<th scope="col">{escape(h)}</th>' for h in headers)
    records = ''.join('<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in rows)
    return (f'<div class="table-wrap" tabindex="0" role="region" aria-label="비교표">'
            f'<table><thead><tr>{headings}</tr></thead><tbody>{records}</tbody></table></div>')


def chip(label, color=NEUTRAL):
    return f'<span class="chip" style="--accent:{color}">{escape(label)}</span>'


def mean(values):
    finite = [value for value in values if value is not None]
    return float(np.mean(finite)) if finite else None


def quantiles(values, probabilities=(0.1, 0.5, 0.9)):
    finite = [value for value in values if value is not None]
    return np.quantile(finite, probabilities).tolist() if finite else [None] * len(probabilities)


def range_trace(names, bounds, colors, unit):
    low, middle, high = zip(*bounds, strict=True)
    return go.Scatter(
        y=names, x=middle, mode='markers', marker=dict(color=colors, size=12, symbol='diamond'),
        error_x=dict(type='data', symmetric=False, color=NEUTRAL, thickness=2, width=6,
                     array=[h - m for h, m in zip(high, middle)],
                     arrayminus=[m - l for l, m in zip(low, middle)]),
        customdata=list(zip(low, high)),
        hovertemplate=f'%{{y}}<br>%{{x:,.2f}} {unit}<br>%{{customdata[0]:,.2f}} ~ %{{customdata[1]:,.2f}}<extra></extra>',
    )


def section(anchor, title, content):
    return f'<section id="{anchor}" aria-labelledby="{anchor}-title"><h2 id="{anchor}-title">{title}</h2>{content}</section>'


class Charts:
    def __init__(self):
        self.count = 0

    def render(self, title, figure, *, height=330, x='', y='', caption='', refs=()):
        self.count += 1
        figure.update_layout(
            template='none', autosize=True, height=height, font=dict(family='system-ui, sans-serif', color=INK, size=12),
            paper_bgcolor='#ffffff', plot_bgcolor='#ffffff', colorway=[*PALETTE, NEUTRAL],
            margin=dict(t=16, b=58, l=55, r=20), hoverlabel=dict(bgcolor='#ffffff', font_color=INK),
            legend=dict(orientation='h', x=0, y=-0.27, xanchor='left', yanchor='top'),
            xaxis=dict(title=x, automargin=True, gridcolor='#e5ebef', zerolinecolor='#9baab5'),
            yaxis=dict(title=y, automargin=True, gridcolor='#e5ebef', zerolinecolor='#9baab5'),
        )
        chart = to_html(figure, full_html=False, include_plotlyjs='inline' if self.count == 1 else False,
                        div_id=f'chart-{self.count:02}', config={'responsive': True, 'displayModeBar': False})
        if self.count == 1:
            # 원본 라이브러리의 식별자와 문자열을 보존하면서 HTML 자체에는 비유한 숫자 토큰이 없게 한다.
            start = chart.index('>', chart.index('<script', chart.index('</script>') + len('</script>'))) + 1
            end = chart.index('</script>', start)
            bundle = json.dumps(chart[start:end]).replace('<', '\\u003c')
            bundle = re.sub(r'\bNaN\b', lambda _: r'\u004eaN', bundle)
            loader = ('const library = document.createElement("script");'
                      f'library.text = {bundle}; document.head.append(library);')
            chart = chart[:start] + loader + chart[end:]
        note = f'<p class="chart-note">{escape(caption)}</p>' if caption else ''
        return (f'<figure><h3>{escape(title)}</h3>{note}{chart}'
                f'<figcaption>{sources(*refs)}</figcaption></figure>')


def load_runs(key):
    location = ROOT / 'stage3/runs/calibrated' / key / SCENARIO / 'rule'
    columns = ['month', 'cash', 'grant_income', 'revenue', 'collections', 'operating_profit',
               'failed', 'failure_cause', 'capacity_pressure', 'support_overload', 'purchases', 'events']
    runs = []
    for path in sorted(location.glob('run_*.parquet'), key=lambda p: int(p.stem.split('_')[-1])):
        rows = pq.ParquetFile(path).read(columns=columns).to_pylist()
        if rows and rows[-1]['cash'] is not None:
            runs.append((path, rows))
    return runs


def series(runs, field):
    groups = defaultdict(list)
    for _, log in runs:
        for row in log:
            groups[row['month']].append(num(row[field]))
    return list(zip(*(quantiles(groups[month]) for month in MONTHS), strict=True))


def representative_runs(runs):
    ranked = sorted(runs, key=lambda run: run[1][-1]['cash'])
    targets = quantiles([log[-1]['cash'] for _, log in ranked])
    result = []
    for share, target in zip((0.1, 0.5, 0.9), targets):
        # 동률이면 해당 분위수 순번에 가까운 로그를 사용한다.
        index = min(range(len(ranked)), key=lambda i: (abs(ranked[i][1][-1]['cash'] - target),
                                                       abs(i - share * (len(ranked) - 1))))
        result.append(ranked[index])
    return result


def event_lines(log):
    result = []
    first_receipt = first_customer = pressure = False
    for row in log:
        month = row['month']
        lines = []
        events = row['events']
        if isinstance(events, str):
            events = json.loads(events)
        for event in events or []:
            kind = event['type']
            rival = event.get('competitor', '경쟁사')
            if kind == 'launch':
                lines.append('제품을 출시했다.')
            elif kind == 'price_cut':
                new_price = num(event.get('price_krw'))
                end = f' {money(new_price)}으로 가격을 낮췄다.' if new_price is not None else ' 가격을 낮췄다.'
                lines.append(f'{rival} 측이' + end)
            elif kind == 'platform_free':
                lines.append(f'{rival} 측의 무료 기능에 대응해야 했다.' if 'competitor' in event
                             else '플랫폼의 무료 기능 출시 충격이 반영됐다.')
            elif kind == 'feature_copy_announced':
                lines.append(f'{rival} 측이 유사 기능 출시를 예고했다.')
            elif kind == 'feature_copy':
                lines.append(f'{rival} 측이 유사 기능을 출시했다.')
            elif kind == 'grant_application':
                result_text = '선정됐다' if event.get('selected') else '선정되지 않았다'
                lines.append(f'신청한 지원금에 {result_text}.')
            elif kind == 'grant_received':
                lines.append(f'지원금 {money(event.get("amount"))}이 통장에 들어왔다.')
            elif kind == 'downturn':
                lines.append('경기 둔화 충격이 새 고객 전환에 반영됐다.')
            elif kind == 'channel_cost_shock':
                lines.append('고객을 데려오는 채널의 비용이 올랐다.')
            elif kind == 'channel_block':
                lines.append('고객을 모집하는 채널을 이용하기 어려워졌다.')
            elif kind == 'regulation':
                lines.append(f'규제 변수({event.get("name", "모형 충격")})가 운영에 반영됐다.')
            elif kind == 'pivot':
                lines.append('대상 고객이나 제품 방향을 바꾸는 결정을 기록했다.')
        if row['purchases'] > 0 and not first_customer:
            lines.append(f'첫 구매가 발생했고 이달 신규 구매는 {row["purchases"]:,}건이었다.')
            first_customer = True
        if row['collections'] > 0 and not first_receipt:
            lines.append(f'처음으로 결제 대금 {money(row["collections"])}을 회수했다.')
            first_receipt = True
        now_pressure = row['capacity_pressure'] or row['support_overload'] > 0
        if now_pressure and not pressure:
            lines.append('개발이나 고객지원에 가용 시간을 넘는 일이 생겼다.')
        pressure = now_pressure
        if row['failed']:
            cause = CAUSES.get(row['failure_cause'], '미분류')
            lines.append(f'현금이 {money(row["cash"])}으로 내려가 운영이 끝났다. 모형의 주원인은 {cause}였다.')
        result.extend((month, sentence, row['failed'] and sentence.startswith('현금이 '))
                      for sentence in dict.fromkeys(lines))
    return result


class Report:
    def __init__(self):
        self.charts = Charts()
        self.ranking = sorted(read_csv(RANKING), key=lambda row: num(row['rank']) or math.inf)
        self.top = self.ranking[:3]
        self.colors = {row['id']: color for row, color in zip(self.top, PALETTE)}
        self.shortlist = {row['id']: row for row in read_csv(SHORTLIST)}
        self.screen = read_csv(SCREENING)
        self.original = {row['id']: row for row in self.screen}
        self.cards = {row['id']: read_yaml(self.card_path(row['id'])) for row in self.top}
        self.summary = read_csv(SUMMARY)
        self.acquirers = read_csv(ACQUIRERS)
        self.logs = {row['id']: load_runs(row['id']) for row in self.top}

    @staticmethod
    def card_path(key):
        return f'{SNAP}/ideas_calibrated/{key}.yaml'

    def name(self, key):
        row = self.shortlist.get(key, self.original.get(key, {}))
        return row.get('name', key)

    def overview(self):
        heading = ('최종 순위에는 매출만으로 운영하는 조건을 적용했다. 첫 입금 시점은 입금이 발생한 반복의 '
                   '중앙값이고, 생존 확률은 해당 후보의 전체 반복을 기준으로 한다.')
        if not self.top:
            return missing('W40', '최종 순위표를 찾을 수 없다.')
        cards = []
        for row in self.top:
            key, name = row['id'], row['name']
            card = self.cards[key]
            idea = card.get('korea_version') or self.shortlist.get(key, {}).get('kr_version')
            rate = num(row.get('primary_survival_prob'))
            first = num(row.get('primary_first_revenue_p50'))
            mrr = num(row.get('primary_mrr_18_p50'))
            metrics = (
                ('첫 입금', month_label(first)), ('18개월째 월 반복매출', money(mrr)), ('18개월 생존', odds(rate)),
            )
            values = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in metrics)
            desc = f'<p>{escape(idea)}</p>' if idea else missing('W39', '한국화 제품 설명을 확인할 수 없다.')
            cards.append(f'<article class="idea" style="--accent:{self.colors[key]}">'
                         f'<h3>{escape(row["rank"])}위 · {escape(name)}</h3>{desc}<dl>{values}</dl></article>')
        lead = self.top[0]
        under_three = num(lead.get('primary_paid_by_month3'))
        rates = [num(row.get('primary_survival_prob')) for row in self.ranking]
        outcome = ''
        if rates and all(rate == 0 for rate in rates):
            outcome = f' 시뮬레이션에서 18개월을 버틴 실행은 전체 {len(rates)}개 후보에서 관측되지 않았다.'
        if under_three is not None:
            heading = (f'{lead["name"]}의 3개월 내 첫 입금은 {odds(under_three)}으로 추정됐다.'
                       + outcome + ' ' + heading)
        return (f'<p class="lede">{escape(heading)}</p><div class="idea-grid">{"".join(cards)}</div>'
                + sources((RANKING, '최종 순위와 매출 주도 결과'), (FINAL, 'CP4 결정 근거'),
                          ('sim/team_run.py', '집계 기준')))

    def funnel(self):
        if not self.screen:
            return missing('W12', '전체 선별표를 찾을 수 없다.')
        original = sum(row['is_variant'] == '0' for row in self.screen)
        cleared = sum(row['team_verdict'] == '통과' for row in self.screen)
        finalists = read_csv(TOP10)
        stages = [('원본 아이디어', original), ('한국화 변형 포함', len(self.screen)), ('팀 제약 통과', cleared)]
        notes = []
        if self.shortlist:
            stages.append(('CP1 실행 대상', len(self.shortlist)))
        else:
            notes.append(missing('W19', 'CP1 확정 명단을 찾을 수 없다.'))
        if finalists:
            stages.append(('1차 실행 후 심층 비교', len(finalists)))
        else:
            notes.append(missing('W28', '상위 후보 명단을 찾을 수 없다.'))
        if self.top:
            stages.append(('CP4 최종 후보', len(self.top)))
        else:
            notes.append(missing('W40', 'CP4 최종 순위가 없다.'))
        labels, counts = zip(*stages, strict=True)
        figure = go.Figure(go.Funnel(y=labels, x=counts, textinfo='value', textposition='inside',
                                     marker=dict(color=[NEUTRAL] * len(stages)),
                                     hovertemplate='%{y}<br>%{value:,}개<extra></extra>'))
        flow = self.charts.render(f'한국화 후 {len(self.screen)}개 중 {cleared}개가 팀 제약을 통과했다', figure,
                                  caption='최종 순위는 실행 대상 전체를 재평가했다. CP4의 세 후보는 CP3 상위 명단에 한정되지 않았다.',
                                  refs=(SCREENING, SHORTLIST, TOP10, RANKING))
        filters = [('H1', '시장 규모'), ('H2', '규제'), ('H3', '진입 잠금'), ('T1', '초기 결제'),
                   ('T2', '규제 부담'), ('T3', '원격 판매·운영'), ('T4', '빠른 구축')]
        rejected = [(label, sum(row.get(field) == '탈락' for row in self.screen)) for field, label in filters]
        rejected.sort(key=lambda pair: pair[1])
        label, count = rejected[-1]
        figure = go.Figure(go.Bar(x=[n for _, n in rejected], y=[name for name, _ in rejected],
                                  orientation='h', marker_color=NEUTRAL, text=[n for _, n in rejected],
                                  textposition='auto', hovertemplate='%{y}<br>%{x:,}개<extra></extra>'))
        reasons = self.charts.render(f'{label} 기준에서 탈락 표시가 {count}개로 가장 많았다', figure, x='후보 수',
                                     caption='한 후보의 기준별 미충족은 중복 집계했다. 조건부 판정은 제외했다.',
                                     refs=(SCREENING, PLAN, ('stage1/shortlist.md', '웹 검증과 교체 근거')))
        return ''.join(notes) + flow + reasons

    def comparison(self):
        if not self.top:
            return missing('W40')
        rows, refs = [], []
        for row in self.top:
            key = row['id']
            card = self.cards[key]
            entry = self.original.get(key, {})
            pricing = card.get('pricing', {})
            model = '월 구독' if pricing.get('is_recurring') else '단건'
            price = (f'{model} {money(pricing.get("price_krw_month"))} · 추정' if pricing
                     else '데이터 없음 (작업 W39 실패)')
            peers = []
            for peer in card.get('competitors', []):
                label = peer['name']
                url = peer.get('source_url', '')
                peers.append(source(url, label) if url.startswith('https://') else escape(label))
            buyers = row.get('domestic_acquirers') or '미평가'
            uncertainty = QUESTIONS.get(key, ('', '지불 의사와 고객 확보 비용을 확인한다.', ''))[1]
            receipts = num(row.get('primary_paid_by_month3'))
            first = ('미확인' if receipts is None else '좋음' if receipts >= 0.75
                     else '보통' if receipts >= 0.25 else '주의')
            cash = num(row.get('primary_survival_prob'))
            runway = ('미확인' if cash is None else '좋음' if cash >= 0.75
                      else '보통' if cash >= 0.25 else '주의')
            # CP3의 급여 A에서 절반 이상 생존한 최소 시험 자본을 찾는다.
            tested = [test for test in self.summary if test['id'] == key and test['policy'] == 'rule'
                      and test['salary'] == 'A' and num(test.get('capital_krw')) is not None
                      and num(test.get('survival_prob')) is not None]
            viable = [num(test['capital_krw']) for test in tested if num(test['survival_prob']) >= 0.5]
            if viable:
                cash_needed = f'CP3 시험값 {money(min(viable))}에서 절반 이상 생존'
            elif tested:
                ceiling = max(num(test['capital_krw']) for test in tested)
                cash_needed = f'CP3 {money(ceiling)}까지 시험, 생존율 50% 미달'
            else:
                cash_needed = '데이터 없음 (작업 W39 실패)'
            rows.append((chip(row['name'], self.colors[key]), escape(entry.get('kr_customer') or '미확인'),
                         escape(card.get('korea_version') or entry.get('kr_version') or '미확인'), escape(price),
                         '<br>'.join(peers) or '미평가', escape(cash_needed), escape(buyers), escape(uncertainty),
                         chip(first) + '<br>' + chip(runway, RISK if runway == '주의' else NEUTRAL)))
            if card:
                refs.append((self.card_path(key), f'{row["name"]} 제품·가격·경쟁 가정'))
        return (table(('후보', '고객', '제품', '제안가', '경쟁·대체재', '필요한 돈', '국내 인수 후보', '확인할 가정',
                       '조기 입금 / 현금 생존'), rows)
                + '<p>신호 기준(추정) · 75% 이상은 좋음, 25% 이상 75% 미만은 보통, 25% 미만은 주의다. '
                  '필요 자금은 CP3 급여 A에서 시험한 시작 자본 중 18개월 생존율이 50%에 도달한 값을 표시했다. '
                  'CP4 시작 자본과 비용은 최종 보고서에 따로 기록돼 있다. 인수 후보는 모형에서 평가한 전략 접점이다.</p>'
                + sources(*refs, (RANKING, '확률과 인수 후보'), (SUMMARY, '자본별 CP3 생존율'), (FINAL, '후보별 검증 가정과 CP4 자본')))

    def cash(self):
        parts = ['<p>' + CP3_SCOPE + '</p>']
        for entry in self.top:
            key, name = entry['id'], entry['name']
            runs = self.logs[key]
            if not runs:
                parts.append(missing('W39', f'{name} 월별 현금 원장을 찾을 수 없다.'))
                continue
            low, mid, high = series(runs, 'cash')
            color = self.colors[key]
            fill = 'rgba(' + ','.join(str(int(color[i:i + 2], 16)) for i in (1, 3, 5)) + ',0.16)'
            traces = [go.Scatter(x=MONTHS, y=[v / 10_000 if v is not None else None for v in values],
                                 name=label, mode='lines', fill=area, fillcolor=fill,
                                 line=dict(color=color, width=width), showlegend=width > 0,
                                 hovertemplate=f'%{{x}}개월 · {label} %{{y:,.1f}}만 원<extra></extra>')
                      for values, label, width, area in ((low, '안 될 때', 0, None), (high, '잘될 때', 0, 'tonexty'),
                                                         (mid, '보통', 3, None))]
            observed = [(m, v) for m, v in zip(MONTHS, mid) if v is not None]
            trough, amount = min(observed, key=lambda item: item[1])
            below = next((month for month, value in observed if value < 0), None)
            deposits = Counter(row['month'] for _, log in runs for row in log if row['grant_income'] > 0)
            if deposits:
                x = sorted(deposits)
                traces.append(go.Scatter(x=x, y=[mid[m - 1] / 10_000 for m in x], mode='markers',
                                         name='지원금 입금 월', marker=dict(symbol='diamond-open', size=11, color=color),
                                         customdata=[deposits[m] for m in x],
                                         hovertemplate='%{x}개월 · 입금 %{customdata}회<extra></extra>'))
            figure = go.Figure(traces)
            figure.add_hline(y=0, line_color=RISK, line_width=2)
            figure.update_xaxes(range=[0.7, 18.3], dtick=3)
            caption = f'{len(runs)}회. 월별 기록이 있는 실행의 안 될 때~잘될 때 범위와 중앙값이다. '
            caption += f'중앙값은 {below}개월째 처음 음수다. ' if below else '중앙값이 음수인 달은 관측되지 않았다. '
            caption += ('지원금 입금은 ' + ', '.join(f'{m}개월째 {n}회' for m, n in sorted(deposits.items())) + '.'
                        if deposits else '지원금 입금은 관측되지 않았다.')
            parts.append(self.charts.render(f'{name}의 월별 잔고 중앙값은 {trough}개월째 {money(amount)}까지 내려갔다',
                                            figure, x='시작 후 개월', y='잔고 · 만 원', caption=caption,
                                            refs=((str(runs[0][0].parent.relative_to(ROOT)), '월별 실행 원장'),
                                                  (f'{SNAP}/execution.yaml', 'CP3 실행 조건'))))
        if not self.top:
            parts.append(missing('W40'))
        return ''.join(parts)

    def sales(self):
        parts = []
        bands, monthly_bands = [], []
        for row in self.top:
            bounds = tuple(num(row.get(f'primary_mrr_18_p{p}')) for p in (10, 50, 90))
            if None not in bounds:
                bands.append((row['name'], bounds, self.colors[row['id']]))
            else:
                parts.append(missing('W40', f'{row["name"]}의 반복매출 범위가 없다.'))
            runs = self.logs[row['id']]
            if runs:
                values = [num(log[-1]['revenue']) if log[-1]['month'] == HORIZON else 0 for _, log in runs]
                monthly_bands.append((row['name'], quantiles(values), self.colors[row['id']]))
        if bands:
            names, bounds, colors = zip(*bands, strict=True)
            scaled = [[v / 10_000 for v in values] for values in bounds]
            leader = max(bands, key=lambda row: row[1][1])
            title = ('최종 후보 모두 18개월째 월 반복매출 중앙값은 0만 원이었다'
                     if all(values[1] == 0 for values in bounds)
                     else f'{leader[0]}의 18개월째 월 반복매출 중앙값이 {money(leader[1][1])}으로 가장 높았다')
            figure = go.Figure(range_trace(names, scaled, colors, '만 원'))
            figure.update_yaxes(autorange='reversed')
            parts.append(self.charts.render(title, figure, x='18개월째 월 반복매출 · 만 원', height=270,
                                            caption='CP4 매출 주도. 점은 중앙값, 막대는 하위 10%~상위 10% 기준이다. '
                                                    '단건 결제는 반복매출 집계에서 제외했다.', refs=(RANKING, 'sim/run.py')))
        if monthly_bands:
            names, bounds, colors = zip(*monthly_bands, strict=True)
            leader = max(monthly_bands, key=lambda row: row[1][1])
            title = ('CP3 참고 실행에서 18개월째 전체 월매출 중앙값은 모두 0만 원이었다'
                     if all(values[1] == 0 for values in bounds)
                     else f'CP3 참고 실행에서 {leader[0]}의 18개월째 전체 월매출 중앙값이 가장 높았다')
            figure = go.Figure(range_trace(names, [[v / 10_000 for v in values] for values in bounds], colors, '만 원'))
            figure.update_yaxes(autorange='reversed')
            refs = tuple((str(runs[0][0].parent.relative_to(ROOT)), f'{self.name(key)} 월별 원장')
                         for key, runs in self.logs.items() if runs)
            parts.append(self.charts.render(title, figure, x='18개월째 전체 월매출 · 만 원', height=270,
                                            caption=CP3_SCOPE + ' 단건 결제를 포함했다. 18개월 전에 운영을 멈춘 '
                                                    '반복은 남은 기간의 월매출을 0으로 집계했다.', refs=refs))
        for row in self.top:
            key, name = row['id'], row['name']
            runs = self.logs[key]
            if not runs:
                parts.append(missing('W39', f'{name}의 매출·비용 원장을 찾을 수 없다.'))
                continue
            grouped = defaultdict(list)
            reached = []
            for _, log in runs:
                streak, first = 0, None
                for state in log:
                    sales, profit = state['revenue'], state['operating_profit']
                    grouped[state['month']].append((sales, sales - profit))
                    streak = streak + 1 if profit >= 0 else 0
                    if streak == 3 and first is None:
                        first = state['month']
                if first is not None:
                    reached.append(first)
            revenue, cost = ([quantiles([v[i] for v in grouped[m]], (0.5,))[0] for m in MONTHS] for i in (0, 1))
            traces = [go.Scatter(x=MONTHS, y=[v / 10_000 if v is not None else None for v in values], name=label,
                                 mode='lines', line=dict(color=self.colors[key], dash=dash),
                                 hovertemplate='%{x}개월 · %{y:,.2f}만 원<extra></extra>')
                      for values, label, dash in ((revenue, '월매출', 'solid'), (cost, '월 운영비', 'dash'))]
            peak_month, peak = max(((m, v) for m, v in zip(MONTHS, revenue) if v is not None), key=lambda item: item[1])
            cp4 = num(row.get('primary_breakeven_prob'))
            note = (f'{len(runs)}회 중 {len(reached)}회가 3개월 연속 월 영업손익 0 이상에 도달했다. '
                    + (f'도달한 경우 중앙값은 {month_label(float(np.median(reached)))}다. ' if reached else '')
                    + f'CP4 매출 주도의 도달 확률은 {odds(cp4)}.')
            figure = go.Figure(traces)
            figure.update_xaxes(range=[0.7, 18.3], dtick=3)
            parts.append(self.charts.render(f'{name}의 월매출 중앙값은 {peak_month}개월째 {money(peak)}으로 가장 높았다',
                                            figure, x='시작 후 개월', y='월 금액 · 만 원',
                                            caption=CP3_SCOPE + ' ' + note, refs=(
                                                (str(runs[0][0].parent.relative_to(ROOT)), '매출·영업손익 원장'),
                                                (RANKING, 'CP4 손익분기 확률'), ('sim/run.py', '손익분기 기준'))))
        return ''.join(parts) or missing('W40')

    def stories(self):
        parts = [f'<p>{CP3_SCOPE} 각 대표 실행은 종료 시점 현금의 하위 10%·중앙·상위 10%에 가장 가까운 기록이다.</p>']
        for entry in self.top:
            key, name = entry['id'], entry['name']
            runs = self.logs[key]
            if not runs:
                parts.append(missing('W39', f'{name}의 사건 원장을 찾을 수 없다.'))
                continue
            figure, records = go.Figure(), []
            representatives = representative_runs(runs)
            for label, (path, log) in zip(LABELS, representatives):
                lines = event_lines(log)
                points = sorted({month for month, _, _ in lines})
                by_month = defaultdict(list)
                for month, sentence, risk in lines:
                    by_month[month].append(sentence)
                if points:
                    figure.add_trace(go.Scatter(x=points, y=[label] * len(points), name=label, mode='markers',
                                               marker=dict(size=10, color=[RISK if any(m == month and is_risk
                                                           for m, _, is_risk in lines) else self.colors[key]
                                                           for month in points]),
                                               text=[escape(by_month[m][0]) for m in points],
                                               hovertemplate='%{x}개월 · %{y}<br>%{text}<extra></extra>'))
                bullets = ''.join(f'<li class="{"risk" if risk else ""}"><b>{m}개월째</b> {escape(sentence)}</li>'
                                  for m, sentence, risk in lines)
                narration = f'<ol class="events">{bullets}</ol>' if lines else '<p>주요 사건이 기록되지 않았다.</p>'
                records.append(f'<details{" open" if label == "보통" else ""}>'
                               f'<summary>{label} · 종료 현금 {money(log[-1]["cash"])}</summary>'
                               + narration + sources((str(path.relative_to(ROOT)), '선택한 실행 원장')) + '</details>')
            middle = representatives[1][1]
            first = next((row['month'] for row in middle if row['collections'] > 0), None)
            ending = middle[-1]['month']
            title = (f'{name}의 보통 실행은 {first}개월째 첫 입금이 있었고 {ending}개월째 기록이 끝났다' if first
                     else f'{name}의 보통 실행은 첫 입금 없이 {ending}개월째 기록이 끝났다')
            figure.update_xaxes(range=[0.7, 18.3], dtick=3)
            figure.update_yaxes(categoryorder='array', categoryarray=list(LABELS))
            parts.append((self.charts.render(title, figure, x='시작 후 개월', height=240,
                                             caption='점은 사건이 기록된 달이다. 같은 달의 여러 사건은 아래 이야기에서 볼 수 있다.')
                          if figure.data else f'<h3>{escape(title)}</h3>') + ''.join(records))
        if not self.top:
            parts.append(missing('W40'))
        return ''.join(parts)

    def failure_reasons(self):
        source_rows = read_csv(FAILURES)
        if not source_rows:
            return missing('W39', '실패 분류 집계가 없다.')
        counts = Counter()
        for row in source_rows:
            if row['policy'] == 'rule':
                counts[row['cause']] += int(row['count'])
        if not counts:
            return '<p>해당 조건에서 실패한 반복은 관측되지 않았다.</p>' + sources(FAILURES)
        causes = sorted(counts, key=counts.get)
        top = causes[-1]
        labels = [CAUSES.get(cause, cause) for cause in causes]
        figure = go.Figure(go.Bar(x=[counts[cause] for cause in causes], y=labels, orientation='h',
                                  marker_color=NEUTRAL, text=[counts[cause] for cause in causes], textposition='auto',
                                  hovertemplate='%{y} · %{x:,}회<extra></extra>'))
        return self.charts.render(f'실패 반복에서는 {CAUSES.get(top, top)} 분류가 {counts[top]:,}회로 가장 많았다',
                                  figure, x='실패 반복 수', height=375,
                                  caption=f'CP3 단순 규칙과 전체 자본·급여 조건에서 실패한 {counts.total():,}회. '
                                          '분류기는 종료할 때 나타난 신호를 규칙으로 분류한다. '
                                          '지원금 미선정은 당시의 신호이며 선정됐다면 생존했음을 뜻하지 않는다.',
                                  refs=(FAILURES, 'sim/extensions.py'))

    def sensitivity(self):
        rows = read_csv(SENSITIVITY)
        if not rows:
            return missing('W39', '민감도 실험 집계가 없다.')
        labels = {'price': '가격', 'conversion_calibration': '유료 전환율 보정', 'churn': '고객 이탈률',
                  'cac': '고객 획득 단가', 'mvp': '초기 제품 구축 기간'}
        parts = []
        report_ids = [row['id'] for row in self.top]
        covered = {row['id'] for row in rows}
        basis = [key for key in report_ids if key in covered] or list(dict.fromkeys(row['id'] for row in rows))[:1]
        for key in report_ids:
            if key not in covered:
                parts.append(missing('W39', f'{self.name(key)}는 민감도 실험 대상에 포함되지 않았다.'))
        for key in basis:
            tested = defaultdict(dict)
            for row in rows:
                if row['id'] == key and num(row['delta_sim']) is not None:
                    tested[row['parameter']][num(row['multiplier'])] = row
            eligible = [p for p in tested if 0.7 in tested[p] and 1.3 in tested[p]]
            if not eligible:
                parts.append(missing('W39', f'{self.name(key)}의 양방향 비교가 없다.'))
                continue
            eligible.sort(key=lambda p: abs(num(tested[p][1.3]['delta_sim']) - num(tested[p][0.7]['delta_sim'])))
            figure = go.Figure()
            for factor, label, color in ((0.7, '30% 감소', NEUTRAL), (1.3, '30% 증가', self.colors.get(key, PALETTE[0]))):
                values = [tested[p][factor] for p in eligible]
                figure.add_trace(go.Bar(y=[labels.get(p, p) for p in eligible], orientation='h', name=label,
                                        x=[num(row['delta_sim']) for row in values], marker_color=color,
                                        customdata=[[num(row['delta_survival_pp']), row['rank']] for row in values],
                                        hovertemplate='%{y} · %{x:+.2f}점<br>생존 %{customdata[0]:+.2f}%p'
                                                      '<br>변경 순위 %{customdata[1]}위<extra></extra>'))
            figure.update_layout(barmode='group')
            driver = labels.get(eligible[-1], eligible[-1])
            parts.append(self.charts.render(f'{self.name(key)}의 비교점수는 {driver} 변화에 가장 크게 반응했다',
                                            figure, x='기준 대비 CP3 비교점수 변화', height=355,
                                            caption='각 변수를 따로 변경했다. 고객 획득 단가는 광고 예산과 별개의 단위 비용이다. '
                                                    '광고 예산 자체의 증감 실험은 집계에 없다.',
                                            refs=(SENSITIVITY, (f'{SNAP}/run_cp3.py', '변수 변경 방식'))))
        return ''.join(parts)

    def map(self):
        if not self.ranking:
            return missing('W40', '30개 후보를 비교할 최종 순위표가 없다.')
        figure = go.Figure()
        plotted, censored, absent = 0, [], []
        for row in reversed(self.ranking):
            x = num(row.get('primary_first_revenue_p50'))
            y = num(row.get('primary_mrr_18_p50'))
            prob = num(row.get('primary_survival_prob'))
            key, name = row['id'], row['name']
            if y is None or prob is None or (x is None and num(row.get('primary_first_revenue_prob')) != 0):
                absent.append(name)
                continue
            is_top = key in self.colors
            if x is None:
                censored.append(name)
            plotted += 1
            figure.add_trace(go.Scatter(x=[x if x is not None else HORIZON + 1], y=[y / 10_000], mode='markers',
                                        marker=dict(size=9 + 18 * prob, color=self.colors.get(key, NEUTRAL),
                                                    opacity=1 if is_top else 0.42,
                                                    symbol='diamond' if is_top else 'circle'), name=name,
                                        showlegend=is_top, text=[f'{month_label(x)} · {odds(prob)}'],
                                        hovertemplate='%{fullData.name}<br>%{text}<br>%{y:,.2f}만 원<extra></extra>'))
        if not plotted:
            return missing('W40', '첫 입금·반복매출·생존 값이 충분하지 않다.')
        repeated = defaultdict(list)
        for point in figure.data:
            repeated[(point.x[0], point.y[0])].append(point.name)
        for point in figure.data:
            neighbors = repeated[(point.x[0], point.y[0])]
            if len(neighbors) > 1:
                point.text = [point.text[0] + '<br>같은 좌표 · ' + escape(', '.join(reversed(neighbors)))]
        figure.update_xaxes(range=[0, 21], tickvals=[1, 3, 6, 9, 12, 15, 18, 19],
                            ticktext=['1', '3', '6', '9', '12', '15', '18', '미관측'])
        title = (f'{plotted}개 후보의 18개월째 월 반복매출 중앙값이 모두 0만 원에 놓였다'
                 if all(point.y[0] == 0 for point in figure.data)
                 else f'{plotted}개 후보의 첫 입금과 월 반복매출을 같은 기준으로 비교했다')
        note = 'CP4 매출 주도. 색 마름모는 최종 후보이고 점이 클수록 생존 확률이 높다. 같은 좌표의 후보들이 겹친다.'
        if censored:
            note += f' 첫 입금이 없던 {len(censored)}개는 오른쪽 ‘미관측’에 뒀다.'
        readable = table(('후보', '첫 입금', '18개월째 월 반복매출', '생존'),
                         [(chip(row['name'], self.colors.get(row['id'], NEUTRAL)),
                           month_label(num(row.get('primary_first_revenue_p50'))),
                           money(row.get('primary_mrr_18_p50')), odds(num(row.get('primary_survival_prob'))))
                          for row in self.ranking])
        return (self.charts.render(title, figure, x='첫 입금 중앙값 · 개월', y='월 반복매출 · 만 원', caption=note,
                                   refs=(RANKING, 'sim/team_run.py'))
                + (missing('W40', '일부 지표가 누락된 후보 · ' + ', '.join(absent)) if absent else '')
                + f'<details><summary>후보별 숫자로 보기</summary>{readable}</details>')

    def next_steps(self):
        if not self.top or not read_text(GUIDE) or not read_text(FINAL):
            return missing('W40', '최종 후보, 인터뷰 가이드 또는 90일 초안을 찾을 수 없다.')
        cards = []
        for row in self.top:
            key = row['id']
            if key not in QUESTIONS:
                cards.append(missing('W40', f'{row["name"]}의 인터뷰 가정이 정리되지 않았다.'))
                continue
            who, hypothesis, decision = QUESTIONS[key]
            cards.append(f'<article class="idea" style="--accent:{self.colors[key]}"><h3>{escape(row["name"])}</h3>'
                         '<ul class="checks"><li><span>대상</span> ' + escape(who) + '</li>'
                         '<li><span>확인할 가정</span> ' + escape(hypothesis) + '</li>'
                         '<li><span>다음 결정</span> ' + escape(decision) + '</li></ul></article>')
        return ('<p>제안 결정일은 2027년 1월 8일이다. 2026년 12월 10일 착수 가정(추정)에서 30일째 유료 실험 여부를 '
                '검토한다. 착수일이 달라지면 함께 옮긴다. 60일째 실제 결제와 제공 비용, 90일째 계속 여부를 검토한다.</p>'
                f'<div class="idea-grid">{"".join(cards)}</div>' + sources((GUIDE, '대상별 질문과 기록 양식'), (FINAL, '90일 초안')))

    def evolution(self):
        paths = [f'runs/tournament/gen{n}/summary.csv' for n in (1, 2, 3)]
        generations = [read_csv(path) for path in paths]
        available = [n for n, rows in enumerate(generations, 1) if rows]
        if not available:
            return missing('W49~W51', '토너먼트 결과를 찾을 수 없다.')
        last = available[-1]
        children = {row['id']: (n, row) for n, rows in enumerate(generations, 1) for row in rows
                    if row.get('parents')}
        chosen = [row for row in generations[last - 1] if row.get('parents') and row.get('t_pass', '').lower() == 'true'][:3]
        if not chosen:
            return '<p>마지막으로 기록된 세대에서 팀 제약을 통과한 변형이 없다.</p>' + sources(*paths)
        parents = {}

        def collect(key):
            if key in parents:
                return
            stage, record = children.get(key, (0, {}))
            lineage = re.split(r'[+|,;\s]+', record.get('parents', '').strip())
            parents[key] = (stage, [parent for parent in lineage if parent and parent != key])
            for parent in parents[key][1]:
                collect(parent)

        for row in chosen:
            collect(row['id'])
        levels = defaultdict(list)
        for key, (stage, _) in parents.items():
            levels[stage].append(key)
        coordinates = {key: (stage, index - (len(keys) - 1) / 2) for stage, keys in levels.items()
                       for index, key in enumerate(keys)}
        links_x, links_y = [], []
        for child, (_, linked) in parents.items():
            cx, cy = coordinates[child]
            for parent in linked:
                px, py = coordinates[parent]
                links_x.extend((px, cx, None))
                links_y.extend((py, cy, None))
        labels = [key if key in children else self.name(key) for key in coordinates]
        figure = go.Figure([go.Scatter(x=links_x, y=links_y, mode='lines', line=dict(color='#acb8c2'), hoverinfo='skip'),
                            go.Scatter(x=[pt[0] for pt in coordinates.values()], y=[pt[1] for pt in coordinates.values()],
                                       mode='markers+text', text=labels, textposition='middle right',
                                       marker=dict(size=9, color=NEUTRAL), hovertemplate='%{text}<extra></extra>')])
        figure.update_layout(showlegend=False)
        figure.update_xaxes(range=[-0.2, last + 0.85], tickvals=[0, *available], ticktext=['원본', *(f'{n}세대' for n in available)])
        figure.update_yaxes(visible=False)
        examples = []
        for row in chosen:
            key = row['id']
            path = f'runs/tournament/gen{last}/cards/{key}.yaml'
            card = read_yaml(path)
            description = card.get('korea_version')
            if description:
                description = korean_money_text(description)
            examples.append((escape(key), escape(row['parents']),
                             escape(description) if description else '데이터 없음 (작업 W49~W51 실패)',
                             source(path, '아이디어 카드')))
        return (self.charts.render(f'{last}세대 변형 {len(chosen)}개의 조합을 원본 부모까지 따라갔다', figure, height=390,
                                   caption='기록이 있는 마지막 세대에서 제약을 통과한 점수 상위 조합의 계보다. '
                                           '연결선은 앞 세대의 카드가 다음 세대 카드에 이어졌음을 뜻한다.', refs=tuple(paths))
                + table(('변형', '직접 부모', '한국 시장용 제품 가정', '근거'), examples))

    def attacks(self):
        paths = sorted((ROOT / 'runs/redteam').glob('summary_b*.csv'))
        summaries = [row for path in paths for row in read_csv(path) if num(row.get('survival_before')) is not None
                     and num(row.get('survival_after')) is not None]
        if not summaries:
            return missing('W52~W53', '공격 전후의 생존 집계가 없다.')
        attack_paths = sorted((ROOT / 'runs/redteam').glob('attacks_b*.csv'))
        descriptions = {(row['id'], row['attacker']): row for path in attack_paths for row in read_csv(path)}
        grouped = defaultdict(list)
        for row in summaries:
            grouped[row['id']].append(row)
        parts = ['<p>회의적인 심사역, 경쟁사, 규제 관점에서 만든 모의 공격이다. '
                 '같은 조건의 공격 전과 후를 비교했다. 시작 생존율이 0%라면 0%로 유지돼도 견고함을 입증할 수 없다.</p>']
        all_refs = tuple((str(path.relative_to(ROOT)), '공격 전후 결과') for path in paths)
        keys = list(grouped)
        figure = go.Figure()
        for period, label, shade in (('before', '공격 전', '#aab7c2'), ('after', '공격 후', NEUTRAL)):
            rates = [mean([num(row[f'survival_{period}']) for row in grouped[key]]) for key in keys]
            figure.add_trace(go.Bar(x=[self.name(key) for key in keys], y=[value * 100 for value in rates],
                                    name=label, marker_color=shade, text=[pct(value) for value in rates],
                                    textposition='outside', hovertemplate='%{x} · %{y:.2f}%<extra></extra>'))
        drops = [num(row.get('drop_pp')) for row in summaries]
        largest = max((drop for drop in drops if drop is not None), default=0)
        figure.update_layout(barmode='group')
        figure.update_yaxes(range=[0, 110])
        parts.append(self.charts.render(f'개별 공격에서 확인된 최대 생존율 하락은 {largest:.2f}%p였다', figure,
                                        y='생존율 · %', height=345, caption='막대는 후보별 공격 전후 생존율의 평균이다.', refs=all_refs))
        for key, entries in grouped.items():
            rows = []
            for row in entries:
                attack = descriptions.get((key, row['attacker']), {})
                description = attack.get('attack_ko')
                rows.append((escape(row['attacker']), escape(description) if description else '데이터 없음 (작업 W52~W53 실패)',
                             odds(num(row['survival_before'])), odds(num(row['survival_after'])), escape(row['reps'])))
            details = table(('관점', '공격 가정', '공격 전', '공격 후', '각 조건 반복 수'), rows)
            parts.append(f'<details><summary>{escape(self.name(key))}의 공격 기록</summary>{details}</details>')
        return ''.join(parts) + sources(*((str(path.relative_to(ROOT)), '공격 설명과 충격 입력') for path in attack_paths))

    def autopsy(self):
        keys = [entry['id'] for entry in self.top if self.logs[entry['id']]]
        if not keys:
            return missing('W39', '사망 월과 원인 원장을 찾을 수 없다.')
        failures = {key: [log[-1] for _, log in self.logs[key] if log[-1]['failed']] for key in keys}
        reason = {key: Counter(row['failure_cause'] or 'unknown' for row in failures[key]) for key in keys}
        causes = sorted({cause for counts in reason.values() for cause in counts})
        figure = go.Figure()
        patterns = ('', '/', '\\', 'x', '-', '|', '+', '.')
        for index, cause in enumerate(causes):
            figure.add_trace(go.Bar(x=[self.name(key) for key in keys], y=[reason[key][cause] for key in keys],
                                    name=CAUSES.get(cause, cause), marker=dict(color=[self.colors[key] for key in keys],
                                    pattern=dict(shape=patterns[index % len(patterns)], fgcolor='#ffffff')),
                                    hovertemplate='%{x} · %{y}회<extra>%{fullData.name}</extra>'))
        figure.update_layout(barmode='stack')
        largest = max(keys, key=lambda key: len(failures[key]))
        refs = tuple((str(self.logs[key][0][0].parent.relative_to(ROOT)), f'{self.name(key)} 실행 원장') for key in keys)
        chart = (self.charts.render(f'{self.name(largest)}의 현금 소진 {len(failures[largest])}회를 주원인별로 분류했다',
                                    figure, height=385, y='종료 반복 수', caption=CP3_SCOPE, refs=refs + ('sim/extensions.py',))
                 if causes else '<p>참고 실행에서 현금 소진이 관측되지 않았다.</p>')
        figure = go.Figure()
        for key in keys:
            total = len(self.logs[key])
            cumulative = [sum(row['month'] <= month for row in failures[key]) / total for month in MONTHS]
            figure.add_trace(go.Scatter(x=MONTHS, y=[value * 100 for value in cumulative], name=self.name(key), mode='lines',
                                        line=dict(color=self.colors[key], shape='hv', width=3),
                                        text=[odds(value) for value in cumulative],
                                        hovertemplate='%{x}개월 · %{text}<extra>%{fullData.name}</extra>'))
        figure.update_xaxes(dtick=3)
        common = [(row['month'], self.name(key)) for key in keys for row in failures[key]]
        title = (f'현금 소진은 {min(common)[1]}에서 이르면 {min(common)[0]}개월째 나타났다' if common
                 else '참고 실행에서 18개월 동안 현금 소진이 나타나지 않았다')
        return chart + self.charts.render(title, figure, x='시작 후 개월', y='누적 현금 소진율 · %',
                                          caption='각 달까지 현금 부족으로 멈춘 실행을 후보별 전체 반복 수로 나눈 값이다.', refs=refs)

    def buyers(self):
        if not self.acquirers:
            return missing('W65', '국내 인수 후보별 평가 결과가 없다.')
        grid = {(row['acquirer'], row['id']): row for row in self.acquirers}
        orgs = list(dict.fromkeys(row['acquirer'] for row in self.acquirers))
        ids = list(dict.fromkeys(row['id'] for row in self.acquirers))
        figure = go.Figure(go.Heatmap(
            x=[self.name(key) for key in ids], y=orgs,
            z=[[num(grid.get((org, key), {}).get('interest')) for key in ids] for org in orgs],
            zmin=0, zmax=3, colorscale=[[0, '#edf2f5'], [1, '#445c70']], xgap=2, ygap=2,
            hoverongaps=False, colorbar=dict(title=dict(text='접점'), thickness=10),
            hovertemplate='%{y} · %{x}<br>전략 접점 %{z:.0f}점<extra></extra>',
        ))
        lead = max(self.acquirers, key=lambda row: num(row.get('interest')) or 0)
        chart = self.charts.render(f'{lead["acquirer"]}와 {lead["name"]}의 전략 접점이 상위 평가에 들었다', figure,
                                   height=max(325, 26 * len(orgs)),
                                   caption='진할수록 공개 사업 방향과의 접점이 높다. 빈 칸은 미평가 조합이다. '
                                           '가격 범위는 18개월 운영 상태에 근거한 모형 추정이며 기업의 매수 의사는 미확인이다.',
                                   refs=(ACQUIRERS, ('runs/acquirer_profiles.md', '기업별 근거와 평가 범위')))
        rows = []
        for row in self.acquirers:
            low, high = num(row.get('price_low_krw')), num(row.get('price_high_krw'))
            valuation = f'{money(low)} ~ {money(high)}' if low is not None and high is not None else '미산정'
            strategy_url = row.get('strategy_url', '').split()
            strategy = (source(strategy_url[0], '공개 전략 자료') if strategy_url and strategy_url[0].startswith('https://')
                        else '자료 미확인')
            rows.append((escape(row['name']), escape(row['acquirer']), escape(row['interest']),
                         escape(row['reason_ko']), valuation, strategy))
        records = table(('아이디어', '국내 기업', '접점 점수', '평가 이유', '가격 범위 · 추정', '근거'), rows)
        return chart + f'<details><summary>아이디어별 인수 평가와 금액 범위</summary>{records}</details>'

    def operations(self):
        dirs = sorted((ROOT / 'runs/deep').glob('*_s*'))
        cases = [(directory, read_jsonl(directory / 'months.jsonl')) for directory in dirs]
        cases = [(directory, rows) for directory, rows in cases if rows]
        if not cases:
            return missing('W55~W64', '정밀 실행의 월별 기록이 없다.')
        figure, panels, pivots = go.Figure(), [], 0
        for directory, rows in cases:
            key, seed = directory.name.rsplit('_s', 1)
            name = self.name(key)
            label = f'{name} · 반복 {seed}'
            color = self.colors.get(key, NEUTRAL)
            marks = defaultdict(list)
            for row in rows:
                for event in row.get('events', []):
                    tag = {'launch': '출시', 'pivot': '방향 전환', 'grant_received': '지원금 입금',
                           'grant_application': '지원금 신청', 'failure': '현금 소진'}.get(event['type'])
                    if tag and tag not in marks[row['month']]:
                        marks[row['month']].append(tag)
                        if tag == '방향 전환':
                            pivots += 1
                if row['failed'] and '현금 소진' not in marks[row['month']]:
                    marks[row['month']].append('현금 소진')
                    break
            choices = [row['month'] for row in rows if row.get('launched')] + [rows[0]['month']]
            start = next((m for m in choices if (directory / f'artifacts/month_{m:02}.md').is_file()), choices[0])
            relative = directory.relative_to(ROOT)
            board_path = relative / f'board/month_{start:02}.md'
            artifact_path = relative / f'artifacts/month_{start:02}.md'
            board = markdown_heading(read_text(board_path), '다음 주에 전달하는 팀 노트')
            artifacts = read_text(artifact_path)
            samples = [(heading, markdown_heading(artifacts, heading)) for heading in
                       ('랜딩 문구', '광고 문구', '고객지원 답변')]
            excerpt = [('이사회 보고', board), *samples]
            cards = ''.join(f'<article class="excerpt"><h4>{heading}</h4><p>{escape(korean_money_text(body))}</p></article>'
                            for heading, body in excerpt if body)
            history = ' · '.join(f'{month}개월째 {", ".join(events)}' for month, events in sorted(marks.items()))
            panels.append(f'<details><summary>{escape(label)} · {start}개월째 운영 기록</summary>'
                          + (f'<p>{escape(history)}</p>' if history else '<p>주요 사건이 기록되지 않았다.</p>')
                          + (f'<div class="excerpt-grid">{cards}</div>' if cards else missing('W55~W64', '운영 산출물이 없다.'))
                          + sources((str(board_path), '이사회 보고'), (str(artifact_path), '작성된 운영 문구'),
                                    (str(relative / 'months.jsonl'), '월별 사건 원장')) + '</details>')
            points = sorted(month for month, events in marks.items() if events)
            if points:
                figure.add_trace(go.Scatter(x=points, y=[label] * len(points), name=label, mode='markers',
                                            marker=dict(size=9, color=[RISK if '현금 소진' in marks[month] else color
                                                                       for month in points]),
                                            text=[', '.join(marks[month]) for month in points],
                                            hovertemplate='%{y} · %{x}개월<br>%{text}<extra></extra>'))
        figure.update_layout(showlegend=False)
        figure.update_xaxes(range=[0.7, 18.3], dtick=3)
        title = (f'정밀 실행 {len(cases)}건에서 방향 전환이 {pivots}건 기록됐다' if pivots
                 else f'정밀 실행 {len(cases)}건의 월별 원장에는 방향 전환이 기록되지 않았다')
        chart = (self.charts.render(title, figure, x='시작 후 개월', height=max(310, 23 * len(cases) + 92),
                                    caption='정밀 모드는 주 단위로 운영하고 월말에 합산한다. '
                                            '랜딩·광고·고객지원 문구는 실제 실행에서 생성한 모의 초안이다.',
                                    refs=(('runs/deep', '정밀 실행 기록'), ('sim/deep/README.md', '운영 방식')))
                 if figure.data else '')
        return chart + ''.join(panels)

    def policies(self):
        names = {'rule': '단순 규칙', 'playbook': '전문가 대응표', 'oracle': '미래를 일부 아는 기준 정책'}
        matched = defaultdict(dict)
        for row in self.summary:
            value = num(row.get('survival_prob'))
            if row['scenario'] == SCENARIO and row['policy'] in names and value is not None:
                matched[row['id']][row['policy']] = value * 100
        samples = [[scores[policy] for policy in names] for scores in matched.values() if scores.keys() >= names.keys()]
        if not samples:
            return missing('W39', '세 정책을 맞춰 비교할 자료가 없다.')
        values = np.array(samples)
        rng = np.random.default_rng(68)
        draws = rng.integers(0, len(values), size=(2000, len(values)))
        low, high = np.quantile(values[draws].mean(axis=1), [0.025, 0.975], axis=0)
        estimate = values.mean(axis=0)
        bounds = list(zip(np.minimum(low, estimate), estimate, np.maximum(high, estimate), strict=True))
        figure = go.Figure(range_trace(list(names.values()), bounds, [NEUTRAL] * len(names), '%'))
        figure.update_yaxes(autorange='reversed')
        leader = int(np.argmax(estimate))
        title = ('세 정책의 후보 평균 생존율이 같았다' if np.ptp(estimate) < 1e-10
                 else f'{list(names.values())[leader]}의 후보 평균 생존율이 {estimate[leader]:.2f}%로 가장 높았다')
        return self.charts.render(title, figure, x='후보 평균 생존율 · %', height=280,
                                  caption=f'CP3 자본 1억 원·급여 A에서 공통으로 평가한 {len(values)}개 후보. '
                                          '95% 구간은 같은 후보를 세 정책에 짝지어 2,000회 재표집한 변동 폭이다(추정). '
                                          '미래 정보 정책의 평균은 실제 운영에서 재현할 수 있는 성과와 구별한다.',
                                  refs=(SUMMARY, f'{SNAP}/policy_paired.csv', 'sim/policy_check.py'))

    def appendix(self):
        figure = go.Figure(go.Scatter(x=[0, 1, 2, 3, 4], y=[0, 0, 0, 0, 0], mode='markers+lines',
                                      marker=dict(size=14, color=NEUTRAL), line=dict(color='#acbac6'),
                                      text=['한국화', '제약 검토', '같은 충격', '월별 장부', '후속 검증'],
                                      hovertemplate='%{text}<extra></extra>'))
        figure.update_xaxes(tickvals=[0, 1, 2, 3, 4], ticktext=['한국화', '제약 검토', '같은 충격', '월별 장부', '후속 검증'],
                            range=[-0.35, 4.35], showgrid=False, fixedrange=True)
        figure.update_yaxes(visible=False, range=[-0.3, 0.3], fixedrange=True)
        chart = self.charts.render('한국화와 제약 심사를 거친 뒤 같은 충격에서 월별 장부를 비교했다', figure,
                                   height=170, refs=(PLAN, (f'{SNAP}/execution.yaml', '실행 값과 공통 충격'),
                                                     ('sim/team_run.py', '최종 집계')))
        return (f'<p class="honesty">{HONESTY}</p>' + chart + APPENDIX + sources(
            (PLAN, '지표와 심사 규칙'), (FINAL, '최종 순위·추정·한계'), ('data/README.md', '원자료의 출처 안내'),
            ('sim/params/korea_env.yaml', '한국 시장의 비용·제도 입력과 공개 출처'),
            ('sim/run.py', '현금·손익·매출 지표 정의'), ('analysis/bootstrap.py', '재표집 방법')))


def markdown_heading(body, heading):
    match = re.search(rf'^##\s+{re.escape(heading)}\s*$\n(.*?)(?=^##\s|\Z)', body, re.M | re.S)
    return match[1].strip() if match else ''


def korean_money_text(value):
    return re.sub(r'(?<![\d.,])(?P<amount>\d[\d,]*(?:\.\d+)?)\s*원(?![가-힣])',
                  lambda match: money(match['amount'].replace(',', '')), value)


APPENDIX = """
<div class="appendix-grid">
  <article>
    <h3>매출과 현금을 읽는 법</h3>
    <dl class="glossary">
      <div><dt>첫 입금</dt><dd>판매 대금을 처음 받은 달이다. 한 번도 입금되지 않은 실행은 시점의 중앙값에서 빼고 입금 확률의 분모에는 넣었다.</dd></div>
      <div><dt>월 반복매출</dt><dd>매달 들어오는 구독 매출이다. 단건 결제는 월별 전체 매출에 포함된다. 종료한 실행은 18개월째 월 반복매출을 0으로 집계했다.</dd></div>
      <div><dt>현금 소진과 손익분기</dt><dd>현금이 0 아래로 떨어지면 종료했다. 손익분기는 영업손익이 연속 세 달 0 이상인 경우다. 매출 인식과 통장 입금에는 시차가 있을 수 있다.</dd></div>
      <div><dt>안 될 때·보통·잘될 때</dt><dd>같은 사업을 조건을 바꿔 반복한다. 하위 10%, 가운데, 상위 10%에 해당하는 값을 표시했다. 월별 띠는 매달 다시 집계한다.</dd></div>
    </dl>
  </article>
  <article>
    <h3>비교에 적용한 범위</h3>
    <ul class="limits">
      <li>최종 순위와 첫 입금·월 반복매출·생존은 CP4 매출 주도 추정치다. 월별 통장, 비용과 대표 사건은 저장된 CP3 월별 원장을 사용했다.</li>
      <li>CP3 월 곡선에는 해당 달의 원장이 있는 실행만 들어간다. 종료된 실행이 빠지므로 뒤쪽 중앙값은 남은 사업체의 분포를 보여준다. 누적 소진 곡선의 분모는 처음 시작한 반복 전체다.</li>
      <li>한국 시장의 유입단가, 전환율, 지원금 선정·입금, 규제 충격과 급여 조건은 모형 입력이다. 경쟁사 이름과 공개 가격에는 각 제품 카드에 기록된 근거를 사용했다.</li>
      <li>점수와 신뢰구간은 정해진 모형 안에서의 비교다. 공유 충격과 실제 구매 행동 사이의 차이는 고객 인터뷰, 입금 기록, 재사용 관측으로 확인한다.</li>
    </ul>
  </article>
</div>
"""

CSS = """
:root {
  color-scheme: light;
  --ink: #192b3b;
  --muted: #4f6475;
  --blue: #144e86;
  --risk: #a52b35;
  --line: #d9e2e9;
  --bg: #edf2f5;
  --white: #fff;
  --measure: 1160px;
  font-family: system-ui, 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif;
  background: var(--bg);
  color: var(--ink);
  font-synthesis: none;
  line-height: 1.65;
}
*, *::before, *::after { box-sizing: border-box; }
body { margin: 0; }
a { color: var(--blue); text-underline-offset: .22em; }
a:hover { text-decoration-thickness: 2px; }
:focus-visible { outline: 2px solid var(--blue); outline-offset: 4px; }
.skip { position: absolute; top: -8rem; left: 1rem; background: white; padding: .55rem .8rem; z-index: 3; }
.skip:focus { top: 1rem; }
.shell { width: min(var(--measure), calc(100% - 3rem)); margin-inline: auto; }
.hero { background: #182e45; color: var(--white); }
.hero .shell { padding-block: clamp(2.5rem, 6vw, 5.2rem); }
.hero h1 {
  max-width: 22ch;
  margin: 1.1rem 0 .8rem;
  font-size: clamp(2rem, 5.5vw, 4.5rem);
  line-height: 1.16;
  letter-spacing: -.065em;
  word-break: keep-all;
  text-wrap: balance;
}
.hero p { max-width: 66ch; color: #d7e3ef; }
.hero .honesty { border-color: #82a5c5; color: white; margin-top: 0; }
.hero a { color: #d3e8ff; }
.honesty { padding: .6rem 0 .6rem .9rem; border-left: 3px solid var(--blue); font-weight: 650; }
.hero-note { margin-bottom: 0; }
.jump { background: var(--white); border-bottom: 1px solid var(--line); }
.jump ul { display: flex; flex-wrap: wrap; gap: .34rem 1.1rem; list-style: none; margin-block: 0; padding: .8rem 0; }
.jump a { display: block; padding-block: .26rem; color: var(--ink); font-size: .86rem; }
main { padding-block: 1.7rem 3rem; }
section {
  min-width: 0;
  background: var(--white);
  padding: clamp(1rem, 3vw, 2rem);
  margin-block: 0 1.25rem;
  border: 1px solid var(--line);
  border-radius: 1rem;
  scroll-margin-top: 1rem;
}
h2, h3, h4 { line-height: 1.35; word-break: keep-all; }
h2 { font-size: clamp(1.36rem, 3vw, 2rem); margin: 0 0 .7rem; letter-spacing: -.045em; }
h3 { font-size: clamp(1rem, 2.2vw, 1.25rem); margin: 0 0 .6rem; letter-spacing: -.025em; }
h4 { margin: 0 0 .45rem; }
p { margin: .7rem 0; overflow-wrap: anywhere; }
.lede { max-width: 86ch; font-size: 1.07rem; }
.idea-grid, .appendix-grid, .excerpt-grid { display: grid; gap: .9rem; }
.idea-grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 235px), 1fr)); }
.appendix-grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr)); }
.excerpt-grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 255px), 1fr)); margin: 1rem 0; }
.idea, .excerpt { padding: .95rem; border: 1px solid var(--line); border-radius: .65rem; }
.idea { border-top: 4px solid var(--accent); }
.idea h3 { color: var(--accent); }
.idea dl { margin: .8rem 0 0; }
.idea dl div { display: flex; justify-content: space-between; align-items: baseline; gap: .8rem; padding: .5rem 0; }
.idea dl div + div { border-top: 1px solid var(--line); }
.idea dt { color: var(--muted); font-size: .8rem; }
.idea dd { margin: 0; text-align: right; font-weight: 700; color: var(--accent); white-space: nowrap; }
.excerpt { background: #f7f9fa; }
.excerpt p { white-space: pre-line; margin: 0; font-size: .9rem; }
figure { margin: 1.15rem 0; padding: 1.05rem; border: 1px solid var(--line); border-radius: .65rem; min-width: 0; }
figure > div, figure .plotly-graph-div { width: 100%; min-width: 0; }
figure h3 { margin-bottom: .35rem; }
figcaption .source { margin-bottom: 0; }
.chart-note { font-size: .9rem; color: var(--muted); margin: .25rem 0 .6rem; }
.source { color: var(--muted); font-size: .81rem; overflow-wrap: anywhere; }
.missing { background: #f1f4f6; border-left: 3px solid #6e8191; padding: .55rem .8rem; font-weight: 650; }
.missing span { font-weight: 450; }
.table-wrap { overflow-x: auto; margin: .9rem 0; border: 1px solid var(--line); border-radius: .6rem; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; line-height: 1.5; }
th, td { text-align: left; padding: .65rem .7rem; vertical-align: top; min-width: 6rem; }
th { font-weight: 700; background: #eef3f6; }
td { border-top: 1px solid var(--line); }
tr:nth-child(even) td { background: #f8fafb; }
.chip { display: inline-block; font-size: .82rem; color: var(--accent); border-left: 3px solid var(--accent); padding-left: .45rem; font-weight: 700; }
.risk { color: var(--risk); }
details { margin: .45rem 0; border: 1px solid var(--line); padding: .5rem .7rem; border-radius: .5rem; }
summary { font-weight: 650; cursor: pointer; padding-block: .23rem; }
summary:hover { color: var(--blue); }
.events { list-style: none; padding-left: 0; margin: .65rem 0; }
.events li { border-top: 1px solid var(--line); padding: .46rem .1rem; }
.events b { display: inline-block; min-width: 5.6rem; }
.checks, .limits { padding-left: 1.25rem; }
.checks li + li, .limits li + li { margin-top: .65rem; }
.checks span { display: block; font-weight: 700; }
.glossary { margin-top: .4rem; }
.glossary div + div { padding-top: .55rem; }
.glossary dt { font-weight: 700; }
.glossary dd { margin: .1rem 0 0; }
.additional { margin: 2.15rem 0 1rem; }
footer { padding-bottom: 2rem; font-size: .88rem; color: var(--muted); }
@media (max-width: 540px) {
  .shell { width: calc(100% - 1.15rem); }
  .hero .shell { padding-inline: .35rem; }
  .jump ul { gap: .18rem .75rem; }
  main { padding-block: 1rem 2rem; }
  section { border-radius: .65rem; padding: .8rem; }
  figure { padding: .45rem; }
  figure h3, figure p { margin-inline: .25rem; }
  .events b { display: block; }
}
@media print {
  :root { background: white; }
  .shell { width: 100%; }
  .hero, .hero p, .hero .honesty, .hero a { background: white; color: black; }
  .hero .shell { padding-block: .6rem; }
  .jump, .skip, footer { display: none; }
  section { border: 0; margin: 0; padding: .5rem 0; }
  figure, .idea { break-inside: avoid; }
}
"""


def build():
    report = Report()
    core = [
        ('overview', '한 장 요약', report.overview), ('selection', '239개에서 3개까지', report.funnel),
        ('comparison', '상위 3개 나란히 보기', report.comparison), ('cash', '통장 잔고는 어떻게 변하나', report.cash),
        ('sales', '매출은 얼마나', report.sales), ('events', '시뮬레이션에서 일어난 일', report.stories),
        ('failure', '안 될 때는 왜 안 되나', report.failure_reasons),
        ('sensitivity', '무엇이 결과를 좌우하나', report.sensitivity), ('map', '30개 전체 지도', report.map),
        ('actions', '다음에 할 일', report.next_steps),
    ]
    advanced = [
        ('evolution', '아이디어의 진화', report.evolution), ('attacks', '죽이려 해도 안 죽는다', report.attacks),
        ('autopsy', '사망 원인 부검', report.autopsy), ('buyers', '누가 살까', report.buyers),
        ('operations', '회사 운영 일지', report.operations), ('policies', '운인가 실력인가', report.policies),
    ]
    navigation = [(key, label) for key, label, _ in core] + [('advanced', '고도화 분석'), ('appendix', '이렇게 계산했습니다')]
    nav = ''.join(f'<li><a href="#{key}">{label}</a></li>' for key, label in navigation)
    sections = ''.join(section(key, title, render()) for key, title, render in core)
    sections += '<h2 class="additional" id="advanced">고도화 분석</h2>'
    sections += ''.join(section(key, title, render()) for key, title, render in advanced)
    sections += section('appendix', '이렇게 계산했습니다', report.appendix())
    document = f'''<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>사업 아이디어 시뮬레이션 결과 리포트</title>
  <style>{CSS}</style>
</head>
<body id="top">
<a class="skip" href="#report">본문으로 건너뛰기</a>
<header class="hero">
  <div class="shell">
    <p class="honesty">{HONESTY}</p>
    <h1>239개 아이디어가 한국 시장에서 18개월을 겨뤘다. 끝까지 남은 3개</h1>
    <p class="hero-note">사업 아이디어 시뮬레이션 결과 리포트 · CP4 최종 비교</p>
    {sources((PLAN, '평가 계획'), (SCREENING, '원본과 한국화 선별표'), (RANKING, '최종 비교'))}
  </div>
</header>
<nav class="jump" aria-label="보고서 목차"><ul class="shell">{nav}</ul></nav>
<main class="shell" id="report">{sections}</main>
<footer class="shell"><a href="#top">맨 위로 돌아가기</a></footer>
</body>
</html>
'''
    if re.search(r'\bNaN\b', document):
        raise ValueError('결과 HTML에 비유한 값 표기가 있습니다.')
    path = ROOT / 'report/index.html'
    path.write_text(document, encoding='utf-8')
    print(f'{path.relative_to(ROOT)} | Plotly {report.charts.count}')


if __name__ == '__main__':
    build()
