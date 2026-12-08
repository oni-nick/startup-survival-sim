"""한국 운영 일정. 영업일이 속한 달에서 시간을 집계한다."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

TAX_SOURCE = 'https://www.nts.go.kr/nts/ad/taxSchdul/selectList.do?mi=135747&taxMonth=&taxYear=2026'
INSURANCE_SOURCE = 'https://si4n.nhis.or.kr/popup/notiPopup.html'
CALENDAR_SOURCE = {
    2027: 'https://astro.kasi.re.kr/kor/life/post/calendarData?search_year=2027',
    2028: 'https://astro.kasi.re.kr/kor/life/post/calendarData?search_year=2028',
}
# 월력요항 발표 전 달력자료는 추정으로 취급한다.
HOLIDAYS = {
    2027: {1: (1,), 2: (6, 7, 8, 9), 3: (1,), 5: (1, 3, 5, 13), 6: (6,),
           7: (17, 19), 8: (15, 16), 9: (14, 15, 16), 10: (3, 4, 9, 11), 12: (25, 27)},
    2028: {1: (1, 26, 27, 28), 3: (1,), 4: (12,), 5: (1, 2, 5), 6: (6,),
           7: (17,), 8: (15,), 10: (2, 3, 4, 5, 9), 12: (25,)},
}
HOLIDAY_GAPS = {(2027, 2): (6, 7, 8, 9), (2027, 9): (14, 15, 16),
                (2028, 1): (26, 27, 28), (2028, 10): (2, 3, 4, 5)}
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Task:
    kind: str
    due: date
    hours: float
    source_url: str


@dataclass(frozen=True)
class Week:
    monday: date
    friday: date
    days: tuple[date, ...]
    work_days: int
    holiday_days: int
    tasks: tuple[Task, ...]


def business_day(day):
    return day.weekday() < 5 and day.day not in HOLIDAYS[day.year].get(day.month, ())


def next_business_day(day):
    while not business_day(day):
        day += DAY
    return day


def offset_month(year, month, offset):
    year, zero_month = divmod(year * 12 + month - 1 + offset, 12)
    return year, zero_month + 1


def filing_tasks(year, month):
    # 개별 업무시간은 추정. 월말 연장 기한은 다음 월에도 수집한다.
    tasks = [Task('withholding', next_business_day(date(year, month, 10)), 2, TAX_SOURCE),
             Task('insurance', next_business_day(date(year, month, 10)), 2, INSURANCE_SOURCE)]
    if month in (1, 4, 7, 10):
        tasks.append(Task('vat', next_business_day(date(year, month, 25)), 6, TAX_SOURCE))
    if month == 3:
        tasks.append(Task('corporate_tax', next_business_day(date(year, month, 31)), 8, TAX_SOURCE))
    return tasks


def month_weeks(year, month):
    first = date(year, month, 1)
    last = date(year, month, monthrange(year, month)[1])
    monday = first - first.weekday() * DAY
    tasks = filing_tasks(year, month)
    if year > min(HOLIDAYS) or month > 1:
        tasks += filing_tasks(*offset_month(year, month, -1))
    weeks = []
    while monday <= last:
        friday = monday + 4 * DAY
        days = tuple(monday + n * DAY for n in range(5) if first <= monday + n * DAY <= last)
        if days:
            weeks.append(Week(monday, friday, days, sum(map(business_day, days)),
                              sum(day.day in HOLIDAY_GAPS.get((year, month), ()) for day in days),
                              tuple(task for task in tasks if task.due in days)))
        monday += 7 * DAY
    return weeks
