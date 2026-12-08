import json, csv, os
OUT = "/mnt/project-files/data/"
D = "2026-12-08"  # 수집일

# 출처
S = {
 "mw27": ("https://www.news1.kr/amp/economy/employment-labor/6249119", "2026-08-05"),
 "nps27": ("https://www.yugacrew.com/crewletter/national-pension-premium-rate-2027", "2026"),
 "hi27": ("https://www.ddaily.co.kr/page/view/2026090814390305108", "2026-09-08"),
 "ins27": ("https://patross0303.com/2027%EB%85%84-4%EB%8C%80%EB%B3%B4%ED%97%98-%EC%9A%94%EC%9C%A8-%EC%B4%9D%EC%A0%95%EB%A6%AC-%EA%B5%AD%EB%AF%BC%EC%97%B0%EA%B8%88%EA%B3%BC-%EA%B1%B4%EA%B0%95%EB%B3%B4%ED%97%98-%EC%96%BC%EB%A7%88/", "2026-09-13"),
 "ei27": ("https://www.etnews.com/20260901000131", "2026-09-01"),
 "ins26": ("https://www.shoplworks.com/blog-insight/2026-four-major-insurance-rate-changes-company-must-know", "2026"),
 "ctax": ("https://taxguide.im/blog/corptax-rate", "2026"),
 "ctax_red": ("https://taxguide.im/blog/startups-taxreduction", "2026"),
 "nts_red": ("https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?cntntsId=239082", "2026"),
 "toss": ("https://www.tosspayments.com/about/fee", "2026-12-08"),
 "toss_yj": ("https://www.tosspayments.com/blog/articles/semo-135", "2026"),
 "gplay": ("https://blog.google/intl/ko-kr/products/android-play-hardware/play-developer-update-2026-kr/", "2026"),
 "gplay_kr": ("https://v.daum.net/v/20260629170503806", "2026-06-29"),
 "apple": ("https://www.mt.co.kr/tech/2026/08/06/2026080511110296720", "2026-08-06"),
 "apple26": ("https://www.cnbc.com/2022/06/30/apple-opens-up-third-party-app-payments-in-korea-will-take-26percent-cut-.html", "2022-06-30"),
 "book": ("https://www.findsemusa.com/hub/fee/corporate-bookkeeping", "2026"),
 "office": ("https://k-incorp.org/blog/virtual-office-vs-coworking-space-comparison-2026", "2026"),
 "nv_pl": ("https://inside.ampm.co.kr/insight/10257", "2025-04-16"),
 "nv_ind": ("https://www.omago.ai/ko/blog/ad-cost-per-inquiry-by-industry-korea", "2026-10-31"),
 "cpc_formula": ("https://inside.ampm.co.kr/insight/60037", "2026-06-30"),
 "meta_kr": ("https://money.luvpp.com/instagram-ads-ctr-cpm-conversion-2026/", "2026-11-27"),
 "gads": ("https://wordstream.com/blog/2026-google-ads-benchmarks", "2026"),
 "kakao": ("https://inside.ampm.co.kr/insight/60481", "2026"),
 "cm_churn": ("https://chartmogul.com/blog/good-customer-churn-rate/", "2022-02-23"),
 "rc": ("https://revenuecat.com/blog/growth/subscription-app-trends-benchmarks-2026", "2026"),
 "os_sub": ("https://blog.opensurvey.co.kr/trendreport/subscription-economy-2026/", "2026-05"),
 "tips": ("https://www.unicornfactory.co.kr/article/2026012511000214016", "2026-01-25"),
 "tips_ann": ("https://www.venturesquare.net/announcement/1035119", "2026"),
 "ychp": ("https://www.venturesquare.net/announcement/1041449", "2026"),
 "chp": ("https://www.venturesquare.net/announcement/1035127", "2026"),
 "b27": ("https://tilnote.io/pages/6b124a289ce5bbb950623e70", "2026"),
 "b27b": ("https://brunch.co.kr/@spark612/94", "2026"),
 "ecom": ("https://biz.newdaily.co.kr/site/data/html/2026/02/02/2026020200320.amp.html", "2026-02-02"),
 "datalab": ("https://www.digitalmarketer.co.kr/insights/naver-datalab-api-data-for-non-developers", "2026"),
 "hol27": ("https://kbthink.com/life/daily/2027-calendar-holidays.html", "2026"),
 "kasi": ("https://astro.kasi.re.kr/kor/life/post/calendarData?year=2027", "2026"),
}

