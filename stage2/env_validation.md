# CP2 환경 검증

**판정** — 상식 검증은 통과했다. 역사 검증은 두 사례 모두 공개 ARR의 10분의 1에도 미달해 매출 규모를 재현하지 못했다.

## 실제 아이디어 카드 상식 검증

후보 카드 30개와 각 카드의 페르소나를 읽어 규칙 정책으로 실행했다. 카드당 시드 0~19, 기간 18개월, 시작 현금 3억 원, 급여 B(1인당 월 300만 원)를 적용했다. 시드 범위와 비교용 광고비는 추정 실험 설정이다. 급여·보험·퇴직충당·기장·주소지·도구 비용은 공통 환경의 값을 사용했다. 보험과 퇴직충당은 엔진에 지정된 모의 비용이며 해당 기간의 법정 비용 검증으로 해석하는 데 한계가 있다. [계획서](../plan/execution_plan.md) · [공통 환경](../sim/params/korea_env.yaml) · [파라미터 원본](../data/kr_sim_params.json)

| 점검 | 통제 조건 | 실행 결과 |
| --- | --- | --- |
| 고객 0명일 때 고정 지출만 발생 | 채널·규제 이벤트·지원금·투자 유입을 제외하고 급여와 운영비 유지 | 600회, 10,800개월 모두 통과. 고객·구매·매출·회수·광고·원가·수수료·부가세 납부는 0. 월 현금 감소는 1,459.80만~1,522.84만 원이며, 급여·보험·퇴직충당·고정운영비 합계와의 최대 오차는 0.000001원 미만 |
| 가격 2배일 때 구매 전환 하락 | 가격만 두 배로 바꾸고 쌍 안에서 동일 시드·카드·페르소나를 사용. 월 광고비는 두 가격 모두 100만 원(추정), 지원금은 비활성화 | 600쌍 모두 18개월 완주, 600쌍 모두 구매 감소. 구매 81,000건 → 57,175건(29.4% 감소). 구매 ÷ 누적 월 도달 0.1575% → 0.1109% |

도달 분모는 월별 도달 건수의 합이다. 반복 접촉이 가능하며 구매에 영업 지연이 반영되므로, 이 비율은 고유 고객의 코호트 전환율과 다르다. 기본 광고비를 그대로 쓴 예비 실행에서는 `10-k1` 시드 0의 두 가격 경로가 모두 16개월째 현금 부족으로 끝났다. 공통 광고비를 고정한 뒤 같은 관측 기간에서 가격을 비교했다. [실제 카드](../sim/ideas/) · [엔진](../sim/engine.py)

| 실제 카드 예시 | 기준 → 두 배 가격 | 기준 → 두 배 구매 | 기준 → 두 배 구매 ÷ 도달 |
| --- | ---: | ---: | ---: |
| [Adside.ai](../sim/ideas/3.yaml) | 59,000원 → 118,000원 | 2,261건 → 1,582건 | 0.1927% → 0.1344% |
| [Mantle Machines](../sim/ideas/119.yaml) | 149,000원 → 298,000원 | 335건 → 232건 | 0.1607% → 0.1108% |
| [Trepo](../sim/ideas/220.yaml) | 3,900원 → 7,800원 | 22,511건 → 15,745건 | 0.1571% → 0.1099% |

## 국내 SaaS 역사 검증

