"""Shuffle six final replies locally. Keep the answer key away from the reader."""
import argparse
import json
from pathlib import Path
import random


def prepare(files, out):
    if len(files) != 6 or len({p.resolve() for p in files}) != 6:
        raise ValueError('Supply six distinct reply files, grouped by topic')
    bodies = [p.read_text(encoding='utf-8').strip() for p in files]
    if not all(bodies):
        raise ValueError('Empty classroom response')
    reading, key = [], {}
    for group in range(2):
        order = list(range(group * 3, group * 3 + 3))
        random.SystemRandom().shuffle(order)
        for letter, index in zip('ABC', order):
            label = f'{group+1}{letter}'
            key[label] = str(files[index])
            reading.append(f'# {label}\n\n{bodies[index]}\n')
    out.mkdir(exist_ok=False)
    (out / 'reading.md').write_text('\n---\n\n'.join(reading), encoding='utf-8')
    (out / 'key.json').write_text(json.dumps(key, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', type=Path, nargs=6)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.files, args.out)