P = []
def p(id, cat, name, value, unit, src, low=None, high=None, est=False, conf="high", note=""):
    url, sd = S[src] if src else ("", "")
    P.append(dict(id=id, category=cat, name_ko=name, value=value, low=low, high=high, unit=unit,
                  is_estimate=est, confidence=conf, source_url=url, source_date=sd, retrieved=D, note=note))

# ---------- 1. 비용: 인건비 ----------
p("min_wage_hourly_2026","cost.labor","최저임금 시급 2026",10320,"KRW/h","mw27",note="2027 결정 기사 내 전년값(3.7% 인상 기준)")
p("min_wage_hourly_2027","cost.labor","최저임금 시급 2027 (확정)",10700,"KRW/h","mw27")
p("min_wage_monthly_2027","cost.labor","최저임금 월 환산 2027 (주40h, 209h)",2236300,"KRW/month","mw27")
p("emp_pension_rate_2027","cost.labor","국민연금 사업주 부담률 2027",0.05,"ratio of wage","nps27",note="총 10.0%(2026 9.5%), 노사 각 절반. 2033년 13%까지 매년 +0.5%p")
p("emp_pension_rate_2026","cost.labor","국민연금 사업주 부담률 2026",0.0475,"ratio of wage","ins26")
p("emp_health_rate_2027","cost.labor","건강보험 사업주 부담률 2027 (동결)",0.03595,"ratio of wage","hi27",note="총 7.19% 동결")
p("emp_ltc_rate_2027","cost.labor","장기요양보험 사업주 부담률 (2026 값 유지 가정)",0.004724,"ratio of wage","ins27",est=True,conf="medium",note="2026: 보수월액의 0.9448%(건보료의 13.14%), 노사 절반. 2027 미발표")
p("emp_ei_unemp_rate_2027","cost.labor","고용보험(실업급여) 사업주 부담률 2027",0.010,"ratio of wage","ei27",low=0.009,high=0.010,est=True,conf="medium",note="정부안 총 1.8%→2.0%. 최종 고시 확인 필요")
p("emp_ei_stability_rate","cost.labor","고용안정·직업능력개발 사업주 부담률 (150인 미만)",0.0025,"ratio of wage","ins26",conf="medium")
p("emp_iaci_rate","cost.labor","산재보험 사업주 부담률 (정보통신·서비스업 평균 가정)",0.007,"ratio of wage","ins27",low=0.006,high=0.009,est=True,conf="low",note="업종별 고시값. 출퇴근재해 0.06%포함 대략치")
p("emp_total_social_rate_2027","cost.labor","4대보험 사업주 부담 합계 2027 (추정)",0.1006,"ratio of wage","ins27",low=0.098,high=0.106,est=True,conf="medium",note="위 항목 합. 시뮬레이션에서 급여×(1+이 값)")
p("retirement_accrual_rate","cost.labor","퇴직금 적립(1/12)",0.0833,"ratio of wage",None,note="근로자퇴직급여보장법: 1년 이상 근무 시 30일분 평균임금/년. 법정 상수")
p("founder_salary_assumption","cost.labor","대표/공동창업자 급여 (시뮬 기본값)",0,"KRW/month",None,low=0,high=2236300,est=True,conf="low",note="창업 초기 무급~최저임금 범위. 팀 결정사항")

# ---------- 1. 비용: 세금 ----------
p("corp_tax_rate_le_200m","cost.tax","법인세 과세표준 2억 이하 (지방세 포함 실효)",0.11,"ratio of taxable income","ctax",note="2026 사업연도부터 국세 10%+지방소득세 1%")
p("corp_tax_rate_200m_20b","cost.tax","법인세 2억~200억 (지방세 포함)",0.22,"ratio of taxable income","ctax")
p("startup_tax_reduction_youth_outside","cost.tax","창업중소기업 세액감면: 청년(15~34) 과밀억제권역 밖",1.0,"ratio of corp tax reduced","ctax_red",note="5년간. 과밀억제권역(서울 등) 안이면 50%. 정보통신업·통신판매업 대상")
p("startup_tax_reduction_youth_inside","cost.tax","창업중소기업 세액감면: 청년 과밀억제권역 안(서울 등)",0.5,"ratio of corp tax reduced","ctax_red")
p("startup_tax_reduction_general_outside","cost.tax","창업중소기업 세액감면: 일반(35+) 과밀억제권역 밖",0.5,"ratio of corp tax reduced","ctax_red",note="과밀억제권역 안은 0%. 연매출 8천만 이하면 청년 수준 적용")
p("vat_rate","cost.tax","부가가치세",0.10,"ratio of supply price",None,note="부가가치세법 제30조 법정세율. 법인은 일반과세자. 매출세액-매입세액 분기별 신고. 해외 B2B SaaS 수출은 영세율 가능")

