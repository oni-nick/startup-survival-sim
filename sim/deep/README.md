# 정밀 모드

```powershell
.venv\Scripts\python.exe -m sim.deep.run --idea 3 --seed 0 --out runs/deep/3_s0
```

동일한 아이디어·시드·경로로 재실행하면 완료된 월의 체크포인트부터 이어 갑니다. `--months`를 사용하면 지정한 월까지 실행하고, 같은 경로에서 기간을 늘려 재개할 수 있습니다. 기본 기간은 18개월입니다. 자본은 1억 원, 급여는 시나리오 A입니다. `--capital`과 `--salary`로 두 가정을 바꿀 수 있습니다. [실행 계획](../../plan/execution_plan.md)

- `board/month_XX.md`에 월별 이사회 보고를, `artifacts/month_XX.md`에 그달의 문구·가격표·합성 고객 반응을 기록합니다. 자금 소진 뒤에는 종료 상태의 이사회 보고를 기록합니다.
- `weeks.jsonl`에는 월요일 계획, 역할별 시간 사용과 이월, 금요일에 해당하는 관측 지표를 기록합니다. 월을 넘는 주는 해당 월에 속한 평일만 배분합니다. `months.jsonl`과 `summary.json`에는 월별·최종 관측 수치를 기록합니다.
- `checkpoints/month_XX.json`이 월별 재개의 기준입니다. 산출 파일이 빠진 경우 체크포인트로 복원합니다. 역할에 제공하는 실행 기록은 팀 노트와 관측 대시보드로 제한합니다.
- 기본 호출 상한은 실행당 46회이며 `budget.json`에서 정밀 모드 전체 700회를 집계합니다. `--llm-budget 0`은 신규 호출 없이 캐시와 플레이북으로 실행합니다. 오류·시간 초과 응답은 동일 입력에서 반복되지 않도록 캐시에 기록합니다. 소진·실패·응답 형식 오류는 `llm_fallbacks.jsonl`과 이사회에 표시합니다. [실행 계획 F](../../plan/execution_plan.md#:~:text=Codex%20예산)

## 모형의 출처

- 팀의 주당 역할 시간과 합성 패널 전환 범위는 실행 계획을 따릅니다. 패널은 합성 페르소나의 타깃 적합성, 행동 경로, 가격 부담, 고객지원 절차, 문구 신뢰도를 사용한 추정입니다. 전환 배수는 주간 구매에 적용합니다. [실행 계획 D](../../plan/execution_plan.md#:~:text=운영%20현실성), [시뮬레이터 환경값](../params/korea_env.yaml)
- 달력은 2027년 1월부터 시작합니다. 공휴일과 대체일은 천문연 달력자료의 추정 일정입니다. 세무 업무는 2026년 국세청 일정과 기한 연장 규칙을 적용합니다. 개별 신고 시간, 원천세 급여 분리율과 법인세 계산, 전자세금계산서 발행·회수 시간은 추정입니다. [2027년 달력자료](https://astro.kasi.re.kr/kor/life/post/calendarData?search_year=2027), [2028년 달력자료](https://astro.kasi.re.kr/kor/life/post/calendarData?search_year=2028), [국세청 2026년 세무일정](https://www.nts.go.kr/nts/ad/taxSchdul/selectList.do?mi=135747&taxMonth=&taxYear=2026), [사회보험통합징수포털](https://si4n.nhis.or.kr/popup/notiPopup.html)
- 기본 지원사업은 초기창업패키지이고, `--tips-recommended`는 운영사 투자·추천이 이미 이뤄진 가상 시나리오입니다. 준비 시간과 마감, 선정, 협약 후 지급, 보고·정산 및 팁스 첫 배정액은 기존 환경값과 공고를 바탕으로 추정합니다. [시뮬레이터 환경값](../params/korea_env.yaml), [중소벤처기업부 2026년 팁스 공고](https://www.mss.go.kr/site/ulsan/ex/bbs/View.do?bcIdx=1065302&cbIdx=254)
- 채용 시차와 초기 생산성은 실행 계획을 따릅니다. 위임 가능한 시간, 영업 접점, 업무 누적에 따른 번아웃 확률, 추가 인력 감축, 미회수 현금 및 고객 문의 처리 효과는 추정입니다. [실행 계획 D](../../plan/execution_plan.md#:~:text=운영%20현실성), [시뮬레이터 환경값](../params/korea_env.yaml)

```powershell
.venv\Scripts\python.exe -m pytest sim/tests sim/deep -q
```