국내에서 시작한 SMB 고객 상담 SaaS 채널톡과 기업용 HR SaaS 플렉스를 선택했다. 채널톡의 공식 출시월과 플렉스의 베타 출시월부터 공개 ARR 관측월까지 월별로 실행했다. 발표된 투자금은 발표 월에 들어온 것으로 가정했다. 기본 4인 규칙 정책, 급여 B, 시작 현금 3억 원(추정), 시드 0~19를 사용했다. 채널톡 월 5.9만 원은 당시 공개 요금 사례를 참고한 계정당 추정 단가다. 플렉스 월 21만 원은 당시 코어 월간 요금에 30석(추정)을 적용한 값이다. 그 밖의 추정 입력과 투자 출처는 카드에 기록했다. [채널톡 당시 요금](https://channel.io/kr/blog/articles/smb-channeltalk-plan-dedbb028) · [플렉스 당시 요금](https://termsofservice.flex.team/ko/articles/10627700-flex-%EC%84%9C%EB%B9%84%EC%8A%A4-%EC%9D%B4%EC%9A%A9%EC%95%BD%EA%B4%80-2023-03-01)

비교 지표는 마지막 달 MRR에 12를 곱한 연간 반복매출(ARR)이다. 공개 ARR 대비 모의 중앙값이 0.1~10배 안에 들면 같은 규모로 판정했다(추정 판정 기준). 플렉스의 발표는 하한을 제공하므로 격차도 하한으로 표시했다. 두 카드 모두 관측월까지 20회 완주했다.

| 사례 | 공개 성장 지표 | 비교 기간 | 모의 ARR 중앙값 [최소~최대] | 공개 ÷ 모의 중앙값 |
| --- | --- | --- | ---: | ---: |
| [채널톡 카드](history_cards/channel-talk.yaml) · SMB 상담 | 2022년 매출 전년 대비 100% 증가, 2023년 말 ARR 360억 원. [회사 성장 발표](https://channel.io/kr/blog/articles/growth-2022-2633bd4c) · [회사 ARR 발표](https://channel.io/kr/blog/articles/arr360-60b601c5) | 2017-01~2023-12, 84개월. [회사 연혁](https://www.hankyung.com/data/service/geeks/invest_introduce/4c91211868113d461bee846503f91d5d.pdf#page=6) | 1.25억 원 [0.82~2.02억 원] | 약 288배 |
| [플렉스 카드](history_cards/flex.yaml) · 기업용 HR | 2022년 1월 발표에서 전년 대비 MRR 1,321% 증가, 2025년 6월 발표에서 ARR 300억 원 돌파. [회사 성장 발표](https://flex.team/blog/2022/01/18/flex-series-b-investment) · [회사 ARR 발표](https://flex.team/blog/2025/06/11/b-1) | 2020-02~2025-06, 65개월. [베타 출시 취재](https://dbr.donga.com/article/view/1201/article_no/10120/ac/magazine) | 3.72억 원 [2.02~4.89억 원] | 최소 약 81배 |

채널톡은 영업 미팅 한도에 걸린 달이 시드별 중앙값 84개월이었고, 플렉스는 7.5개월이었다. 두 사례의 관측 최대치는 월 80건으로, 기본 4인 × 출시 후 영업 비중 50% × 1인 월 40건에 해당한다. 기간 광고비를 기간 신규 결제 건수로 나눈 모의 획득비용의 시드별 중앙값은 각각 62.5만 원, 127.0만 원이었다. 회사의 실제 CAC는 공개 자료에서 확인하지 못했다. [공통 환경](../sim/params/korea_env.yaml) · [엔진](../sim/engine.py)

고정 인력·광고비 시나리오에 실투자 유입을 넣으면 현금은 늘지만 인력과 광고 예산은 그대로다. 모의 카드에는 계정당 고정 단가와 유료 획득 경로를 적용했다. 채널톡의 해외 확장·AI 전화 상품, 플렉스의 기업별 좌석 분포·기업 고객 확대는 각 사가 공개한 성장 맥락이며 이 실행에서 직접 모형화하지 않았다. 공개 가입 고객 수에는 무료 사용이 포함될 수 있어 규모 판정에는 ARR만 사용했다. 공개 성과를 토대로 입력을 역산하지 않았으므로, 이 결과는 기본 정책을 성숙 기업의 성장 예측에 적용할 때의 한계를 보여준다. [채널톡 발표](https://channel.io/kr/blog/articles/arr360-60b601c5) · [플렉스 연혁](https://flex.team/about)

### 재현 방법

저장소 루트에서 `.venv\Scripts\python.exe`로 아래 검증 코드를 실행한다. 가격 검증은 실제 카드의 월 가격만 두 배로 바꿔 비교하고, 역사 검증의 투자 월 번호는 카드의 출시월을 첫 달로 센 값이다.

```python
from datetime import date
from math import isclose
from pathlib import Path
from statistics import median

from sim.engine import Scenario, simulate
from sim.schema import load_inputs

scenario = Scenario(300_000_000, "B")
purchases = [0, 0]
reach = [0, 0]
for path in sorted(Path("sim/ideas").glob("*.yaml")):
    card, personas, _ = load_inputs(path)
    quiet_regulation = card.regulation.model_copy(update={"events": []})
    empty = card.model_copy(update={"channels": [], "regulation": quiet_regulation})
    base = card.model_copy(update={"monthly_ad_budget_krw": 1_000_000})
    double = base.model_copy(update={"pricing": base.pricing.model_copy(
        update={"price_krw_month": 2 * base.pricing.price_krw_month})})
    for seed in range(20):
        options = dict(seed=seed, months=18, personas=personas, grants_enabled=False)
        cash = scenario.capital
        rows = simulate(empty, scenario, **options)
        assert len(rows) == 18
        for row in rows:
            assert all(row[key] == 0 for key in (
                "customers", "purchases", "revenue", "collections",
                "ad_spend", "cogs", "fees", "vat_paid"))
            fixed = sum(row[key] for key in (
                "fixed_cost", "wage", "social_insurance", "retirement_reserve"))
            assert isclose(cash - row["cash"], fixed, rel_tol=0, abs_tol=1e-6)
            cash = row["cash"]
        pair = [simulate(candidate, scenario, **options) for candidate in (base, double)]
        counts = [sum(row["purchases"] for row in rows) for rows in pair]
        assert all(len(rows) == 18 for rows in pair) and counts[0] > counts[1]
        for index, rows in enumerate(pair):
            purchases[index] += counts[index]
            reach[index] += sum(row["reach"] for row in rows)
print(purchases, reach)

for path in sorted(Path("stage2/history_cards").glob("*.yaml")):
    card, _, _ = load_inputs(path)
    history = card.history
    start = date.fromisoformat(history["launch_month"] + "-01")
    end = date.fromisoformat(history["observation_month"] + "-01")
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    scenario = Scenario(history["starting_cash_krw"], history["salary"])
    runs = [simulate(card, scenario, seed, months=months, grants_enabled=False,
                     investments=history["investments"]) for seed in range(20)]
    assert all(len(rows) == months and not rows[-1]["failed"] for rows in runs)
    arr = [12 * rows[-1]["mrr"] for rows in runs]
    print(card.id, months, min(arr), median(arr), max(arr),
          history["observed_arr_krw"] / median(arr))
```