# ---------- 1. 비용: 결제/플랫폼 수수료 ----------
p("pg_card_fee","cost.payment","PG 카드결제 수수료 (토스페이먼츠 일반)",0.034,"ratio of GMV","toss",low=0.025,high=0.034,note="VAT 별도. 영세·중소 가맹점은 우대 수수료 환급(semo-135 참조). 협상 시 하향")
p("pg_bank_transfer_fee","cost.payment","PG 계좌이체 수수료",0.02,"ratio of GMV","toss",note="건당 최저 200원")
p("pg_virtual_account_fee","cost.payment","PG 가상계좌 수수료",400,"KRW/txn","toss")
p("pg_mobile_fee_digital","cost.payment","휴대폰결제 수수료 (디지털 콘텐츠)",0.07,"ratio of GMV","toss",note="실물 3.5%, 앱 전용 디지털 8%")
p("pg_setup_fee","cost.payment","PG 가입비 (1회)",220000,"KRW","toss")
p("pg_annual_fee","cost.payment","PG 연관리비",110000,"KRW/year","toss")
p("pg_settlement_days","cost.payment","PG 정산주기",5,"days","toss",note="업계 평균 15일")
p("gplay_fee_first_1m","cost.payment","구글플레이 서비스 수수료 (연 첫 $1M, 구독 포함)",0.10,"ratio","gplay",est=False,conf="medium",note="구글플레이 결제 사용 시 한국 +5% 결제수수료 → 15%. 외부결제/링크는 10%. 한국 적용 2026-12월부터(기사)")
p("gplay_fee_with_gpb","cost.payment","구글플레이 결제 이용 시 합계",0.15,"ratio","gplay_kr",conf="medium")
p("appstore_fee_small_business","cost.payment","애플 앱스토어 소규모 사업자 수수료",0.15,"ratio","apple",note="연 다운로드 100만·매출 15억 이하")
p("appstore_fee_standard","cost.payment","애플 앱스토어 표준 수수료",0.30,"ratio","apple")
p("appstore_fee_third_party_kr","cost.payment","애플 한국 제3자 결제 수수료",0.26,"ratio","apple26",conf="medium",note="2022 도입. 최신 변경 여부 확인 필요")

# ---------- 1. 비용: 고정비 ----------
p("bookkeeping_monthly","cost.fixed","법인 세무기장료 (월)",150000,"KRW/month","book",low=120000,high=165000,note="세무사 1,324명 중앙값/중간 50%")
p("tax_adjustment_annual","cost.fixed","법인세 결산조정료 (연 1회)",600000,"KRW/year","book",low=300000,high=1500000,est=True,conf="low",note="출처는 별도 청구만 언급. 매출 규모 비례, 추정")
p("virtual_office_monthly","cost.fixed","비상주 사무실(주소지) 월비용",50000,"KRW/month","office",low=25000,high=100000,conf="medium",note="강남 5~10만, 강북·외곽 2~5만. 과밀억제권역 밖 주소는 세액감면 유리")
p("coworking_hotdesk_monthly","cost.fixed","공유오피스 자유석 1인 월비용",250000,"KRW/person/month","office",low=150000,high=300000,conf="medium")
p("coworking_private_room_monthly","cost.fixed","공유오피스 개인실 월비용",700000,"KRW/month","office",low=400000,high=1000000,conf="medium",note="4인실은 더 비쌈(추정 120~250만)")
p("saas_tools_monthly","cost.fixed","업무툴·클라우드·도메인 등 (4인)",400000,"KRW/month",None,low=200000,high=1000000,est=True,conf="low",note="Workspace, 클라우드, AI API 등. 아이디어별로 조정")

