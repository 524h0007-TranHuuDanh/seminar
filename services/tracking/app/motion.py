"""Đồng hồ giả lập và vị trí xe trên đường đi. Hàm thuần, test được không cần Docker."""

from math import asin, cos, radians, sin, sqrt


def sim_now(sim_base: float, real_base: float, speed: float, real_now: float) -> float:
    """Giờ giả lập (giây epoch): trôi nhanh gấp `speed` lần giờ thật kể từ mốc."""
    return sim_base + (real_now - real_base) * speed


def meters(a, b) -> float:
    lat1, lng1, lat2, lng2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6_371_000 * asin(sqrt(h))


def progress(started: float, duration: float, now: float) -> float:
    if duration <= 0:
        return 1.0
    return min(1.0, max(0.0, (now - started) / duration))


def split(path: list, fraction: float) -> tuple[list, list]:
    """Vị trí sau `fraction` quãng đường của `path`, và phần đường còn lại tính từ đó."""
    lengths = [meters(a, b) for a, b in zip(path, path[1:])]
    left = sum(lengths) * fraction
    for i, length in enumerate(lengths):
        if left <= length and length > 0:
            a, b = path[i], path[i + 1]
            here = [a[0] + (b[0] - a[0]) * left / length, a[1] + (b[1] - a[1]) * left / length]
            return here, [here, *path[i + 1 :]]
        left -= length
    return list(path[-1]), [list(path[-1])]
