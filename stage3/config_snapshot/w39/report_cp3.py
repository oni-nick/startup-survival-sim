"""CP3 집계에서 한국어 검토 보고서를 만든다."""

from collections import Counter, defaultdict

import pyarrow.parquet as pq

from sim.schema import load_inputs

from stage3.config_snapshot.w39.run_cp3 import (
    BENCHMARKS, CAUSES, FACTORS, MULTIPLIERS, PLAN, POLICIES, RUNS, SCENARIOS,
    SNAPSHOT, STAGE, STEPS, aggregate, average, bars, collect, markdown, mrr, ranking, score, write_csv,
)


LABEL = {'rule': '단순 규칙', 'playbook': '전문가 플레이북', 'oracle': '오라클'}
QUESTIONS = {
    'conversion_calibration': '상담·체험에 들어온 고객 중 당월에 유료 주문한 비율과 결제 결정권을 확인한다.',
    'price': '이 가격에 승인할 구매 예산과 할인 없이 결제하는 조건을 확인한다.',
    'cac': '첫 유료 계약까지 채널별 광고비와 영업 시간을 합산한다.',
    'churn': '유료 고객이 한 달 뒤 재결제한 비율과 해지 전 운영 불편을 확인한다.',
    'mvp': '실제 데이터와 승인 절차를 갖춘 첫 유료 사용까지 걸린 기간과 필수 연동을 확인한다.',
}


def section(title, intro, table):
    return f'## {title}\n\n{intro}\n\n{table}'


def paid_until(log, month):
    return {key: sum(row[key] for row in log if row['month'] <= month)
            for key in ('collections', 'grant_income', 'ad_spend', 'wage',
                        'social_insurance', 'retirement_reserve')}


def matched_policy_gap(pairs):
    reversals = [row for row in pairs if row['lower_only_survives']]
    if reversals:
        comparison = max(reversals, key=lambda row: row['lower_only_survives'])
        failed_key, alive_key = 'stronger', 'baseline'
    else:
        comparison = max(pairs, key=lambda row: row['delta_survivors'])
        failed_key, alive_key = 'baseline', 'stronger'
    fail_policy, live_policy = (comparison[key] for key in (failed_key, alive_key))
    reports = {"collections": "매출 회수액", "grant_income": "지원금 입금액", "ad_spend": "광고비",
               "wage": "급여", "social_insurance": "사회보험료", "retirement_reserve": "퇴직충당금"}
    for rep in range(10):
        logs = []
        for policy in (fail_policy, live_policy):
            directory = RUNS / comparison['id'] / comparison['scenario'] / policy
            logs.append(pq.read_table(directory / f'run_{rep}.parquet').to_pylist())
        failed, alive = logs
        end = failed[-1]
        if end['cash'] < 0 and alive[-1]['month'] == 18 and alive[-1]['cash'] > 0:
            ledgers = [paid_until(log, end['month']) for log in logs]
            values = [(name, *(f'{ledger[key] / 10000:,.1f}' for ledger in ledgers))
                      for key, name in reports.items()]
            values.append(('해당 월 말 현금', f"{end['cash'] / 10000:,.1f}",
                           f"{alive[end['month'] - 1]['cash'] / 10000:,.1f}"))
            driver = max(reports, key=lambda key: abs(ledgers[0][key] - ledgers[1][key]))
            gap = (ledgers[0][driver] - ledgers[1][driver]) / 10000
            return (f"{comparison['id']} · {comparison['scenario']} · 반복 {rep}에서 "
                    f"{LABEL[fail_policy]} 정책의 현금은 {end['month']}개월 차에 소진됐고 "
                    f"{LABEL[live_policy]} 정책은 18개월을 생존했다. 그 달까지 두 원장의 차이가 가장 큰 항목은 "
                    f"**{reports[driver]}**이며, {LABEL[fail_policy]}에서 {gap:+,.1f}만원 차이가 났다. "
                    f"부검 원장에는 1차 원인으로 ‘{CAUSES[end['failure_cause']]}’가 기록됐다. "
                    "[월별 원장](runs/calibrated/) · [운영 정책](../sim/engine.py).\n\n"
                    + markdown(('누계 또는 월말 · 만원', LABEL[fail_policy], LABEL[live_policy]), values))
    return '두 정책 중 하나만 현금 소진을 피한 짝은 없었다.'


