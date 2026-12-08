"""아이디어 하나의 주간 정밀 시뮬레이션을 월 단위로 저장하고 재개한다."""

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

from yaml import YAMLError

from sim.deep import llm
from sim.deep.agents import ARTIFACT_LABELS, rule_artifacts, synthetic_panel
from sim.deep.calendar import CALENDAR_SOURCE, month_weeks, offset_month
from sim.deep.engine import (apply_action, execute_week, initial_state, market_conditions,
                             observed, rng_for, sample_inputs)
from sim.deep.storage import file_lock, json_text, read_json, write_json, write_text
from sim.engine import Scenario, decide, get_allocation, sample_environment
from sim.schema import Action, load_inputs

ROOT = Path(__file__).resolve().parents[1]
START = (2027, 1)
MAX_MONTHS = 18
NOTE_LIMIT = 2000
EVENT_LIMIT = 10
PLAN_SOURCE = '../../plan/execution_plan.md#:~:text=운영%20현실성'
MAJOR_EVENTS = {'downturn', 'channel_cost_shock', 'regulation', 'platform_free', 'feature_copy',
                'price_cut', 'pivot', 'hire_start', 'grant_received', 'burnout'}


def model_json(client, role, context, request, fallbacks, validator):
    prompt = f'{request}\n\n입력 자료:\n{json_text(context)}'
    try:
        text = client.call(role, prompt).strip()
        if text.startswith('```') and text.endswith('```'):
            text = text.split('\n', 1)[-1].removesuffix('```').strip()
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError('JSON 객체 필요')
        return validator(data)
    except llm.Unavailable as error:
        fallbacks.append({'role': role, 'reason': str(error)})
    except (ValueError, TypeError):
        fallbacks.append({'role': role, 'reason': 'LLM 응답 형식 오류'})
    return {}


def text_fields(data, fields, limit):
    result = {}
    for key in fields:
        if key not in data:
            continue
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError('본문이 필요합니다')
        result[key] = data[key].strip()[:limit]
    if not result:
        raise ValueError('지정된 필드가 없습니다')
    return result


def validate_action(card, base, data):
    updates = data.get('action', {})
    if not isinstance(updates, dict):
        raise ValueError('운영 결정은 JSON 객체여야 합니다')
    merged = base.model_dump() | updates
    action = Action.model_validate(merged)
    amounts = [action.price_krw_month, action.ad_budget_krw, *(action.channel_budgets_krw or {}).values()]
    if any(amount is not None and amount > 10**12 for amount in amounts) or (action.price_multiplier or 1) > 5:
        raise ValueError('모의 운영 결정의 가격 또는 예산 상한을 초과했습니다')
    if action.pivot_segment and action.pivot_segment not in {s.name for s in card.segments}:
        raise ValueError('카드에 없는 고객군')
    channels = {c.name for c in card.channels}
    if (action.pivot_channel and action.pivot_channel not in channels
            or set(action.channel_budgets_krw or {}) - channels):
        raise ValueError('카드에 없는 채널')
    return action


def rule_action(card, book, state, month, env):
    dashboard = observed(state, card) | state['dashboard']
    # 플레이북은 무한 런웨이 비교를 지원하지만 JSON 상태에는 null을 저장한다.
    if dashboard['runway'] is None:
        dashboard['runway'] = math.inf
    can_pivot = state['launched'] and month % 3 == 0 and not state['pivot_hours']
    return decide(card, book, dashboard | {'month': month}, env, can_pivot)


def product_context(card):
    return dict(id=str(card.id), name=card.name, korea_version=card.korea_version,
                segments=[segment.name for segment in card.segments],
                channels=[channel.name for channel in card.channels],
                pricing_model=card.pricing.model)


def decision_context(card, state, month, dashboard, base):
    return dict(product=product_context(card), month=month, dashboard=dashboard,
                team_note=state['team_note'], playbook=base.model_dump())


