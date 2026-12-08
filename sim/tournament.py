"""C-1 토너먼트 카드 생성과 공통 조건 평가. 실행: python -m sim.tournament"""
import argparse
import csv
import json
import math
from copy import deepcopy
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

import yaml

from sim import validate_card
from sim.engine import Scenario
from sim.run import run_batch, score
from sim.schema import load_inputs, read_yaml

ROOT = Path('runs/tournament')
IDEAS = Path('sim/ideas')
BASE = Scenario(100_000_000, 'A')
SOURCE = 'https://github.com/oni-nick/startup-survival-sim/blob/f846167a05e6be0a3dfa3f59d89b138f21ff408e/'
GENES = ('target', 'pricing', 'main_channel', 'features', 'localization')

# 기능과 한국화 방식을 분리해 자손이 어느 쪽을 물려받았는지 기록한다.
PROFILES = {
    '220': ('가구 재고표와 부족 품목 목록', '국내 장보기몰 주문 링크', '가구가 장보기 목록을 저장한 뒤 구독', '재고를 공유하고 주문·배송은 연결된 판매처가 담당'),
    '104': ('예약 확인과 일정 변경 요청', '의원 데스크가 지정한 예약표만 사용', '데스크가 원격 시연 후 예약표 단위로 구독', '의원이 지정한 일정·연락처 위탁만 수행하며 진료·보험 판단은 제외'),
    '214': ('지역별 안내문 초안과 게시 승인', '한국어 지역·서비스 검색어 반영', '점주가 자기 사이트용 안내문을 미리 보고 구독', '점주 승인 방식의 웹사이트 편집 도구'),
    '128': ('이메일 캠페인 양식과 블로그 초안', '수신 동의·철회 확인 및 게시 승인', '브랜드 담당자가 캠페인 양식으로 시험 후 구독', '동의 명단의 마케팅 콘텐츠 편집과 발송'),
    '3': ('광고 성과와 주문 자료 대조', '네이버 광고 및 국내 판매 채널 자료 사용', '광고주가 주문표로 성과 예시를 확인 후 구독', '광고주 승인 아래 판매 성과만 분석'),
    '235': ('제품 영상 자막과 게시용 파일 출력', '국내 판매자용 자막 양식', '판매자가 자기 영상으로 자막을 미리 보고 구독', '판매자 보유 영상의 자막 편집과 파일 출력'),
    '20': ('붙여 넣은 메시지에서 품목·수량 추출', '카카오톡·문자에서 기존 주문장으로 내보내기', '도매상이 주문 샘플로 원격 시험 후 첫 달 이용료 납부', '주문 입력만 처리하며 재고 보관·배달은 도매상 담당'),
    '178': ('승인 자료를 모아 문서 초안 작성', '출처와 사용 권한 확인', '사무직 사용자가 문서 샘플로 시험 후 좌석 구독', '문서 초안 편집과 출처 표시'),
}
# 기본 부모, 제공 부모, 교차할 유전자. 가격은 과금 모델·금액을 가리킨다.
CROSSES = [
    ('220', '20', 'features'), ('104', '128', 'pricing'),
    ('214', '3', 'pricing'), ('128', '104', 'pricing'),
    ('3', '235', 'main_channel'), ('235', '178', 'pricing'),
    ('20', '3', 'pricing'), ('178', '235', 'pricing'),
]
# None이면 기존 보조 채널을 주 채널로 승격한다.
MUTATIONS = {'220': 2900, '104': None, '214': 39000, '128': None,
             '3': 49000, '235': None, '20': None, '178': 9900}


def select_parents(path, initial=False):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    scores = {}
    for row in rows:
        if initial and row['policy'] != 'rule':
            continue
        if not initial and row['t_pass'] != 'True':
            continue
        scores.setdefault(row['id'], []).append(float(row['sim_score']))
    return sorted(scores, key=lambda key: (-mean(scores[key]), key))[:8]


def main_channel(card):
    return max(card['channels'], key=lambda c: c['budget_share'])


def genes(card, profile):
    return dict(zip(GENES, [card['segments'][0]['name'],
                            [card['pricing']['model'], card['pricing']['price_krw_month']],
                            main_channel(card)['name'], *profile[:2]], strict=True))


