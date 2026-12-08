"""아이디어 카드와 연결 입력의 명령줄 검증기."""

import argparse
import sys

from yaml import YAMLError

from sim.schema import load_inputs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('idea_yaml')
    parser.add_argument('--assets-dir')
    args = parser.parse_args(argv)
    try:
        card, _, _ = load_inputs(args.idea_yaml, args.assets_dir)
    except (ValueError, OSError, YAMLError) as error:
        print(f'입력 검증 실패: {error}', file=sys.stderr)
        return 1
    print(f'입력 검증 통과: {card.id}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