def board_text(card, month, year, month_of_year, metrics, decision, panel, fallbacks, weeks, events):
    lines = [f'# {card.name} {month:02d}개월 차 이사회', '',
             f'모의 기간 {year}-{month_of_year:02d} · 금액 단위 원', '',
             '## 관측 지표', '',
             '| 항목 | 값 |', '| --- | ---: |']
    labels = {'cash': '기말 현금', 'mrr': '월 반복매출', 'revenue': '당월 매출', 'collections': '당월 회수',
              'accounts_receivable': '미수금', 'customers': '고객', 'purchases': '신규 구매',
              'churn': '이탈', 'net_cash_flow': '순현금흐름', 'delayed_cs_hours': '미처리 고객지원 시간'}
    lines.extend(f'| {label} | {metrics[key]:,.2f} |' for key, label in labels.items())
    lines.extend(['', f'지표 출처는 이 실행의 주간 로그와 월별 상태입니다. [주간 기록](../weeks.jsonl)',
                  '', '## 운영 결정과 위험', ''])
    if decision.get('rule') is not None:
        lines.append(f'- 적용 플레이북 규칙 {decision["rule"]}. [플레이북](../../../../sim/playbooks/{card.id}.yaml)')
    if weeks:
        action = decision['action']
        allocation = decision['allocation']
        shares = (f'개발 {allocation["development"]:.0%}, 영업 {allocation["sales"]:.0%}, '
                  f'마케팅 {allocation["marketing"]:.0%}, 지원 {allocation["support"]:.0%}')
        lines.append(f'- 시간 배분 {shares}. 가격 {metrics["price_krw_month"]:,.0f}원. '
                     f'채용 요청 {action["hire"]}명. [월별 상태](../checkpoints/month_{month:02d}.json)')
    if panel is not None:
        lines.append(f'- 합성 패널 전환 배수 {panel["multiplier"]:.3f} (추정). '
                     f'[산출물과 패널 반응](../artifacts/month_{month:02d}.md)')
    event_labels = {'launch': '출시', 'failure': '현금 소진', 'burnout': '과부하에 따른 생산성 저하',
                    'downturn': '수요 둔화', 'channel_cost_shock': '채널 비용 상승',
                    'regulation': '규제 사건', 'platform_free': '플랫폼 무료 기능 등장',
                    'feature_copy': '경쟁사 기능 모방', 'feature_copy_announced': '경쟁사 기능 모방 예고',
                    'price_cut': '경쟁사 가격 인하', 'new_entrant': '신규 경쟁사 진입', 'pivot': '피벗',
                    'hire_open': '채용 시작', 'hire_start': '합류', 'layoff': '추가 인원 감축',
                    'grant_preparation': '지원사업 신청 준비', 'grant_application': '지원사업 심사',
                    'grant_deadline_missed': '지원사업 마감 초과', 'grant_received': '지원금 유입',
                    'grant_agreement': '지원사업 협약', 'grant_reporting': '지원사업 보고'}
    if events:
        lines.append('- 주요 사건 ' + ', '.join(dict.fromkeys(event_labels.get(e['type'], e['type']) for e in events)))
    if metrics['failed']:
        lines.append('- 현금 소진으로 운영을 종료했습니다. 이후 월은 종료 상태를 기록합니다.')
    lines.extend(f'- {label}' for label in (decision.get('report'), decision.get('risk')) if label)
    phase_labels = {'board': '이사회', 'artifacts': '산출물', 'event': '사건 대응'}
    lines.extend(f'- {phase_labels[item["role"]]}에 플레이북 적용 ({item["reason"]}).' for item in fallbacks)
    lines.extend(['', '## 다음 주에 전달하는 팀 노트', '', decision['note'] or '운영 종료.', ''])
    return '\n'.join(lines)