def build_children(parents, out):
    originals = {p: read_yaml(IDEAS / f'{p}.yaml') for p in parents}
    cards = out / 'cards'
    cards.mkdir(parents=True, exist_ok=True)
    entries = {}
    specs = CROSSES + [(p, None, 'main_channel' if MUTATIONS[p] is None else 'pricing') for p in parents]
    for index, (base, donor, gene) in enumerate(specs):
        source = originals[base]
        card = deepcopy(source)
        kind = 'crossover' if donor else 'mutation'
        child = f'g1-{kind[0]}{index % 8 + 1:02}'
        inherited = dict.fromkeys(GENES, base)
        inherited[gene] = donor or child
        profile = list(PROFILES[base])
        if gene == 'features':
            profile[0] = PROFILES[donor][0]
            description = '가족이 보낸 장보기 메시지에서 품목과 수량을 뽑아 국내 장보기몰 주문 링크를 만든다.'
            # 메시지 복사와 품목 행 추출만 제공하는 MVP.
            card['mvp_months'] = [1, 1.5, 2.5]
        elif gene == 'pricing':
            new_price = originals[donor]['pricing']['price_krw_month'] if donor else MUTATIONS[base]
            if donor:
                card['pricing']['model'] = originals[donor]['pricing']['model']
            card['pricing']['price_krw_month'] = new_price
            description = f"{profile[0]} 기능을 월 {new_price:,}원에 제공한다."
        elif donor:
            previous = main_channel(card)
            channel = deepcopy(main_channel(originals[donor]))
            channel['budget_share'] = previous['budget_share']
            card['channels'][card['channels'].index(previous)] = channel
            description = f"{channel['name']}으로 고객을 모집해 {profile[0]} 기능을 제공한다."
        else:
            primary, secondary = sorted(card['channels'], key=lambda c: -c['budget_share'])
            primary['budget_share'], secondary['budget_share'] = secondary['budget_share'], primary['budget_share']
            description = f"{secondary['name']}을 주 채널로 삼아 {profile[0]} 기능을 제공한다."
        values = genes(card, profile)
        labels = {'pricing': f"월 {card['pricing']['price_krw_month']:,}원",
                  'features': '장보기 메시지 입력', 'main_channel': values['main_channel']}
        card.update(id=child, name=f"{source['name']} · {labels[gene]}",
                    korea_version=description, genes=values)
        links = [SOURCE + f'sim/ideas/{p}.yaml' for p in [base, donor] if p]
        card['sources']['토너먼트 입력'] = links + ['추정. 새 조합의 가격·채널 배분·개발 기간은 제품 가설이며 다른 입력은 기본 부모의 추정을 계승했다.']
        card_path = cards / f'{child}.yaml'
        card_path.write_text(yaml.safe_dump(card, allow_unicode=True, sort_keys=False, width=120), encoding='utf-8')
        if validate_card.main([str(card_path)]) != 0:
            raise ValueError(child)
        entries[child] = dict(kind=kind, parents=[p for p in (base, donor) if p],
                              gene_sources=inherited, genes=values, description=description,
                              audience_id=base)
    return entries


