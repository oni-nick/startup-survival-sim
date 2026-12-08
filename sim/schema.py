"""계획 2-2~2-5 입력 계약. 금액은 원, 비율은 0~1, 시간은 월 단위다."""

import json
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def ordered(values):
    if values[0] <= values[1] <= values[2]:
        return values
    raise ValueError('삼각분포는 하한 ≤ 중앙값 ≤ 상한 순서여야 합니다')


Money = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Ratio = Annotated[float, Field(ge=0, le=1)]
Range = Annotated[tuple[Money, Money, Money], AfterValidator(ordered)]
RatioRange = Annotated[tuple[Ratio, Ratio, Ratio], AfterValidator(ordered)]
SafeId = Annotated[str, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')] | Annotated[int, Field(ge=0)]
Payment = Literal['card', 'invoice', 'bank_transfer', 'app_store', 'google_play']


class Document(BaseModel):
    model_config = ConfigDict(extra='allow')


class Segment(Document):
    name: str
    population: int = Field(ge=0)
    reachable_share: Ratio
    wtp_krw_month: Range
    kind: Literal['b2b', 'b2c'] = 'b2b'
    support_hours_per_customer: Money | None = None


class Pricing(Document):
    model: str = Field(min_length=1)
    price_krw_month: Money
    setup_fee_krw: Money = 0
    payment_method: Payment | None = None
    is_recurring: bool | None = None

    @property
    def recurring(self):
        return self.is_recurring if self.is_recurring is not None else self.model not in {
            'one_time', 'one_off', 'one-time', 'setup_only', '일회성',
        }


class Channel(Document):
    name: str
    cac_krw: Annotated[tuple[Positive, Positive, Positive], AfterValidator(ordered)]
    lag_months: int = Field(default=0, ge=0)
    budget_share: Money = 1


class Competitor(Document):
    name: str
    strength: Ratio
    price_krw: Money
    share_trigger: Ratio | None = None
    response_probability: Ratio | None = None
    response_type: Literal['price_cut', 'feature_copy', 'either'] = 'either'
    price_cut: RatioRange | None = None
    delay_months: Range | None = None
    platform: bool = False
    annual_free_probability: Ratio | None = None
    source_url: str | None = None


class RegulationEvent(Document):
    name: str
    probability: Ratio
    month: int | None = Field(default=None, ge=1)
    duration_months: int = Field(default=1, ge=1)
    conversion_multiplier: Money = 1
    cost_krw: Money = 0
    block_sales: bool = False


class Regulation(Document):
    gate: str
    events: list[RegulationEvent] = Field(default_factory=list)
    launch_delay_months: int = Field(default=0, ge=0)


class IdeaCard(Document):
    id: SafeId
    name: str = Field(min_length=1)
    korea_version: str = Field(min_length=1)
    segments: list[Segment] = Field(min_length=1)
    pricing: Pricing
    channels: list[Channel]
    sales_cycle_months: Range
    mvp_months: Range
    gross_margin: RatioRange
    monthly_churn: RatioRange
    competitors: list[Competitor]
    regulation: Regulation
    sources: list[str] | dict[str, str | list[str]] = Field(min_length=1)
    conversion_calibration: Ratio | None = None
    monthly_fixed_cost_krw: Money | None = None
    monthly_ad_budget_krw: Money | None = None
    annual_platform_free_probability: Ratio | None = None
    monthly_expansion: RatioRange = (0, 0, 0)
    grant_eligible: bool = True

    @model_validator(mode='after')
    def unique_names(self):
        for entries in (self.segments, self.channels, self.competitors):
            if len({entry.name for entry in entries}) != len(entries):
                raise ValueError('세그먼트·채널·경쟁사 이름은 각 목록에서 고유해야 합니다')
        return self


class Persona(Document):
    id: SafeId
    segment: str
    industry: str | None = None
    company_size: str | int | None = None
    monthly_revenue_krw: Money | None = None
    budget_krw_month: Money | None = None
    wtp_krw_month: Money | Range | None = None
    payment_method: Payment | None = None
    collection_lag_months: int | Range | None = None
    sales_cycle_months: Range | None = None
    preferred_channels: list[str] = Field(default_factory=list)
    digital_literacy: Literal['low', 'medium', 'high', '낮음', '중간', '높음'] = 'medium'
    current_alternative: str | None = None
    decision_process: str | None = None
    trial_probability: Ratio | None = None
    purchase_probability: Ratio | None = None
    churn_multiplier: Money = 1
    churn_reasons: dict[str, Money] = Field(default_factory=dict)
    weight: Positive = 1

    @model_validator(mode='after')
    def nonnegative_lag(self):
        if isinstance(self.collection_lag_months, int) and self.collection_lag_months < 0:
            raise ValueError('회수 지연은 음수일 수 없습니다')
        return self


class StrictDocument(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


Metric = Literal['month', 'cash', 'customers', 'mrr', 'pipeline', 'churn', 'churn_reason',
                 'runway', 'launched', 'team_size', 'capacity_pressure',
                 'reach', 'interest', 'trials', 'meetings', 'purchases']
Operator = Literal['lt', 'lte', 'eq', 'ne', 'gte', 'gt']
ConditionValue = bool | float | str


class Allocation(StrictDocument):
    development: Ratio = 0
    sales: Ratio = 0
    marketing: Ratio = 0
    support: Ratio = 0

    @model_validator(mode='after')
    def within_capacity(self):
        if sum(self.model_dump().values()) > 1 + 1e-9:
            raise ValueError('시간 배분의 합은 1 이하여야 합니다')
        return self


class Action(StrictDocument):
    allocation: Allocation | None = None
    price_krw_month: Money | None = None
    price_multiplier: Positive | None = None
    ad_budget_krw: Money | None = None
    channel_budgets_krw: dict[str, Money] | None = None
    hire: int = Field(default=0, ge=0, le=4)
    apply_grant: bool = False
    pivot: bool = False
    pivot_segment: str | None = None
    pivot_channel: str | None = None

    @model_validator(mode='after')
    def valid_pivot(self):
        if not self.pivot and (self.pivot_segment is not None or self.pivot_channel is not None):
            raise ValueError('타깃과 주 채널 변경에는 피벗 행동이 필요합니다')
        return self


class Rule(Document):
    condition: dict[Metric, ConditionValue | dict[Operator, ConditionValue]] | Literal['always']
    action: Action

    @model_validator(mode='after')
    def compatible_comparisons(self):
        if self.condition == 'always':
            return self
        for key, comparison in self.condition.items():
            checks = comparison if isinstance(comparison, dict) else {'eq': comparison}
            expected = {'churn_reason': str, 'launched': bool, 'capacity_pressure': bool}.get(key, float)
            for op, value in checks.items():
                if not isinstance(value, expected) or (expected != float and op not in {'eq', 'ne'}):
                    raise ValueError(f'조건 값 또는 비교 연산자 오류: {key} {op}')
        return self


class Playbook(Document):
    """위에서부터 처음 일치하는 규칙을 적용한다.

    예시 YAML: {rules: [{condition: {cash: {lt: 10000000}, launched: true},
    action: {ad_budget_krw: 100000}}, {condition: always, action: {apply_grant: true}}]}
    """

    id: SafeId | None = None
    rules: list[Rule] = Field(min_length=1)


def read_yaml(path):
    with Path(path).open(encoding='utf-8-sig') as stream:
        return yaml.safe_load(stream)


def load_inputs(card_path, assets_dir=None):
    path = Path(card_path)
    root = Path(assets_dir) if assets_dir else Path(__file__).resolve().parent
    card = IdeaCard.model_validate(read_yaml(path))
    persona_path = root / 'personas' / f'{card.id}.jsonl'
    book_path = root / 'playbooks' / f'{card.id}.yaml'
    personas = []
    if persona_path.exists():
        segments = {segment.name for segment in card.segments}
        ids = set()
        with persona_path.open(encoding='utf-8-sig') as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    persona = Persona.model_validate(json.loads(line))
                    if persona.segment not in segments or (persona.segment, str(persona.id)) in ids:
                        raise ValueError('세그먼트 이름 또는 페르소나 ID를 확인하세요')
                    ids.add((persona.segment, str(persona.id)))
                    personas.append(persona)
                except ValueError as error:
                    raise ValueError(f'{persona_path}:{number}: {error}') from error
    book = Playbook.model_validate(read_yaml(book_path)) if book_path.exists() else None
    if book and book.id is not None and str(book.id) != str(card.id):
        raise ValueError(f'{book_path}: 카드와 플레이북 ID가 다릅니다')
    if book:
        known = {channel.name for channel in card.channels}
        for rule in book.rules:
            unknown = set(rule.action.channel_budgets_krw or {}) - known
            if unknown:
                raise ValueError(f'{book_path}: 카드에 없는 채널 {sorted(unknown)}')
    return card, personas, book