def artifacts_text(artifacts, panel):
    lines = ['# 월간 영업·마케팅·고객지원 산출물', '', '모의 초안', '']
    for key, label in ARTIFACT_LABELS.items():
        lines.extend([f'## {label}', '', artifacts[key], ''])
    lines.extend(['## 합성 고객 반응', '',
                  f'추정 전환 배수 {panel["multiplier"]:.3f}. '
                  '[실행 계획](../../../../plan/execution_plan.md#:~:text=실제%20산출물)', '',
                  '| 페르소나 | 적합도 | 모의 반응 |', '| --- | ---: | --- |'])
    for item in panel['reactions']:
        lines.append(f'| {item["persona"]} | {item["score"]:.2f} | {item["reaction"]} |')
    return '\n'.join(lines) + '\n'


def simulate_month(state, card, personas, book, audience, samples, scenario, env, seed, month, client,
                   tips_recommended):
    year, month_of_year = offset_month(*START, month - 1)
    action = Action()
    matched = allocation = panel = artifacts = None
    weeks, events, fallbacks = [], [], []
    details = {}
    if not state['failed']:
        base, matched = rule_action(card, book, state, month, env)
        action = (validate_action(card, base, {'action': state['next_action']})
                  if state['next_action'] else base)
        market, blocked, regulation_cost, events = market_conditions(card, state, month, env, seed)
        large = [e for e in events if e['type'] in MAJOR_EVENTS]
        if large and state.get('event_reviews', 0) < EVENT_LIMIT:
            context = decision_context(card, state, month, state['dashboard'], action) | {'events': large}
            response = model_json(
                client, 'event', context,
                '관측된 사건에 대응한다. Action 스키마는 입력 playbook과 같다. '
                '변경 항목만 action 객체에 넣고 JSON으로 출력한다.',
                fallbacks, lambda data: {'action': validate_action(card, action, data)},
            )
            action = response.get('action', action)
            state['event_reviews'] = state.get('event_reviews', 0) + 1
        events.extend(apply_action(state, card, action, month, env, seed, tips_recommended))
        allocation = (action.allocation or get_allocation(state['launched'], env)).model_dump()
        artifacts = rule_artifacts(card, state['price'], state['target'])
        context = dict(product=product_context(card), month=month, draft=artifacts, dashboard=state['dashboard'],
                       team_note=state['team_note'])
        artifacts.update(model_json(
            client, 'artifacts', context,
            '역할별 초안을 검토한다. 운영·마케팅은 landing, ad, CEO·영업은 email, kakao, '
            '개발·지원은 support를 한국어로 작성한다. 초안의 가격·기능을 지킨다. '
            '개선한 문구를 해당 필드의 JSON 객체로 출력한다.',
            fallbacks, lambda data: text_fields(data, (key for key in ARTIFACT_LABELS if key != 'price_table'), NOTE_LIMIT),
        ))
        panel = synthetic_panel(artifacts, card, personas, state['price'])
        calendar_weeks = month_weeks(year, month_of_year)
        nominal_days = sum(len(week.days) for week in calendar_weeks)
        weekly_dashboard = state['dashboard']
        for week in calendar_weeks:
            row = execute_week(state, card, audience, action, scenario, env, samples, week, month,
                               len(week.days) / nominal_days, panel['multiplier'], market, blocked,
                               regulation_cost, seed)
            regulation_cost = 0.0
            row['plan']['previous_dashboard'] = weekly_dashboard
            weeks.append(row)
            weekly_dashboard = observed(state, card, weeks)
            events.extend(row['execution']['events'])
            if state['failed']:
                break
        state['payroll_due'] += state.pop('social_accrued', 0.0)
        state['withholding_due'] += state.pop('withholding_accrued', 0.0)
        if not state['failed']:
            late_events = [e for e in events if e['type'] in MAJOR_EVENTS and e not in large]
            metrics = observed(state, card, weeks)
            state['dashboard'] = metrics
            next_base, _ = rule_action(card, book, state, month + 1, env)

            def validate_board(data):
                result = text_fields(data, ('note', 'report', 'risk'), NOTE_LIMIT)
                if 'action' in data:
                    validate_action(card, next_base, data)
                    result['action'] = data['action']
                return result

            context = decision_context(card, state, month, metrics, next_base) | {'events': events}
            details = model_json(
                client, 'board', context,
                'CEO 이사회를 작성한다. 지표·의사결정 요약 report, 주요 위험 risk, 다음 주 팀 note를 '
                '한국어 JSON으로 작성한다. 변경이 필요하면 다음 달 playbook의 수정 필드만 action에 넣는다. '
                '수치는 입력에서 인용하고 가정은 추정으로 표시한다.',
                fallbacks, validate_board,
            )
            if late_events and state.get('event_reviews', 0) < EVENT_LIMIT:
                context['events'] = late_events
                revised = model_json(
                    client, 'event', context,
                    '최근 운영 사건이 다음 달 실행을 바꿔야 하면 입력 playbook의 수정 필드를 action에 담아 JSON 출력.',
                    fallbacks, lambda data: {'action': validate_action(
                        card, validate_action(card, next_base, {'action': details.get('action', {})}), data
                    ).model_dump(exclude_unset=False)},
                )
                details.update(revised)
                state['event_reviews'] = state.get('event_reviews', 0) + 1
    metrics = observed(state, card, weeks)
    if state['failed']:
        metrics['mrr'] = 0.0
    note = details.get('note')
    if note is None:
        note = (f'{month}개월 차 이사회. ' +
                ('현금 소진으로 운영 종료.' if state['failed'] else
                 '고객지원 대기를 줄이고 다음 기간에는 관측 지표에 일치하는 플레이북을 적용한다.'
                 if metrics['delayed_cs_hours'] else
                 '다음 기간에는 관측 지표에 일치하는 플레이북을 적용하고 전환과 현금 회수를 확인한다.'))
    state['team_note'] = note[:NOTE_LIMIT]
    state['dashboard'] = metrics
    state['next_action'] = details.get('action')
    decision = dict(rule=matched, note=state['team_note'], action=action.model_dump(), allocation=allocation,
                    report=details.get('report'), risk=details.get('risk'))
    board = board_text(card, month, year, month_of_year, metrics, decision, panel, fallbacks, weeks, events)
    return dict(month=month, state=state, weeks=weeks, board=board, events=events,
                artifacts=artifacts, panel=panel, fallbacks=fallbacks, decision=decision)