def report_sensitivity(changes, ranks):
    by_idea = defaultdict(list)
    for row in changes:
        by_idea[row['id']].append(row)
    display, interviews = [], []
    for idea in sorted(by_idea, key=ranks.get):
        for field, label in STEPS.items():
            tests = {row['multiplier']: row for row in by_idea[idea] if row['parameter'] == field}
            values = []
            for multiplier in MULTIPLIERS:
                row = tests[multiplier]
                values.append(f"{row['rank']}위 ({row['delta_sim']:+.2f})")
            display.append((idea, ranks[idea], label, *values))
            inversions = [(multiplier, tests[multiplier]['flips']) for multiplier in MULTIPLIERS
                          if tests[multiplier]['flips']]
            if inversions:
                peers = ' · '.join(f'{multiplier - 1:+.0%}에서 {ids}' for multiplier, ids in inversions)
                interviews.append((idea, label, peers, QUESTIONS[field]))
    leaders = sorted(((label, max(abs(row['delta_sim']) for row in changes if row['parameter'] == field))
                      for field, label in STEPS.items()), key=lambda pair: -pair[1])
    largest = max(changes, key=lambda row: abs(row['delta_sim']))
    linked = '[민감도 CSV](config_snapshot/w39/sensitivity.csv)'
    impact = ('변수별 최대 절대 평균 Sim 변화는 ' +
              ', '.join(f'{label} {value:.2f}점' for label, value in leaders) + '이다. ' +
              f"가장 크게 움직인 조건은 {largest['id']}의 {STEPS[largest['parameter']]} "
              f"{largest['multiplier'] - 1:+.0%}다. 평균 Sim {largest['delta_sim']:+.2f}점, "
              f"평균 생존율 {largest['delta_survival_pp']:+.1f}%p, 9개 시나리오의 "
              f"18개월 MRR 중앙값 평균 {largest['delta_mrr_mean_median_krw'] / 10000:+,.1f}만원이 변했다. {linked}.")
    table = section('상위 후보 단일 변수 민감도',
                    f'상위 5개 후보에서 한 후보의 변수 하나만 ±30% 변경했다. 같은 반복·시드를 쓰고 시나리오별 '
                    f'정규화를 30개 전체에서 다시 계산했다. 괄호는 평균 Sim 변화다. 가격 시험은 카드의 표시 가격, '
                    f'CAC 시험은 모든 채널의 삼각분포, 이탈률·MVP 시험은 각각 삼각분포 전체를 바꿨다. '
                    f'이탈률·전환계수 상한은 1이다. [계획 3-5]({PLAN}#3-5-민감도-분석) · {linked}.',
                    markdown(('ID', '기준 순위', '변수', '−30%', '+30%'), display))
    interview = section('실제 고객 인터뷰로 확인할 가정',
                        f'기준과 비교해 해당 후보와 다른 후보의 점수 순서가 뒤집힌 경우를 모두 적었다. '
                        f'점수가 같아 ID 순으로만 달라진 경우는 제외했다. {linked}.',
                        markdown(('ID', '가정', '순서가 뒤집힌 상대 ID', '확인할 내용'), interviews)
                        if interviews else '순서가 뒤집힌 변수는 없었다.')
    return '\n\n'.join((table, impact, interview))


