import csv
import json
import shutil
import subprocess
import sys

import pyarrow.parquet as pq

from sim.run import SCENARIOS, idea_index
from sim.tests.test_engine import FIXTURE


def test_validate_and_run_shortlist(tmp_path):
    for folder in ('ideas', 'personas', 'playbooks'):
        (tmp_path / folder).mkdir()
    card = tmp_path / 'ideas' / '57-k1.yaml'
    shutil.copyfile(FIXTURE, card)
    persona = tmp_path / 'personas' / '57-k1.jsonl'
    persona.write_text('{"id":"p", "segment":"오타"}\n', encoding='utf-8')
    command = [sys.executable, '-m', 'sim.validate_card', str(card), '--assets-dir', str(tmp_path)]
    assert subprocess.run(command, capture_output=True).returncode == 1
    persona.write_text(json.dumps({'id': 'p', 'segment': '소기업'}) + '\n', encoding='utf-8')
    (tmp_path / 'playbooks' / '57-k1.yaml').write_text(
        'rules: [{condition: always, action: {price_krw_month: 80000}}]\n', encoding='utf-8',
    )
    assert subprocess.run(command, capture_output=True).returncode == 0
    shortlist = tmp_path / 'shortlist.csv'
    shortlist.write_text('rank,id\n1,57-k1\n', encoding='utf-8')
    runs, summary = tmp_path / 'runs', tmp_path / 'summary.csv'
    subprocess.run([
        sys.executable, '-m', 'sim.run', '--ideas', 'shortlist', '--shortlist', str(shortlist),
        '--cards-dir', str(card.parent), '--assets-dir', str(tmp_path), '--runs-dir', str(runs),
        '--summary', str(summary), '--reps', '1', '--playbook-reps', '1', '--policy', 'both', '--no-grants',
    ], check=True, capture_output=True)
    with summary.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 18
    assert {row['scenario'] for row in rows} == {scenario.key for scenario in SCENARIOS}
    assert all(row['execution_difficulty'] and 0 <= float(row['sim_score']) <= 100 for row in rows)
    scenario = runs / '57-k1' / '300000000_C'
    rule = pq.read_table(scenario / 'run_0.parquet').to_pylist()
    playbook = pq.read_table(scenario / 'playbook' / 'run_0.parquet').to_pylist()
    assert len(rule) == len(playbook) == 18
    assert rule[0]['seed'] == playbook[0]['seed'] == 1000 * idea_index('57-k1')
    assert rule[0]['price_krw_month'] < playbook[0]['price_krw_month']
