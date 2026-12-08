"""역할별 주간 계획 및 합성 고객 반응."""

import re

ROLES = {
    'ceo_sales': ('sales', 'ops', 'marketing', 'support', 'development'),
    'developer_1': ('development', 'support', 'sales', 'marketing', 'ops'),
    'developer_2': ('development', 'support', 'sales', 'marketing', 'ops'),
    'ops_marketing': ('ops', 'support', 'marketing', 'sales', 'development'),
}
HOURS_PER_DAY = 8  # 계획 D의 주 40시간을 평일 5일로 나눈 값.
ARTIFACT_LABELS = {
    'landing': '랜딩 문구',
    'price_table': '가격표',
    'ad': '광고 문구',
    'email': '영업 이메일',
    'kakao': '영업 카카오톡 메시지',
    'support': '고객지원 답변',
}


def team_plan(requested, work_days, productivity):
    remaining = requested.copy()
    roles = {}
    # 담당 업무부터 배정하고, 여유 시간은 다른 역할의 밀린 일에 쓴다.
    for rank in range(len(ROLES['ceo_sales'])):
        for role, priorities in ROLES.items():
            cap = work_days * HOURS_PER_DAY * productivity[role]
            entry = roles.setdefault(role, {'available_hours': cap, 'used_hours': 0.0, 'tasks': {}})
            task = priorities[rank]
            hours = min(max(0.0, cap - entry['used_hours']), remaining[task])
            if hours > 0:
                entry['tasks'][task] = hours
                entry['used_hours'] = min(cap, entry['used_hours'] + hours)
                remaining[task] -= hours
    completed = {task: max(0.0, hours - remaining[task]) for task, hours in requested.items()}
    return roles, completed, remaining


def rule_artifacts(card, price, target=None):
    segment = target or card.segments[0].name
    benefit = card.korea_version.rstrip('.。 ')
    product = card.name
    period = '월 이용료' if card.pricing.recurring else '일회 이용료'
    return {
        'landing': f'{segment}을 위한 {product}\n{benefit}. 예시를 보고 데모를 요청하세요.',
        'price_table': (
            '| 항목 | 공급가액 |\n| --- | ---: |\n'
            f'| {period} | {price:,.0f}원 |\n| 초기 설정비 | {card.pricing.setup_fee_krw:,.0f}원 |\n\n'
            f'출처는 아이디어 카드와 이번 달 모의 가격 결정입니다. sim/ideas/{card.id}.yaml'
        ),
        'ad': f'{segment}이신가요? {benefit}. {product} 예시 보기.',
        'email': (
            f'제목: {product} 데모를 검토하시겠어요?\n\n안녕하세요. {segment}에 {product}를 소개드립니다. '
            f'{benefit}. 지금 쓰는 방식에서 가장 번거로운 단계가 무엇인가요? '
            '관심 있으시면 데모 가능한 시간을 회신해 주세요. 감사합니다.'
        ),
        'kakao': f'안녕하세요, {product}입니다. {benefit}. 예시 화면을 원하시면 이 대화에 답장해 주세요.',
        'support': (
            f'안녕하세요, {product} 지원팀입니다. 이용 중 불편을 겪으셨군요. '
            '문제가 발생한 화면과 보이는 오류 문구를 알려주시겠어요? 개인정보와 계정 비밀번호는 가려 주세요. '
            '상황을 확인한 뒤 해결 단계와 다음 안내 시점을 답장으로 알려드리겠습니다.'
        ),
    }


def synthetic_panel(artifacts, card, personas, price):
    """추정. 모의 구매자의 구매 조건을 문구·가격·응대 기준과 대조한다."""
    marketing = ' '.join(artifacts[key] for key in ('landing', 'ad', 'email', 'kakao'))
    action_words = ('데모', '신청', '보기', '회신', '답장', '확인', '문의', '체험')
    caution = ('무조건', '100% 보장', '수익 보장', '즉시 해결')
    reactions = []
    for person in personas or [None]:
        segment = next((s for s in card.segments if person and s.name == person.segment), card.segments[0])
        markers = set(re.findall(r'[가-힣A-Za-z]{2,}', segment.name))
        match = len(markers & set(re.findall(r'[가-힣A-Za-z]{2,}', marketing)))
        fit = min(1.0, match / max(1, len(markers)))
        wtp = person.wtp_krw_month if person and person.wtp_krw_month is not None else segment.wtp_krw_month
        if isinstance(wtp, tuple):
            wtp = wtp[1]
        if person and person.budget_krw_month is not None:
            wtp = min(wtp, person.budget_krw_month)
        checks = {
            '고객 과제': fit,
            '행동 경로': sum(any(word in artifacts[key] for word in action_words)
                         for key in ('landing', 'ad', 'email', 'kakao')) / 4,
            '가격 부담': min(1.0, wtp / price) if price else 1.0,
            '지원 절차': float(all(word in artifacts['support'] for word in ('확인', '안내'))),
            '신뢰': float(not any(word in marketing for word in caution)),
        }
        score = sum(checks.values()) / len(checks)
        weak = min(checks, key=checks.get)
        reactions.append({'persona': str(person.id) if person else '기본',
                          'segment': segment.name, 'weight': person.weight if person else 1,
                          'score': score, 'criteria': checks,
                          'reaction': f'{weak} 조건을 먼저 확인하겠습니다.' if score < 0.85
                                      else '예시를 본 뒤 체험을 검토하겠습니다.'})
    score = sum(p['score'] * p['weight'] for p in reactions) / sum(p['weight'] for p in reactions)
    return {'score': score, 'multiplier': min(1.3, max(0.7, 0.7 + 0.6 * score)),
            'source_url': '../../plan/execution_plan.md#:~:text=0.7', 'is_estimate': True,
            'reactions': reactions}