def focal_diagnostics(idea, primary, means, ranks, adjustments):
    """같은 후보와 시드를 써서 가장 큰 순위 변화의 입력을 확인한다."""
    bundle = load_inputs(SNAPSHOT / 'ideas_calibrated' / f'{idea}.yaml', SNAPSHOT)
    original = [row for row in primary if str(row['id']) == idea]
    by_scenario = {row['scenario']: row for row in original}
    comparisons = [('지정 충격 제거', bundle, {'shocks': ()})]
    adjustment = adjustments.get(idea)
    if adjustment and adjustment['old'] != adjustment['new']:
        old_card = bundle[0].model_copy(update={'conversion_calibration': adjustment['old']})
        comparisons.append(('기존 카드 계수', (old_card, *bundle[1:]), {}))
    display = [('보정 기준', ranks[idea], f'{means[idea]:.2f}',
                f"{average(original, 'survival_prob'):.1%}",
                f"{average(original, 'mrr_18_p50') / 10000:,.1f}",
                f"{average(original, 'min_cash_p10') / 10000:,.1f}")]
    for label, modified, settings in comparisons:
        runs = {scenario: collect(modified, scenario, 'rule', 0,
                                  by_scenario[scenario.key]['reps'], **settings)
                for scenario in SCENARIOS}
        tested = aggregate(modified[0], 'rule', runs)
        universe = [row.copy() for row in primary if str(row['id']) != idea] + tested
        score(universe)
        next_means, next_ranks = ranking(universe)
        display.append((label, next_ranks[idea], f'{next_means[idea]:.2f}',
                        f"{average(tested, 'survival_prob'):.1%}",
                        f"{average(tested, 'mrr_18_p50') / 10000:,.1f}",
                        f"{average(tested, 'min_cash_p10') / 10000:,.1f}"))
    write_diagnostic_values = [
        dict(condition=label, rank=rank, mean_sim=sim, survival=survival, mrr_median_mean_manwon=mrr_value,
             min_cash_p10_mean_manwon=cash) for label, rank, sim, survival, mrr_value, cash in display
    ]
    write_csv(SNAPSHOT / 'rank_diagnostics.csv', write_diagnostic_values)
    largest = max(display[1:], key=lambda row: abs(float(row[2]) - means[idea]))
    difference = float(largest[2]) - means[idea]
    direction = '상승' if difference > 0.005 else '하락' if difference < -0.005 else '변화 없음'
    return (
        f'{idea}만 아래 조건으로 다시 실행해 같은 시드와 반복에서 영향을 비교했다. '
        f'지정 충격을 제거한 조건에도 자발 충격과 W48의 수요 처리는 유지했다. '
        f'다른 후보의 결과를 유지한 상태에서 Sim을 다시 정규화했다. '
        f'비교한 항목 중 평균 Sim 변화가 가장 큰 조건은 **{largest[0]}**이며 '
        f'변화는 {difference:+.2f}점({direction})이다. '
        f'[순위 변화 확인 CSV](config_snapshot/w39/rank_diagnostics.csv).\n\n'
        + markdown(('재실행 조건', '순위', '평균 Sim', '평균 생존', 'MRR 중앙값 평균(만원)',
                    '최저 현금 P10 평균(만원)'), display)
    )


