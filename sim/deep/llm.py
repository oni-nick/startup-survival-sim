"""로컬 Codex CLI와 영속 호출 예산."""

import hashlib
import subprocess
from pathlib import Path

from sim.deep.storage import file_lock, json_text, read_json, write_json

ROOT = Path(__file__).resolve().parent
CODEX = Path(r'C:\Users\nicho\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe')
RUN_LIMIT = 46
TOTAL_LIMIT = 700
CALL_TIMEOUT = 300


class Unavailable(RuntimeError):
    """플레이북 결정이 필요한 호출 실패."""


def invoke_codex(role, prompt):
    payload = (
        f'역할: {role}\n'
        '가상 사업 시뮬레이션이다. 아래 자료만 사용한다. 도구, 파일, 웹에 접근하지 않는다. '
        '실제 발송이나 외부 작업을 수행하지 않는다. 요구된 JSON만 출력한다.\n\n'
        f'{prompt}'
    )
    result = subprocess.run(
        [str(CODEX), 'exec', '-s', 'read-only', '--ephemeral', '-m', 'gpt-6.2-sol', '-'],
        input=payload, capture_output=True, encoding='utf-8', errors='replace',
        check=True, timeout=CALL_TIMEOUT, cwd=ROOT.parents[1],
    )
    return result.stdout


class Client:
    def __init__(self, cache_dir=ROOT / 'cache', budget_path=ROOT / 'budget.json',
                 run_id='standalone', llm_budget=RUN_LIMIT, backend=invoke_codex):
        self.cache_dir = Path(cache_dir)
        self.budget_path = Path(budget_path)
        self.run_id = run_id
        self.llm_budget = llm_budget
        self.backend = backend
        self.calls = 0

    def reserve(self):
        with file_lock(self.budget_path.with_suffix('.lock'), timeout=10):
            data = read_json(self.budget_path) if self.budget_path.exists() else {
                'llm_budget': TOTAL_LIMIT, 'runs': {},
            }
            spent = data['runs'].get(self.run_id, 0)
            if spent >= self.llm_budget or sum(data['runs'].values()) >= data['llm_budget']:
                raise Unavailable('LLM 호출 예산 소진')
            data['runs'][self.run_id] = spent + 1
            write_json(self.budget_path, data)

    def call(self, role, prompt):
        key = hashlib.sha256(json_text([role, prompt]).encode('utf-8')).hexdigest()
        path = self.cache_dir / f'{key}.json'
        try:
            with file_lock(path.with_suffix('.lock'), timeout=CALL_TIMEOUT + 15):
                if path.exists():
                    result = read_json(path)
                else:
                    self.reserve()
                    self.calls += 1
                    try:
                        response = self.backend(role, prompt).strip()
                        result = {'response': response} if response else {'error': 'LLM 응답이 비어 있음'}
                    except subprocess.TimeoutExpired:
                        result = {'error': 'LLM 응답 시간 초과'}
                    except (OSError, subprocess.SubprocessError) as error:
                        result = {'error': f'로컬 Codex 실행 실패 ({type(error).__name__})'}
                    write_json(path, result)
        except (OSError, ValueError, KeyError) as error:
            raise Unavailable(f'LLM 캐시 또는 예산 저장소 오류 ({type(error).__name__})') from error
        if 'error' in result:
            raise Unavailable(result['error'])
        return result['response']


def call(role, prompt) -> str:
    return Client().call(role, prompt)
