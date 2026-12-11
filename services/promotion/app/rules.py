"""Luật voucher, không đụng database để test được riêng."""

from datetime import date

VEHICLE_NAMES = {"bike": "xe máy", "car": "ô tô", "truck": "xe tải"}


def discount(voucher: dict, fee_vnd: int) -> int:
    """Số tiền được giảm, không bao giờ lớn hơn cước."""
    if voucher["kind"] == "percent":
        amount = fee_vnd * voucher["value"] // 100
        if voucher["max_discount_vnd"]:
            amount = min(amount, voucher["max_discount_vnd"])
        amount = amount // 1000 * 1000
    else:
        amount = voucher["value"]
    return min(amount, fee_vnd)


def refusal(voucher: dict, fee_vnd: int, vehicle: str, used: int, used_by_user: int, today: date) -> str | None:
    """Lý do không dùng được, None nếu dùng được."""
    if not voucher["active"]:
        return "Voucher này đã ngừng áp dụng."
    if voucher["expires_on"] and voucher["expires_on"] < today:
        return "Voucher này đã hết hạn."
    if voucher["vehicle"] and voucher["vehicle"] != vehicle:
        return f"Voucher này chỉ dùng cho {VEHICLE_NAMES[voucher['vehicle']]}."
    if fee_vnd < voucher["min_fee_vnd"]:
        return f"Voucher cần cước từ {voucher['min_fee_vnd']:,}đ.".replace(",", ".")
    if voucher["usage_limit"] and used >= voucher["usage_limit"]:
        return "Voucher này đã hết lượt."
    if used_by_user >= voucher["per_user_limit"]:
        return "Bạn đã dùng hết lượt của voucher này."
    return None