# ---------- 2. 고객획득 ----------
p("naver_sa_cpc_avg","acq.ads","네이버 파워링크 평균 CPC",530,"KRW/click","nv_pl",conf="medium",note="2024 네이버 비즈니스 플랫폼 리포트 인용. 상위3위 평균 약 850원")
p("naver_sa_cpc_top3","acq.ads","네이버 파워링크 상위 3위 평균 CPC",850,"KRW/click","nv_pl",conf="medium")
p("naver_sa_min_bid","acq.ads","네이버 파워링크 최소 입찰가",70,"KRW/click","nv_pl")
p("naver_sa_ctr","acq.ads","네이버 파워링크 CTR",0.015,"ratio","nv_pl",low=0.008,high=0.024,conf="medium",note="모바일 2.3%, PC 1.1%")
p("naver_sa_cpc_competitive","acq.ads","네이버 경쟁 업종 CPC (교육/인테리어 등)",1600,"KRW/click","nv_ind",low=700,high=3800,conf="medium",note="대행사 벤치마크 2026 상반기. 학원 1,600 / 인테리어 2,200 / 법무·세무 3,800 / 요식 700")
p("meta_cpm_kr","acq.ads","메타(인스타) CPM 한국",9500,"KRW/1000imp","meta_kr",low=4000,high=16000,est=True,conf="low",note="실무자 캠페인 6건 기반. 피드 11,500/스토리 9,500/릴스 6,900")
p("meta_cpc_kr","acq.ads","메타(인스타) CPC 한국",1200,"KRW/click","meta_kr",low=500,high=2400,est=True,conf="low")
p("meta_ctr_kr","acq.ads","메타(인스타) CTR 한국",0.016,"ratio","meta_kr",low=0.009,high=0.021,est=True,conf="low")
p("google_search_cpc_global","acq.ads","구글 검색광고 CPC (글로벌 평균, 한국 미확보)",5.42,"USD/click","gads",est=True,conf="low",note="미국 중심 2026 벤치마크. 한국은 네이버 CPC 대비 0.7~1.5배로 가정 권장")
p("google_search_cvr_global","acq.ads","구글 검색광고 전환율 (글로벌)",0.0818,"ratio","gads",conf="low",note="Business Services 4.85%")
p("kakao_bizboard_cpm","acq.ads","카카오 비즈보드 CPM (추정)",4000,"KRW/1000imp","kakao",low=2000,high=8000,est=True,conf="very_low",note="공개 수치 미확보. 출처는 과금방식(CPC/CPM/CPA)만 확인. 실제 집행 데이터로 대체 필요")
p("kakao_bizboard_cpc","acq.ads","카카오 비즈보드 CPC (추정)",400,"KRW/click","kakao",low=200,high=1000,est=True,conf="very_low")
p("landing_cvr_lead","acq.funnel","랜딩 → 문의/가입 전환율",0.03,"ratio","nv_ind",low=0.02,high=0.05,est=True,conf="medium",note="실무 가정치 2~5%. 메타 DTC 랜딩 1.8~4.5%")
p("ecom_purchase_cvr","acq.funnel","쇼핑몰 방문 → 구매 전환율",0.02,"ratio","meta_kr",low=0.01,high=0.034,est=True,conf="low")
p("cpc_formula","acq.funnel","허용 최대 CPC 공식",None,"formula","cpc_formula",note="max_CPC = target_CPA × CVR")
p("b2b_saas_churn_monthly_lowarpa","acq.retention","B2B SaaS 월 고객이탈률 (ARPA<$25)",0.061,"ratio/month","cm_churn",low=0.04,high=0.08,conf="medium",note="글로벌, 2021-22 데이터. 한국 전용 공개 통계 없음")
p("b2b_saas_churn_monthly_higharpa","acq.retention","B2B SaaS 월 고객이탈률 (ARPA>$500)",0.022,"ratio/month","cm_churn",conf="medium")
p("b2c_trial_to_paid_hard_paywall","acq.retention","B2C 앱 체험→유료 전환 (하드페이월, D35 중앙값)",0.107,"ratio","rc",note="RevenueCat 2026 글로벌. 체험기간 17~32일이면 42.5%")
p("b2c_trial_to_paid_freemium","acq.retention","B2C 앱 체험→유료 전환 (프리미엄)",0.021,"ratio","rc")
p("b2c_annual_sub_cancel_y1","acq.retention","연간구독 1년 내 해지율",0.72,"ratio/year","rc")
p("b2c_yearly_retention_12m","acq.retention","연간구독자 1년 후 유지율",0.275,"ratio","rc",low=0.27,high=0.28)
p("b2c_monthly_churn_estimate","acq.retention","B2C 월구독 월 이탈률 (추정)",0.12,"ratio/month","rc",low=0.08,high=0.20,est=True,conf="low",note="AI앱 12개월 유지 9~12% 등에서 역산한 대략치. 한국 원자료는 오픈서베이 구독경제 리포트(유료 다운로드)")

