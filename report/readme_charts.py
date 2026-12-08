"""README용 PNG를 생성한다 (`python -m report.readme_charts`)."""

from collections import Counter, defaultdict

import plotly.graph_objects as go

from report import build as report


OUTPUT = report.ROOT / 'docs/img'
SUMMARY_SCENARIO = '300000000_A'
GRID = '#e5ebef'


def export(filename, figure, title, subtitle, x='', y='', height=470):
    figure.update_layout(
        template='plotly_white',
        width=1200,
        height=height,
        font=dict(family='Malgun Gothic', size=19, color=report.INK),
        title=dict(text=f'{title}<br><sup>{subtitle}</sup>', x=0.04, y=0.90, yanchor='top', font_size=27),
        margin=dict(l=65, r=75, t=125, b=80),
        legend=dict(orientation='h', x=0, y=1.02, xanchor='left', yanchor='bottom'),
        xaxis=dict(title=x, automargin=True, gridcolor=GRID, zerolinecolor='#9baab5'),
        yaxis=dict(title=y, automargin=True, gridcolor=GRID, zerolinecolor='#9baab5'),
    )
    figure.write_image(OUTPUT / filename, scale=2)
    print(filename)


def count_chart(filename, labels, values, title, subtitle):
    figure = go.Figure(go.Bar(
        x=values, y=labels, orientation='h', marker_color=report.NEUTRAL,
        text=[f'{n:,}개' for n in values], textposition='outside', cliponaxis=False,
    ))
    figure.update_xaxes(range=[0, max(values) * 1.17], visible=False)
    figure.update_yaxes(autorange='reversed')
    export(filename, figure, title, subtitle, height=425)


def funnel(screen, shortlist, top):
    stages = []
    if screen:
        stages.extend([
            ('원본 아이디어', sum(r['is_variant'] == '0' for r in screen)),
            ('한국화 변형 포함', len(screen)),
            ('팀 제약 통과', sum(r['team_verdict'] == '통과' for r in screen)),
        ])
    if shortlist:
        stages.append(('본선 시뮬레이션', len(shortlist)))
    if top:
        stages.append(('최종 검증 후보', len(top)))
    if len(stages) >= 2:
        labels, values = zip(*stages, strict=True)
        title = (f'원본 {values[0]}개에서 최종 검증 후보 {len(top)}개를 골랐다'
                 if screen and top else '단계별로 남은 아이디어 수')
        count_chart('funnel.png', labels, values, title, '아이디어 선별 과정')
        return True
    return False


def probability_chart(filename, rows, colors, field, title, subtitle):
    pairs = [(row, report.num(row.get(field))) for row in rows]
    pairs = [(row, value) for row, value in pairs if value is not None]
    if not pairs:
        return False
    if field == 'primary_paid_by_month3':
        leader, rate = max(pairs, key=lambda pair: pair[1])
        title = f'{leader["name"]}의 3개월 내 첫 입금 비율이 {rate:.0%}로 가장 높았다'
    figure = go.Figure(go.Bar(
        x=[100 * value for _, value in pairs], y=[row['name'] for row, _ in pairs],
        marker_color=[colors.get(row['id'], report.NEUTRAL) for row, _ in pairs],
        text=[f'{value:.0%}' for _, value in pairs],
        textposition='outside', orientation='h', cliponaxis=False,
    ))
    figure.update_xaxes(range=[0, 112], ticksuffix='%', dtick=25)
    figure.update_yaxes(autorange='reversed')
    export(filename, figure, title, subtitle, height=405)
    return True


def monthly_survival(top, colors):
    figure = go.Figure()
    stop_counts = Counter()
    for row in top:
        runs = report.load_runs(row['id'])
        if not runs:
            continue
        stops = [log[-1]['month'] for _, log in runs if log[-1]['failed']]
        stop_counts.update(stops)
        months = [0, *report.MONTHS]
        survival = [100 * (len(runs) - sum(stop <= month for stop in stops)) / len(runs)
                    for month in months]
        figure.add_scatter(
            x=months, y=survival, name=row['name'], mode='lines+markers',
            line=dict(color=colors[row['id']], width=3, shape='hv'),
            marker=dict(size=(8, 13, 9)[len(figure.data)],
                        symbol=('circle', 'circle-open', 'diamond')[len(figure.data)]),
        )
    if not figure.data:
        return False
    figure.update_xaxes(dtick=2, range=[-0.3, 18.3])
    figure.update_yaxes(ticksuffix='%', range=[-4, 106])
    title = (f'운영 중단은 {stop_counts.most_common(1)[0][0]}개월째에 가장 많았다'
             if stop_counts else '모든 실행이 마지막 달까지 운영을 이어갔다')
    export('survival.png', figure, title,
           'CP3 참고 실험 · 시작 자본 1억 원 · 급여 A · 지원금 신청 허용',
           x='시작 후 개월', y='운영 지속 비율')
    return True


