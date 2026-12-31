"""Manga reading order: panel by panel, top to bottom, right to left.

Ported from Koharu's order.rs (Copyright Mayo Takanashi, MIT OR Apache-2.0). See NOTICE.md."""
from __future__ import annotations
import math

Box = tuple[float, float, float, float]


def area(b) -> float:
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def overlap(a, b) -> float:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def share(inner, outer) -> float:
    return overlap(inner, outer) / area(inner) if area(inner) else 0


def _gap(a, b) -> float:
    return math.hypot(max(b[0] - a[2], a[0] - b[2], 0), max(b[1] - a[3], a[1] - b[3], 0))


def reading_order(texts: list[Box], panels: list[Box], right_to_left: bool = True) -> list[int]:
    """Indexes of `texts` in the order they're read."""
    boxes = [tuple(map(float, b)) for b in texts] + [tuple(map(float, b)) for b in panels]
    if not right_to_left and boxes:
        far = max(b[2] for b in boxes)
        boxes = [(far - b[2], b[1], far - b[0], b[3]) for b in boxes]
    n = len(texts)
    ps = range(n, len(boxes))
    inside: dict[int, list[int]] = {p: [] for p in ps}
    page: list[int] = []
    for p in ps:
        outer = [q for q in ps if area(boxes[q]) > area(boxes[p]) and share(boxes[p], boxes[q]) >= .9]
        (inside[min(outer, key=lambda q: area(boxes[q]))] if outer else page).append(p)

    def holder(i):
        holding = [(share(boxes[i], boxes[p]), -area(boxes[p]), p) for p in ps if share(boxes[i], boxes[p]) >= .25]
        if holding:
            return max(holding)[2]
        if not len(ps):
            return None
        height = max(boxes[i][3] - boxes[i][1], 1e-6)
        spans = lambda p: (min(boxes[p][3], boxes[i][3]) - max(boxes[p][1], boxes[i][1])) / height
        if spans(min(ps, key=lambda p: _gap(boxes[i], boxes[p]))) <= 0:
            return None
        beside = [p for p in ps if spans(p) >= .5]
        return min(beside, key=lambda p: _gap(boxes[i], boxes[p])) if beside else None

    for i in range(n):
        h = holder(i)
        (page if h is None else inside[h]).append(i)

    def split(items, axis):
        groups, end = [], -math.inf
        for i in sorted(items, key=lambda i: boxes[i][axis]):
            if groups and boxes[i][axis] < end:
                groups[-1].append(i)
            else:
                groups.append([i])
            end = max(end, boxes[i][axis + 2])
        return groups

    def before(i, j):
        for e in (0, .1, .2, .3, .4, .5):
            a, b = ([x[0] + (x[2] - x[0]) * e, x[1] + (x[3] - x[1]) * e, x[2] - (x[2] - x[0]) * e, x[3] - (x[3] - x[1]) * e] for x in (boxes[i], boxes[j]))
            if a[3] <= b[1] or b[3] <= a[1]:
                return a[3] <= b[1]
            if a[0] >= b[2] or b[0] >= a[2]:
                return a[0] >= b[2]
        return (boxes[i][1] + boxes[i][3], -boxes[i][0] - boxes[i][2]) < (boxes[j][1] + boxes[j][3], -boxes[j][0] - boxes[j][2])

    def cut(items):
        if len(items) < 2:
            return list(items)
        rows = split(items, 1)
        if len(rows) > 1:
            return [x for r in rows for x in cut(r)]
        cols = split(items, 0)
        if len(cols) > 1:
            return [x for c in reversed(cols) for x in cut(c)]
        left, out = list(items), []
        while left:
            nxt = min(left, key=lambda i: (sum(before(j, i) for j in left if j != i), boxes[i][1] + boxes[i][3], -boxes[i][0] - boxes[i][2]))
            out.append(nxt)
            left.remove(nxt)
        return out

    result: list[int] = []

    def read(items):
        for i in cut(items):
            if i >= n:
                read(inside[i])
            else:
                result.append(i)
    read(page)
    return result