# ---------- 3. 지원사업 ----------
p("tips_rnd_max","funding.tips","TIPS R&D 지원 최대 (2026 일반트랙)",800000000,"KRW","tips",note="일반·딥테크 트랙 통합. 2026 800개사 선정, 650개사 사업화 연계")
p("tips_operator_invest_min_capital","funding.tips","TIPS 운영사 선투자 최소 (수도권)",200000000,"KRW","tips",note="비수도권 1억 유지. 지분 투자 필수 → 'VC 없이' 선호와 충돌, 시뮬에선 옵션으로")
p("tips_operator_invest_min_regional","funding.tips","TIPS 운영사 선투자 최소 (비수도권)",100000000,"KRW","tips")
p("tips_lead_time_months","funding.tips","TIPS 투자유치→선정→첫 집행 소요",6,"months","tips_ann",low=4,high=9,est=True,conf="low",note="3개월 내 매출 목표 기간에는 현금 유입 불가로 가정")
p("ychp_avg_grant_2026","funding.package","예비창업패키지 평균 사업화자금 2026",40000000,"KRW","ychp",note="사업자등록·법인 대표권 없는 자만. 이미 법인이면 대상 아님(대표 외 팀원 명의 신청 가능성은 공고 확인)")
p("ychp_apply_window_2026","funding.package","예비창업패키지 접수 2026",None,"date","ychp",note="2026-03-06 ~ 2026-03-24")
p("chp_avg_grant_2026","funding.package","초기창업패키지 평균 사업화자금 2026",50000000,"KRW","chp",high=100000000,note="업력 3년 이내. 서류→심층인터뷰→발표 3단계")
p("chp_apply_window_2026","funding.package","초기창업패키지 접수 2026",None,"date","chp",note="2026-01-23 ~ 2026-02-13. 2027도 1~2월 공고 예상(추정)")
p("chp_selfpay_ratio","funding.package","초기창업패키지 자부담 비율 (추정)",0.3,"ratio of total budget","chp",est=True,conf="low",note="통상 총사업비 30%(현금10%+현물20%) 관행. 2027 공고문 확인 필요")
p("grant_first_cash_lag_months","funding.package","공고~첫 자금 집행 소요 (추정)",3,"months","chp",low=2,high=4,est=True,conf="low",note="접수→선정(약 2개월)→협약. 정부지원금은 후불/카드 집행형, 인건비 일부만")
p("mo_du_startup_budget_2027","funding.package","2027 '모두의 창업' 예산",441100000000,"KRW","b27",note="예창패·도전K스타트업 통합, 연 2회 약 2만명. 1인당 금액은 공고 대기")
p("grant_win_rate_estimate","funding.package","창업패키지 선정률 (추정)",0.1,"ratio","chp",low=0.05,high=0.2,est=True,conf="low",note="경쟁률 통상 10:1 내외 보도 기반 추정")

# ---------- 4. 시장규모 ----------
p("kr_online_shopping_2025","market.size","국내 온라인쇼핑 거래액 2025",272039800000000,"KRW/year","ecom",note="+4.9% YoY. 음식서비스 41.5조, 직구 8.5조, 역직구 3.0조")
p("kr_online_shopping_growth_2025","market.size","온라인쇼핑 성장률 2025",0.049,"ratio/year","ecom")

