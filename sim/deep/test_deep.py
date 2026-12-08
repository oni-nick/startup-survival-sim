import json
import subprocess

import pytest

from sim.deep import llm
from sim.deep.calendar import month_weeks
from sim.deep import run as deep_run
from sim.deep.run import run


class FakeBackend:
    def __init__(self):
        self.roles = []

    def __call__(self, role, prompt):
        self.roles.append(role)
        if role == 'artifacts':
            return json.dumps({'landing': '광고 주문을 비교하세요. 예시를 확인하세요.'})
        return json.dumps({'note': '시제품 검증을 우선한다.'})


def client(tmp_path, backend, limit=46, run_id='test'):
    return llm.Client(tmp_path / 'cache', tmp_path / 'budget.json', run_id, limit, backend)


def test_cached_replay_uses_no_backend(tmp_path):
    first = FakeBackend()
    run('3', 19, tmp_path / 'first', months=2, client=client(tmp_path, first))
    assert {'board', 'artifacts'} <= set(first.roles)
    second = FakeBackend()
    run('3', 19, tmp_path / 'second', months=2, client=client(tmp_path, second, run_id='replay'))
    assert second.roles == []
    for relative in ('weeks.jsonl', 'board/month_02.md', 'artifacts/month_02.md', 'summary.json'):
        assert (tmp_path / 'first' / relative).read_bytes() == (tmp_path / 'second' / relative).read_bytes()


def test_resume_matches_uninterrupted_run(tmp_path):
    fake = FakeBackend()
    out = tmp_path / 'resume'
    adapter = client(tmp_path, fake)
    run('3', 19, out, months=1, client=adapter)
    report = out / 'board' / 'month_01.md'
    original = report.read_bytes()
    report.unlink()
    with pytest.raises(ValueError):
        run('3', 20, out, months=2, client=adapter)
    run('3', 19, out, months=2, client=adapter)
    assert original == report.read_bytes()
    full = tmp_path / 'full'
    run('3', 19, full, months=2, client=adapter)
    assert (out / 'weeks.jsonl').read_bytes() == (full / 'weeks.jsonl').read_bytes()
    assert (out / 'summary.json').read_bytes() == (full / 'summary.json').read_bytes()
    weeks = [json.loads(line) for line in (out / 'weeks.jsonl').read_text(encoding='utf-8').splitlines()]
    assert weeks[0]['plan']['team_note'] == ''
    assert weeks[-1]['plan']['team_note'] == '시제품 검증을 우선한다.'
    assert all(len(w['plan']['roles']) == 4 for w in weeks)
    assert all(role['used_hours'] <= role['available_hours'] <= 40
               for week in weeks for role in week['plan']['roles'].values())


def test_resume_after_checkpoint_before_reports(tmp_path, monkeypatch):
    fake = FakeBackend()
    out = tmp_path / 'interrupted'
    adapter = client(tmp_path, fake)

    def interrupt(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(deep_run, 'publish_outputs', interrupt)
        with pytest.raises(KeyboardInterrupt):
            run('3', 19, out, months=2, client=adapter)
    assert (out / 'checkpoints' / 'month_01.json').exists()
    assert not (out / 'board' / 'month_01.md').exists()
    fake.roles.clear()
    run('3', 19, out, months=2, client=adapter)
    assert fake.roles.count('artifacts') == 1
    assert (out / 'board' / 'month_01.md').exists()
    assert (out / 'board' / 'month_02.md').exists()


def test_timeout_consumes_budget_once_and_is_cached(tmp_path):
    roles = []

    def timeout(role, prompt):
        roles.append(role)
        raise subprocess.TimeoutExpired('codex', 300)

    adapter = client(tmp_path, timeout, limit=1)
    with pytest.raises(llm.Unavailable, match='시간'):
        adapter.call('board', 'a')
    with pytest.raises(llm.Unavailable, match='시간'):
        adapter.call('board', 'a')
    with pytest.raises(llm.Unavailable, match='예산'):
        client(tmp_path, timeout, limit=1).call('board', 'b')
    assert roles == ['board']


def test_total_budget_is_shared_across_runs(tmp_path):
    fake = FakeBackend()
    adapter = client(tmp_path, fake)
    adapter.budget_path.write_text('{"llm_budget": 1, "runs": {}}', encoding='utf-8')
    adapter.call('board', 'first')
    replay = client(tmp_path, fake, run_id='another')
    assert json.loads(replay.call('board', 'first')) == {'note': '시제품 검증을 우선한다.'}
    with pytest.raises(llm.Unavailable, match='예산'):
        replay.call('board', 'second')
    assert fake.roles == ['board']


def test_calendar_keeps_filing_and_holiday_in_operating_weeks():
    january = month_weeks(2027, 1)
    february = month_weeks(2027, 2)
    april = month_weeks(2027, 4)
    events = {task.kind: task.due.isoformat() for week in january for task in week.tasks}
    assert events['withholding'] == '2027-01-11'
    assert events['insurance'] == '2027-01-11'
    assert events['vat'] == '2027-01-25'
    assert sum(week.holiday_days for week in february) == 2
    assert any(task.kind == 'vat' and task.due.day == 26 for week in april for task in week.tasks)


def test_rule_fallback_still_produces_closed_month_reports(tmp_path):
    fake = FakeBackend()
    out = tmp_path / 'run'
    result = run('3', 19, out, months=18, client=client(tmp_path, fake, limit=0), capital=0)
    assert not fake.roles
    assert result['failed']
    assert len(list((out / 'board').glob('month_*.md'))) == 18
    assert '예산' in (out / 'board' / 'month_01.md').read_text(encoding='utf-8')
    assert '가격표' in (out / 'artifacts' / 'month_01.md').read_text(encoding='utf-8')