def write_report(rows, previous, grid, changes, failures, pairs, adjustments):
    primary = [row for row in rows if row['policy'] == 'rule']
    means, ranks = ranking(primary)
    old_means, old_ranks = ranking(previous)
    order = sorted(ranks, key=ranks.get)
    by_idea = defaultdict(list)
    for row in primary:
        by_idea[str(row['id'])].append(row)
    ref = '100000000_A'
    reference = {str(row['id']): row for row in primary if row['scenario'] == ref}
    higher_capital = {str(row['id']): row for row in primary if row['scenario'] == '300000000_A'}
    config = '[실행 설정과 출처](config_snapshot/w39/execution.yaml)'
    short = '[보정 요약 CSV](summary.csv)'
    rules = [row for row in rows if row['policy'] == 'rule']
    summary = [
        '# CP3 · 보정 재실행과 민감도',
        f"평균 Sim 상위 후보는 {' → '.join(f'{idea} {reference[idea]["name"]}' for idea in order[:5])}다. "
        f'단순 규칙의 9개 자본·급여 조합에 같은 가중치를 두었다. '
        f'후보별 현금 생존과 반복매출 분포는 시나리오별로 달라진다. {short}.',
        '## 실행 조건',
        f'후보 30개, 초기 자본·급여 조합 9개, 기간 18개월을 대상으로 '
        f'단순 규칙·전문가 플레이북·오라클 정책의 요약 {len(rows):,}행을 작성했다. '
        f'단순 규칙은 처음 30회와 50회 생존율 격차가 한 조합에서라도 3%p를 넘으면 해당 후보의 '
        f'모든 조합을 100회로 늘렸다. 규칙 {sum(row["reps"] for row in rules):,}회와 '
        f'플레이북·오라클 각 {sum(row["reps"] for row in rows if row["policy"] == "oracle"):,}회에서 '
        f'아이디어별 난수와 반복별 공통 난수를 사용했다. [계획 3-2]({PLAN}#3-2-몬테카를로-설정) · {config}.',
        '세 정책에 W48의 공통 충격을 같은 순서로 적용했다. 시작 시점과 기간은 추정이다. '
        '4개월 차부터 3개월간 침체가 전환을 30% 낮추고 예상 CAC를 40% 높인다. '
        '7개월 차부터 플랫폼 무료 기능 진입이 전환에 카드 공통 환경의 배수 0.7을 적용한다. '
        '10개월 차부터 3개월간 기본 예산 비중 최대 채널의 단가가 2배가 된다. '
        '자발 충격과 지원금, 출시 후 피벗 규칙도 엔진 설정을 따른다. '
        '[W48 충격 일정](../sim/policy_check.py) · [충격 규칙](../sim/extensions.py) · '
        '[환경 가정](config_snapshot/w39/params/korea_env.yaml).',
        f'보정 제안이 있는 카드에 패널의 제안값을 그대로 적용했다. 패널의 구매 의향과 관측한 모델 전환율은 '
        f'추정이다. 나머지 카드는 기존 전환계수를 사용했다. 아래 표의 전환계수는 구매 원확률에 적용한다. {config}.',
        markdown(('ID', '패널÷모델 전환율', '기존 계수', '적용 계수', '패널'),
                 [(idea, f"{data['ratio']:.3f}", f"{data['old']:.3f}", f"{data['new']:.3f}",
                   f'[응답](panel/{idea}.json)') for idea, data in adjustments.items()]),
        '국내 공통 계수를 추정할 때 필요한 동등한 분모와 관측 기간의 자료를 확보하지 못했다. '
        'ChartMogul은 리드·무료 가입 이후의 누적 결제를, RevenueCat은 앱 구독 체험을, '
        'Plan AI는 온보딩을 바꾼 단일 SaaS 사례를 집계한다. 이 자료들은 후보군의 상담·체험 이후 당월 유료 주문율과 '
        '직접 맞추기 어렵다. 계획의 대체 계수 0.3·0.5·0.7을 추정으로 사용했다. '
        + ' · '.join(f'[{name}]({url})' for name, url in BENCHMARKS.items())
        + f' · [계획 2-3]({PLAN}#2-3-고객-에이전트-세그먼트--페르소나).',
    ]

    summary.append(section('후보별 MRR 분포와 생존',
                           f'급여 A의 규칙 정책에 해당한다. MRR은 만원 단위의 P10 / P50 / P90이다. '
                           f'폐업한 반복은 이후 MRR을 0으로 집계했다. 생존 막대는 10칸으로 반올림했고, '
                           f'앞의 숫자가 실제 생존율이다. 평균 Sim과 1차 순위는 전체 9개 조합을 사용한다. '
                           f'{short} · [1차 요약](summary_v1.csv).',
                           markdown(('순위', 'ID', '후보', '평균 Sim', '1차 순위', '1억원 12개월 MRR',
                                     '1억원 18개월 MRR', '1억원 생존', '3억원 18개월 MRR', '3억원 생존'),
                                    [(ranks[idea], idea, reference[idea]['name'], f'{means[idea]:.2f}', old_ranks[idea],
                                      mrr(reference[idea], 12), mrr(reference[idea], 18),
                                      bars(reference[idea]['survival_prob']), mrr(higher_capital[idea], 18),
                                      bars(higher_capital[idea]['survival_prob'])) for idea in order])))
    summary.append(section('자본·급여 조합별 생존',
                           f'각 시나리오에서 후보 30개의 정책별 생존율을 단순 평균했다. 플레이북과 오라클은 '
                           f'규칙 정책보다 표본이 작다. 급여 C에서는 창업자 급여를 0원으로 두므로 같은 초기 자본이라도 '
                           f'다른 급여 조합보다 현금 소진이 늦어질 수 있다. '
                           f'{short} · [급여 가정](config_snapshot/w39/params/korea_env.yaml).',
                           markdown(('자본(억원) · 급여', *(LABEL[policy] for policy in POLICIES)),
                                    [(f'{scenario.capital / 100_000_000:g} · {scenario.salary}',
                                      *(bars(average([row for row in rows if row['scenario'] == scenario.key and
                                                      row['policy'] == policy], 'survival_prob'))
                                        for policy in POLICIES)) for scenario in SCENARIOS])))

    counts = {policy: Counter() for policy in POLICIES}
    for row in failures:
        counts[row['policy']][row['cause']] += row['count']
    causes = sorted(CAUSES, key=lambda key: -counts['rule'][key])
    format_cause = lambda counter, cause: (
        f'{counter[cause]:,} ({counter[cause] / max(1, counter.total()):.1%})')
    summary.append(section('실패 원인 부검',
                           '아래 비중의 분모는 정책별 현금 소진 반복 수다. 규제, 회수 지연 등 신호가 함께 '
                           '나타날 수 있으며 표는 규칙 기반 부검의 1차 분류만 합산했다. 요약 CSV의 '
                           '`worst_failure_cause`는 최저 현금 하위 10% 반복만 사용한다. '
                           '[실패 집계](config_snapshot/w39/failure_counts.csv) · [분류 규칙](../sim/extensions.py).',
                           markdown(('1차 원인', *(LABEL[policy] for policy in POLICIES)),
                                    [(CAUSES[cause], *(format_cause(counts[policy], cause)
                                                       for policy in POLICIES)) for cause in causes]
                                    + [('실패 합계', *(f'{counts[policy].total():,}' for policy in POLICIES))])))

    grid_display = []
    for factor in FACTORS:
        subset = [row for row in grid if row['conversion_calibration'] == factor]
        top = sorted({str(row['id']): int(row['rule_rank_9_scenarios']) for row in subset}.items(),
                     key=lambda pair: pair[1])[:5]
        grid_display.append((factor, ' → '.join(idea for idea, _ in top),
                             f"{average(subset, 'survival_prob'):.1%}",
                             f"{average(subset, 'mrr_18_p50') / 10000:,.1f}"))
    summary.append(section('공통 전환계수 점검',
                           '조건마다 모든 카드의 구매계수를 표의 값으로 설정해 패널별 차등을 잠시 제거했다. '
                           '각 조건에서 30개 후보·9개 조합을 같은 50개 규칙 시드로 비교했다. '
                           'MRR은 각 후보·조합의 18개월 중앙값을 평균했다. '
                           '[공통 전환계수 실행 CSV](config_snapshot/w39/calibration_grid.csv).',
                           markdown(('공통 계수(추정)', '상위 5개 ID', '평균 생존', '평균 MRR 중앙값(만원)'),
                                    grid_display)))

    summary.append(report_sensitivity(changes, ranks))
    focal = max(order, key=lambda idea: abs(old_ranks[idea] - ranks[idea]))
    ref_new = reference[focal]
    gap_rows = [row for row in pairs if row['delta_survivors'] < 0]
    summary += [
        '## 직관과 다른 결과',
        f"1차 대비 순위 이동이 가장 큰 후보는 {focal} {ref_new['name']} "
        f"({old_ranks[focal]}위 → {ranks[focal]}위)다. 평균 Sim은 {old_means[focal]:.2f}점에서 "
        f"{means[focal]:.2f}점으로 움직였다. 평균 순위는 현금 생존, 상대 정규화, "
        f"공통 충격과 W48 수요 처리의 영향을 함께 받는다. "
        f"[1차 요약](summary_v1.csv) · {short}.",
        focal_diagnostics(focal, primary, means, ranks, adjustments),
        f'각 비교의 첫 10개 시드를 짝지으면 2개 정책 비교 전체에서 하위 정책의 생존율이 더 높은 '
        f'후보·시나리오·비교가 {len(gap_rows)}개다. [짝지은 정책 집계](config_snapshot/w39/policy_paired.csv).',
        matched_policy_gap(pairs),
        '합성 응답과 엔진 값은 후보 간 우선순위와 인터뷰 가정을 정하는 데 사용한다. 순위와 매출 분포는 '
        '카드의 지불의사와 경쟁·현금 흐름 가정에 조건부다. [합성 고객 사용 범위](' + PLAN +
        '#b-신뢰도를-높이는-장치-7가지).',
    ]
    temporary = STAGE / 'report.tmp'
    temporary.write_text('\n\n'.join(summary) + '\n', encoding='utf-8')
    temporary.replace(STAGE / 'report.md')