# ---------- 5. 시즌성 ----------
p("hol_seollal_2027","season.calendar","설 연휴 2027",None,"date","hol27",note="2027-02-06 ~ 02-09 (설날 02-07)")
p("hol_chuseok_2027","season.calendar","추석 연휴 2027",None,"date","hol27",note="2027-09-14 ~ 09-16 (추석 09-15)")
p("season_holiday_b2b_mult","season.multiplier","명절 주간 B2B 수요 배수",0.6,"x baseline",None,low=0.4,high=0.8,est=True,conf="low")
p("season_holiday_b2c_gift_mult","season.multiplier","명절 직전 2주 B2C 선물/커머스 배수",1.4,"x baseline",None,low=1.1,high=2.0,est=True,conf="low")
p("season_dec_b2b_budget_mult","season.multiplier","11~12월 기업·공공 연말 예산집행 B2B 배수",1.3,"x baseline",None,low=1.1,high=1.6,est=True,conf="low")
p("season_jan_feb_b2b_mult","season.multiplier","1~2월 B2B 신규예산 확정 전 배수",0.8,"x baseline",None,low=0.6,high=1.0,est=True,conf="low")
p("season_march_edu_mult","season.multiplier","3월·9월 신학기 교육/학생 배수",1.5,"x baseline",None,low=1.2,high=2.0,est=True,conf="low")
p("season_nov_sale_b2c_mult","season.multiplier","11월 코리아세일페스타·블프 B2C 배수",1.3,"x baseline",None,low=1.1,high=1.6,est=True,conf="low")
p("season_summer_b2b_mult","season.multiplier","7월 말~8월 초 휴가철 B2B 배수",0.85,"x baseline",None,low=0.7,high=1.0,est=True,conf="low")

# 데이터 소스 카탈로그 (값 없음)
SOURCES = [
 {"id":"kosis","name":"KOSIS 국가통계포털 (OpenAPI)","url":"https://kosis.kr/openapi/","use":"업종별 사업체수·매출, 인구·가구 → TAM/SAM"},
 {"id":"kostat_ecommerce","name":"통계청 온라인쇼핑동향 (월간)","url":"https://kostat.go.kr","use":"상품군별 온라인 거래액·월별 시즌성"},
 {"id":"datago","name":"공공데이터포털","url":"https://www.data.go.kr","use":"사업자 현황, 상권정보 API 등"},
 {"id":"sbiz_sangwon","name":"소상공인시장진흥공단 상가(상권)정보 API","url":"https://www.data.go.kr","use":"업종별 소상공인 사업체 수(B2SMB SaaS 타깃 수)"},
 {"id":"opendart","name":"OpenDART 전자공시 API","url":"https://opendart.fss.or.kr","use":"경쟁사 매출·영업이익 (외감 법인)"},
 {"id":"nipa_sw","name":"NIPA/과기정통부 SW산업실태조사, SPRi","url":"https://www.spri.kr","use":"SW·SaaS 시장규모"},
 {"id":"mss_startup","name":"중기부 창업기업실태조사","url":"https://www.mss.go.kr","use":"창업기업 생존율·매출 분포"},
 {"id":"kocca","name":"KOCCA 콘텐츠산업통계·OTT 트렌드","url":"https://www.kocca.kr","use":"콘텐츠/구독 시장"},
 {"id":"kisa_internet","name":"과기정통부·NIA 인터넷이용실태조사","url":"https://www.nia.or.kr","use":"연령별 온라인 이용률"},
 {"id":"naver_datalab","name":"네이버 데이터랩 검색어 트렌드/쇼핑인사이트 (NAVER API HUB)","url":"https://api.ncloud-docs.com/docs/naver-api-hub-search-trend","use":"상대 검색지수(0~100) 월별 추이·시즌성"},
 {"id":"naver_searchad_api","name":"네이버 검색광고 API 키워드도구 (RelKwdStat)","url":"https://github.com/naver/searchad-apidoc","use":"키워드 월간 절대 검색수(PC/모바일) 추정, 예상 CPC → 수요 규모"},
 {"id":"kstartup","name":"K-Startup 사업공고","url":"https://www.k-startup.go.kr","use":"지원사업 공고·일정"},
 {"id":"kasi_calendar","name":"한국천문연구원 월력요항 2027","url":"https://astro.kasi.re.kr/kor/life/post/calendarData?year=2027","use":"공휴일 공식 확인"},
]

json.dump({"meta":{"generated":D,"currency":"KRW","scope":"온라인 전용·비규제·4인 법인, 아이디어 무관 공통 파라미터",
                   "fields":"value=기본값, low/high=몬테카를로 범위, is_estimate=추정 여부, confidence=high/medium/low/very_low"},
           "params":P,"data_sources":SOURCES},
          open(OUT+"kr_sim_params.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
with open(OUT+"kr_sim_params.csv","w",encoding="utf-8-sig",newline="") as f:
    w=csv.DictWriter(f,fieldnames=list(P[0].keys())); w.writeheader(); w.writerows(P)
print(len(P),"params")