def evaluate_generation(out, entries, paths):
    """원본 고객층을 공유하는 카드와 부모를 같은 점수 정규화 집단으로 실행한다."""
    args = SimpleNamespace(runs_dir=out / 'runs', months=18, no_grants=False)
    rows = []
    for key, entry in entries.items():
        card, _, _ = load_inputs(paths[key])
        audience_card, personas, _ = load_inputs(IDEAS / (entry['audience_id'] + '.yaml'))
        if {s.name for s in audience_card.segments} != {s.name for s in card.segments}:
            raise ValueError(f'{key}: 고객층과 페르소나 불일치')
        rows.extend(run_batch(card, personas, None, (BASE,), 'rule', 30, args))
    score(rows)
    ranked = []
    for row in rows:
        key = str(row['id'])
        entry = entries[key]
        ranked.append(dict(id=key, parents='|'.join(entry['parents']), sim_score=row['sim_score'],
                           t_pass=all(v['pass'] for v in entry['screening'].values()), kind=entry['kind'],
                           scenario=row['scenario'], reps=row['reps'], survival_prob=row['survival_prob'],
                           first_revenue_p50=row['first_revenue_p50']))
    ranked.sort(key=lambda r: (-r['sim_score'], r['id']))
    with (out / 'summary.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=ranked[0])
        writer.writeheader()
        writer.writerows(ranked)


def screen(card, profile):
    low, mode, high = card['mvp_months']
    middle = (low + math.sqrt((high-low)*(mode-low)/2) if mode >= (low+high)/2
              else high - math.sqrt((high-low)*(high-mode)/2))
    price = card['pricing']['price_krw_month']
    plausible = price <= max(s['wtp_krw_month'][2] for s in card['segments'])
    return {
        'T1': {'pass': plausible and card['sales_cycle_months'][2] <= 3,
               'reason': f"{profile[2]}. 제안가는 지불의사 범위 안이고 출시 후 영업 상한은 {card['sales_cycle_months'][2]}개월로 추정해 S4 4점으로 판정했다."},
        'T2': {'pass': True, 'reason': profile[3] + '. ' + card['regulation']['scope']},
        'T3': {'pass': True, 'reason': f"{main_channel(card)['name']}으로 모집하고 웹 시연·가입·원격 지원으로 운영한다."},
        'T4': {'pass': middle <= 2, 'reason': f"{card.get('genes', {}).get('features', profile[0])} 범위를 웹 소프트웨어로 한정한다. 일부 파트타임 개발자 2명 기준 MVP 중앙값 {middle:.2f}개월 추정이며 전용 장비가 필요 없다."},
    }


def generation_one():
    parents = select_parents(Path('stage3/summary_v1.csv'), initial=True)
    if set(parents) != set(PROFILES):
        raise ValueError('상위 부모가 달라져 교차 조합 재검토가 필요합니다')
    out = ROOT / 'gen1'
    children = build_children(parents, out)
    entries = {p: dict(kind='parent', parents=[], audience_id=p) for p in parents} | children
    paths = {p: IDEAS / f'{p}.yaml' for p in parents} | {c: out / 'cards' / f'{c}.yaml' for c in children}
    for key, entry in entries.items():
        card = read_yaml(paths[key])
        profile = PROFILES[entry['audience_id']]
        entry.setdefault('genes', genes(card, profile))
        entry['screening'] = screen(card, profile)
        if not all(v['pass'] for v in entry['screening'].values()):
            raise ValueError(f'{key}: 필터 탈락')
    evaluate_generation(out, entries, paths)
    lineage = dict(generation=1, selected_parents=parents, scenario=BASE.key, policy='rule',
                   months=18, reps=30, sources=[SOURCE + 'plan/execution_plan.md', SOURCE + 'stage3/summary_v1.csv'],
                   candidates=entries)
    (out / 'lineage.json').write_text(json.dumps(lineage, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


GEN2_SOURCE = SOURCE.replace('f846167a05e6be0a3dfa3f59d89b138f21ff408e', '5aacf40f8d98cfee943f6257796d30b95846121f')
# 각 행은 기본 부모, 교차 상대, 제공 형질, 별도 단일 변이의 월 요금(추정)이다.
GEN2_DESIGNS = [
    ('235', 'g1-m08', 'pricing', 15900),
    ('g1-c08', 'g1-m06', 'main_channel', 22000),
    ('g1-m06', 'g1-c06', 'pricing', 24000),
    ('g1-c06', '178', 'localization', 14900),
    ('178', 'g1-m06', 'main_channel', 11900),
    ('g1-m08', 'g1-m06', 'main_channel', 7900),
    ('g1-c01', 'g1-m06', 'main_channel', 2500),
    ('220', 'g1-m06', 'main_channel', 4900),
]


def card_location(key):
    if key.startswith('g'):
        generation = int(key.split('-')[0][1:])
        return ROOT / f'gen{generation}/cards/{key}.yaml'
    return IDEAS / f'{key}.yaml'


GEN3_SOURCE = SOURCE.replace('f846167a05e6be0a3dfa3f59d89b138f21ff408e', '832cc519bdb3c251a604eae549f5b1b31b57bb85')
GEN3_DESIGNS = [
    ('g2-m02', 'g2-c02', 'main_channel', 21000),
    ('235', 'g2-c04', 'localization', 17900),
    ('g2-m04', 'g2-c04', 'localization', 13900),
    ('g1-c08', 'g2-m01', 'pricing', 16900),
    ('g2-c04', 'g2-m02', 'pricing', 18900),
    ('g2-c02', 'g2-m04', 'pricing', 19900),
    ('g2-c03', 'g2-m01', 'pricing', 21900),
    ('g2-m01', 'g2-c04', 'localization', 22900),
]


def next_generation(generation, designs, source_url):
    previous = ROOT / f'gen{generation - 1}'
    parents = select_parents(previous / 'summary.csv')
    if parents != [spec[0] for spec in designs]:
        raise ValueError('상위 부모가 달라져 교차 조합 재검토가 필요합니다')
    ancestry = json.loads((previous / 'lineage.json').read_text(encoding='utf-8'))['candidates']
    paths = {p: card_location(p) for p in parents}
    originals = {p: read_yaml(path) for p, path in paths.items()}
    entries = {p: dict(kind='parent', parents=ancestry[p]['parents'], genes=ancestry[p]['genes'],
                       audience_id=ancestry[p]['audience_id'], screening=ancestry[p]['screening'])
               for p in parents}
    out = ROOT / f'gen{generation}'
    (out / 'cards').mkdir(parents=True, exist_ok=True)
    for index, (base, donor, cross_gene, mutation_price) in enumerate(designs, 1):
        audience = entries[base]['audience_id']
        for kind in ('crossover', 'mutation'):
            child = f'g{generation}-{kind[0]}{index:02}'
            card = deepcopy(originals[base])
            crossed = kind == 'crossover'
            gene = cross_gene if crossed else 'pricing'
            family = [base, donor] if crossed else [base]
            inherited = dict.fromkeys(GENES, base)
            inherited[gene] = donor if crossed else child
            values = deepcopy(entries[base]['genes'])
            values[gene] = deepcopy(entries[donor]['genes'][gene]) if crossed else [card['pricing']['model'], mutation_price]
            if values[gene] == entries[base]['genes'][gene]:
                raise ValueError(f'{child}: 선택한 형질이 부모와 동일합니다')
            if gene == 'pricing':
                card['pricing']['model'], card['pricing']['price_krw_month'] = values[gene]
            elif gene == 'main_channel':
                primary = main_channel(card)
                new_channel = deepcopy(main_channel(originals[donor]))
                new_channel['budget_share'] = primary['budget_share']
                card['channels'][card['channels'].index(primary)] = new_channel
            description = (f"{values['target']} 대상 서비스로, {values['features']} 기능에 "
                           f"{values['localization']} 방식을 적용하고 {values['main_channel']} 채널에서 "
                           f"월 {values['pricing'][1]:,}원에 판매한다.")
            card.update(id=child, name=f"{originals[audience]['name'] if audience in originals else base} · {child}",
                        genes=values, korea_version=description)
            card['sources']['토너먼트 입력'] = [source_url + paths[p].as_posix() for p in family] + [
                '추정. 제안 가격과 채널 비용은 제품 가설이며 다른 수치는 기본 부모의 근거를 계승했다.']
            profile = list(PROFILES[audience])
            profile[:2] = [values['features'], values['localization']]
            screening = screen(card, profile)
            if not all(v['pass'] for v in screening.values()):
                raise ValueError(f'{child}: 필터 탈락')
            path = card_location(child)
            path.write_text(yaml.safe_dump(card, allow_unicode=True, sort_keys=False, width=120), encoding='utf-8')
            if validate_card.main([str(path)]) != 0:
                raise ValueError(child)
            paths[child] = path
            entries[child] = dict(kind=kind, parents=family, genes=values, gene_sources=inherited,
                                  description=description, audience_id=audience, screening=screening)
    evaluate_generation(out, entries, paths)
    lineage = dict(generation=generation, selected_parents=parents, scenario=BASE.key, policy='rule', months=18, reps=30,
                   sources=[source_url + path for path in ('plan/execution_plan.md', (previous / 'summary.csv').as_posix())],
                   candidates=entries)
    (out / 'lineage.json').write_text(json.dumps(lineage, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def generation_two():
    next_generation(2, GEN2_DESIGNS, GEN2_SOURCE)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--generation', type=int, choices=(1, 2, 3), default=1)
    generation = parser.parse_args().generation
    if generation == 1:
        generation_one()
    elif generation == 2:
        generation_two()
    else:
        next_generation(3, GEN3_DESIGNS, GEN3_SOURCE)


if __name__ == '__main__':
    main()