def top_mrr(summary, colors):
    scores = defaultdict(list)
    for row in summary:
        if row['policy'] == 'rule' and report.num(row.get('sim_score')) is not None:
            scores[row['id']].append(float(row['sim_score']))
    selected = [row for row in summary if row['policy'] == 'rule'
                and row['scenario'] == SUMMARY_SCENARIO and row['id'] in scores]
    selected.sort(key=lambda row: -report.mean(scores[row['id']]))
    bands = []
    for row in selected[:10]:
        bounds = [report.num(row.get(f'mrr_18_p{p}')) for p in (10, 50, 90)]
        if None not in bounds:
            bands.append((row['name'].split(' · ')[0], [value / 10_000 for value in bounds],
                          colors.get(row['id'], report.NEUTRAL)))
    if not bands:
        return False
    names, bounds, palette = zip(*bands, strict=True)
    figure = go.Figure(report.range_trace(names, bounds, palette, '만 원'))
    figure.data[0].marker.size = 12
    figure.update_yaxes(autorange='reversed')
    leader, values, _ = max(bands, key=lambda band: band[1][1])
    export('top10_mrr.png', figure, f'{leader}의 월 구독 매출 중앙값이 약 {values[1]:,.0f}만 원으로 가장 높았다',
           'CP3 기본 비교 상위 후보 · 시작 자본 3억 원 · 18개월째 · 점은 중앙값, 선은 P10~P90',
           x='매달 들어오는 구독 매출 (만 원)', height=650)
    return True


def sensitivity(top, colors):
    tested = defaultdict(dict)
    names = {row['id']: row['name'] for row in top}
    for row in report.read_csv(report.SENSITIVITY):
        tested[row['id'], row['parameter']][report.num(row['multiplier'])] = report.num(row['delta_sim'])
    keys = [key for key, _ in tested]
    for key in dict.fromkeys([*names, *keys]):
        factors = {field: (points[0.7], points[1.3]) for (idea, field), points in tested.items()
                   if idea == key and all(points.get(factor) is not None for factor in (0.7, 1.3))}
        if not factors:
            continue
        labels = {'price': '가격', 'conversion_calibration': '유료 전환율 보정', 'churn': '고객 이탈률',
                  'cac': '고객 획득 단가', 'mvp': '초기 제품 구축 기간'}
        fields = sorted(factors, key=lambda field: abs(factors[field][1] - factors[field][0]))
        figure = go.Figure()
        for index, (label, color) in enumerate((
            ('30% 감소', report.NEUTRAL), ('30% 증가', colors.get(key, report.PALETTE[0])),
        )):
            figure.add_bar(y=[labels.get(field, field) for field in fields],
                           x=[factors[field][index] for field in fields],
                           name=label, marker_color=color, orientation='h')
        figure.update_layout(barmode='group')
        driver = labels.get(fields[-1], fields[-1])
        export('tornado.png', figure, f'{names.get(key, key)}의 점수는 {driver}에 가장 민감했다',
               'CP3 민감도 실험 · 한 번에 한 가지 가정만 변경', x='기준 대비 비교점수 변화 (점)')
        return True
    return False


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    ranking = sorted(report.read_csv(report.RANKING), key=lambda row: int(row['rank']))
    top = ranking[:3]
    colors = {row['id']: color for row, color in zip(top, report.PALETTE)}
    screen = report.read_csv(report.SCREENING)
    shortlist = report.read_csv(report.SHORTLIST)
    summary = report.read_csv(report.SUMMARY)
    count = sum([
        funnel(screen, shortlist, top),
        probability_chart('first_payment.png', top, colors, 'primary_paid_by_month3',
                          '3개월 안에 첫 입금이 있었던 비율', 'CP4 최종 팀 조건 · 매출 주도'),
        monthly_survival(top, colors),
        top_mrr(summary, colors),
        sensitivity(top, colors),
    ])
    if count < 3 and top:
        count += probability_chart('survival_at_18.png', top, colors, 'primary_survival_prob',
                                   '18개월 운영 지속 비율', 'CP4 최종 팀 조건 · 매출 주도')
        count += probability_chart('first_payment_grant.png', top, colors, 'secondary_first_revenue_prob',
                                   '첫 입금이 있었던 비율', 'CP4 최종 팀 조건 · 초기창업패키지 신청 허용')
    if count < 3 and summary:
        sample = [r for r in summary if r['policy'] == 'rule' and r['scenario'] == SUMMARY_SCENARIO][:10]
        count += probability_chart('cp3_survival_at_18.png', sample, colors, 'survival_prob',
                                   '18개월 운영 지속 비율', 'CP3 참고 실험 · 시작 자본 3억 원 · 급여 A')
        count += probability_chart('cp3_first_payment.png', sample, colors, 'first_revenue_prob',
                                   '첫 입금이 있었던 비율', 'CP3 참고 실험 · 시작 자본 3억 원 · 급여 A')
    if count < 3 and screen:
        for filename, field, title in (
            ('screening_constraints.png', 'team_verdict', '팀 제약 판정'),
            ('screening_regulation.png', 'T2', '규제 부담 판정'),
            ('screening_remote.png', 'T3', '원격 판매·운영 판정'),
        ):
            labels = ('통과', '조건부', '탈락')
            counts = [sum(row.get(field) == label for row in screen) for label in labels]
            if any(counts):
                count_chart(filename, labels, counts, title, 'CP1 선별표 · 판정별 후보 수')
                count += 1
    if count < 3:
        raise SystemExit('차트 3개를 만들기에 입력 CSV가 부족합니다.')


if __name__ == '__main__':
    main()