def publish_outputs(out, checkpoints, idea, seed, requested_months):
    for record in checkpoints:
        month = record['month']
        board = out / 'board' / f'month_{month:02d}.md'
        if not board.exists() or board.read_text(encoding='utf-8') != record['board']:
            write_text(board, record['board'])
        if record['artifacts'] is not None:
            path = out / 'artifacts' / f'month_{month:02d}.md'
            content = artifacts_text(record['artifacts'], record['panel'])
            if not path.exists() or path.read_text(encoding='utf-8') != content:
                write_text(path, content)
    write_text(out / 'weeks.jsonl', ''.join(json_text(week) + '\n' for record in checkpoints for week in record['weeks']))
    write_text(out / 'llm_fallbacks.jsonl', ''.join(
        json_text({'month': record['month']} | entry) + '\n'
        for record in checkpoints for entry in record['fallbacks']
    ))
    write_text(out / 'months.jsonl', ''.join(
        json_text({'month': record['month'], 'events': record['events']} | record['state']['dashboard']) + '\n'
        for record in checkpoints
    ))
    final = checkpoints[-1]['state']
    summary = final['dashboard'] | dict(id=idea, seed=seed, months=len(checkpoints),
                                       requested_months=requested_months, failure_month=final['failure_month'],
                                       survived=not final['failed'] and len(checkpoints) == requested_months,
                                       source_url=PLAN_SOURCE, calendar_sources=CALENDAR_SOURCE,
                                       is_estimate=True)
    write_json(out / 'summary.json', summary)
    return summary


