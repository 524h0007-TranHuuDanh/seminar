"""Tìm thứ tự giao ngắn nhất: xuất phát từ điểm lấy hàng, đi qua mọi điểm giao, không quay về.

Quy hoạch động Held-Karp, cho kết quả tối ưu chính xác. Độ phức tạp O(2^n * n^2) với
n <= 8 điểm giao là vài nghìn phép tính.
"""


def best_order(cost: list[list[float]], requires: list[int] | None = None) -> list[int]:
    """`cost[i][j]`: chi phí đi từ nút i tới nút j; nút 0 là điểm xuất phát, 1..n là việc cần làm.
    Cặp không có đường là `inf`. `requires[i]`: bitmask các việc phải xong trước việc i (vd phải
    lấy hàng rồi mới giao). Trả về thứ tự làm các việc (đánh số từ 0)."""
    n = len(cost) - 1
    requires = requires or [0] * n
    # best[(tập đã làm, việc cuối)] = (chi phí, việc trước đó)
    best: dict[tuple[int, int], tuple[float, int]] = {
        (1 << i, i): (cost[0][i + 1], -1) for i in range(n) if not requires[i]
    }
    for mask in range(1, 1 << n):
        for last in range(n):
            if (mask, last) not in best:
                continue
            so_far = best[mask, last][0]
            for nxt in range(n):
                if mask & (1 << nxt) or requires[nxt] & ~mask:
                    continue
                key = (mask | (1 << nxt), nxt)
                total = so_far + cost[last + 1][nxt + 1]
                if key not in best or total < best[key][0]:
                    best[key] = (total, last)

    mask = (1 << n) - 1
    last = min((i for i in range(n) if (mask, i) in best), key=lambda i: best[mask, i][0])
    order = []
    while last >= 0:
        order.append(last)
        mask, last = mask & ~(1 << last), best[mask, last][1]
    return order[::-1]
