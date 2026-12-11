def decode_polyline(points: str) -> list[tuple[float, float]]:
    """Giải mã encoded polyline (định dạng của Google, độ chính xác 1e-5).

    Goong dùng lại đúng định dạng này, Routes API của Google cũng vậy, nên cả hai adapter
    dùng chung hàm này.

    Mỗi toạ độ lưu dưới dạng độ lệch so với điểm trước rồi nén thành các khối 5 bit, nên
    chuỗi ngắn hơn nhiều so với ghi nguyên số.
    """
    coords: list[tuple[float, float]] = []
    index = lat = lng = 0
    while index < len(points):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                chunk = ord(points[index]) - 63
                index += 1
                result |= (chunk & 0x1F) << shift
                shift += 5
                if chunk < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lng += deltas[1]
        coords.append((lat / 1e5, lng / 1e5))
    return coords