def run(idea, seed, out, *, months=MAX_MONTHS, capital=100_000_000, salary='A',
        client=None, llm_budget=llm.RUN_LIMIT, cards_dir=ROOT / 'ideas', assets_dir=None,
        tips_recommended=False):
    idea = str(idea)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', idea):
        raise ValueError('아이디어 ID 형식이 올바르지 않습니다')
    if not 1 <= months <= MAX_MONTHS or seed < 0 or llm_budget < 0:
        raise ValueError('기간은 1~18개월이며 시드와 호출 예산은 음수가 아니어야 합니다')
    out = Path(out).resolve()
    card, personas, book = load_inputs(Path(cards_dir) / f'{idea}.yaml', assets_dir)
    if str(card.id) != idea:
        raise ValueError('파일명과 아이디어 카드 ID가 일치해야 합니다')
    scenario = Scenario(capital, salary)
    env = sample_environment(None, rng_for(seed, 0))
    fingerprint = hashlib.sha256(json_text(dict(
        card=card.model_dump(mode='json'), personas=[p.model_dump(mode='json') for p in personas],
        playbook=book.model_dump(mode='json') if book else None, env=env,
    )).encode('utf-8')).hexdigest()
    config = dict(version=1, id=idea, seed=seed, scenario=scenario.key, inputs_sha256=fingerprint,
                  tips_recommended=tips_recommended)
    if client is None:
        run_id = hashlib.sha256(json_text([str(out), config]).encode('utf-8')).hexdigest()
        client = llm.Client(run_id=run_id, llm_budget=llm_budget)
    audience, samples = sample_inputs(card, personas, scenario, seed, env)
    directory = out / 'checkpoints'
    with file_lock(out / '.run.lock'):
        paths = sorted(directory.glob('month_*.json'))
        records = []
        for month, path in enumerate(paths, 1):
            record = read_json(path)
            if record.get('config') != config or record.get('month') != month or path.name != f'month_{month:02d}.json':
                raise ValueError(f'체크포인트 설정 또는 순서 불일치 ({path.name})')
            records.append(record)
        if len(records) > months:
            raise ValueError('이미 완료된 개월 수보다 짧은 기간으로 재개할 수 없습니다')
        state = records[-1]['state'] if records else initial_state(card, audience, capital)
        result = None
        for month in range(len(records) + 1, months + 1):
            record = simulate_month(state, card, personas, book, audience, samples, scenario, env,
                                    seed, month, client, tips_recommended)
            record['config'] = config
            path = directory / f'month_{month:02d}.json'
            write_json(path, record)
            records.append(read_json(path))
            result = publish_outputs(out, records, idea, seed, months)
        return result if result is not None else publish_outputs(out, records, idea, seed, months)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--idea', required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--months', type=int, default=MAX_MONTHS, help='실행할 총 개월 수')
    parser.add_argument('--capital', type=int, default=100_000_000, help='시작 자본(원)')
    parser.add_argument('--salary', choices=('A', 'B', 'C'), default='A')
    parser.add_argument('--llm-budget', type=int, default=llm.RUN_LIMIT, help='이 실행의 로컬 Codex 호출 상한')
    parser.add_argument('--tips-recommended', action='store_true', help='팁스 운영사 투자·추천 요건을 충족한 가상 시나리오')
    args = parser.parse_args(argv)
    try:
        run(args.idea, args.seed, args.out, months=args.months, capital=args.capital,
            salary=args.salary, llm_budget=args.llm_budget, tips_recommended=args.tips_recommended)
    except (ValueError, OSError, YAMLError) as error:
        print(f'정밀 실행 실패 ({error})', file=sys.stderr)
        return 1
    print(f'정밀 실행 결과를 저장했습니다 ({args.out})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
