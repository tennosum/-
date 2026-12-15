"""Compare KK body and outfit PMX 2.0 rest joints and native skin weights."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import struct

from inspect_kk import inspect_pmx


def scan(path):
    stats, names = inspect_pmx(path)
    n = len(names)
    errors = Counter(unbound=0, bad_weight=0, bad_sum=0, invalid_active_index=0,
                     invalid_unused_index=0)
    used = set()
    influences = Counter()
    max_error = 0.0
    joints = []
    with path.open('rb') as f:
        def skip(count):
            f.seek(count, 1)

        def integer(size=4, signed=False):
            return int.from_bytes(f.read(size), 'little', signed=signed)

        def floats(count):
            return struct.unpack(f'<{count}f', f.read(count * 4))

        def string():
            skip(integer())

        skip(9)
        _, uv, vertex, texture, _, bone, _, _ = f.read(8)
        for _ in range(4):
            string()
        for _ in range(integer()):
            skip(32 + uv * 16)
            mode = integer(1)
            ids = [integer(bone, True) for _ in range((1, 2, 4, 2)[mode])]
            if mode == 0:
                weights = (1.0,)
            elif mode == 2:
                weights = floats(4)
            else:
                w, = floats(1)
                weights = (w, 1 - w)
                if mode == 3:
                    skip(36)
            skip(4)
            active = set()
            for index, weight in zip(ids, weights):
                if not 0 <= weight <= 1:
                    errors['bad_weight'] += 1
                if weight == 0:
                    if index != -1 and not 0 <= index < n:
                        errors['invalid_unused_index'] += 1
                elif not 0 <= index < n:
                    errors['invalid_active_index'] += 1
                elif math.isfinite(weight) and weight > 0:
                    active.add(index)
            used.update(active)
            influences[len(active)] += 1
            errors['unbound'] += not active
            diff = abs(sum(weights) - 1)
            errors['bad_sum'] += not diff <= 1e-5
            if math.isfinite(diff):
                max_error = max(diff, max_error)
        skip(integer() * vertex)
        for _ in range(integer()):
            string()
        for _ in range(integer()):
            string()
            string()
            skip(66 + texture * 2)
            skip(1 if integer(1) else texture)
            string()
            skip(4)
        if integer() != n:
            raise ValueError("Inconsistent bone count")
        for name in names:
            string()
            string()
            pos = floats(3)
            if not all(map(math.isfinite, pos)):
                raise ValueError("Non-finite rest joint")
            joints.append((name, integer(bone, True), pos))
            skip(4)
            flags = integer(2)
            skip(bone if flags & 1 else 12)
            for mask, size in [(0x300, bone + 4), (0x400, 12), (0x800, 24), (0x2000, 4)]:
                if flags & mask:
                    skip(size)
            if flags & 32:
                skip(bone + 8)
                for _ in range(integer()):
                    skip(bone)
                    if integer(1):
                        skip(24)
    for start in range(n):
        node = start
        visited = set()
        while node != -1:
            if not 0 <= node < n or node in visited:
                raise ValueError("Invalid or cyclic bone hierarchy")
            visited.add(node)
            node = joints[node][1]
    return dict(vertices=stats['vertices'], bones=n, weighted_bones=len(used),
                roots=sum(j[1] == -1 for j in joints), influences=influences,
                max_finite_sum_error=max_error, **errors), joints, used


def audit(root):
    body, a, u = scan(root / 'model.pmx')
    outfit, b, v = scan(root / 'Outfit 00' / 'model.pmx')
    result = dict(body=body, outfit=outfit, same_names=[j[0] for j in a] == [j[0] for j in b])
    if result['same_names']:
        distances = [math.dist(x[2], y[2]) for x, y in zip(a, b)]
        result.update(parent_mismatches=sum(x[1] != y[1] for x, y in zip(a, b)),
                      rest_mismatches=sum(d > 1e-6 for d in distances),
                      max_rest_delta=max(distances, default=0), weighted_union=len(u | v))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    print(json.dumps(audit(parser.parse_args().root), indent=2))
