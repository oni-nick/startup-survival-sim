import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def write_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w',
                                     encoding='utf-8', newline='\n') as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def write_json(path, value):
    write_text(path, json_text(value) + '\n')


@contextmanager
def file_lock(path, timeout=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        if os.name == 'nt':
            import msvcrt

            def lock(mode):
                stream.seek(0)
                msvcrt.locking(stream.fileno(), mode, 1)

            acquire, release = msvcrt.LK_NBLCK, msvcrt.LK_UNLCK
        else:
            import fcntl

            def lock(mode):
                fcntl.flock(stream, mode)

            acquire, release = fcntl.LOCK_EX | fcntl.LOCK_NB, fcntl.LOCK_UN
        end = time.monotonic() + timeout
        while True:
            try:
                lock(acquire)
                break
            except OSError as error:
                if time.monotonic() >= end:
                    raise TimeoutError(f'파일 잠금 획득 실패: {path}') from error
                time.sleep(0.1)
        try:
            yield
        finally:
            lock(release)
