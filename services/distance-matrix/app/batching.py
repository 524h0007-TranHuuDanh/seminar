"""Gom các cặp điểm còn thiếu thành ít request nhất mà không kéo theo nhiều ô thừa."""

Point = tuple[float, float]
Pair = tuple[Point, Point]


def plan_batches(missing: list[Pair]) -> list[tuple[list[Point], list[Point]]]:
    """Chia các cặp thành các khối (origins, destinations)."""
    wanted: dict[Point, list[Point]] = {}
    for origin, destination in missing:
        wanted.setdefault(origin, []).append(destination)
    if not wanted:
        return []

    destinations = list(dict.fromkeys(d for _, d in missing))
    waste = len(wanted) * len(destinations) - len(missing)
    # Thừa không quá một ô mỗi hàng (vd đường chéo A -> A): một request là đáng
    if waste <= len(wanted):
        return [(list(wanted), destinations)]

    # Còn lại: gộp những origin cần đúng cùng tập đích, không thừa ô nào
    groups: dict[frozenset, tuple[list[Point], list[Point]]] = {}
    for origin, targets in wanted.items():
        groups.setdefault(frozenset(targets), ([], targets))[0].append(origin)
    return list(groups.values())
