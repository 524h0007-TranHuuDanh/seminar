# Sài Gòn Veyro — ứng dụng đặt giao hàng (microservice)

Khách đăng nhập, nhập điểm lấy và các điểm giao, chọn loại xe, xem giá và đặt đơn. Tài xế nhận
hoặc từ chối đơn, gom nhiều đơn vào một tuyến và cập nhật trạng thái. Khách theo dõi xe trên bản đồ
và đánh giá tài xế. Đơn được **nổ** cho tài xế phù hợp gần điểm lấy. Admin quản lý đội tài xế,
chỉnh cách nổ đơn, tạo voucher và tua đồng hồ giả lập.

Phát triển từ *Delivery Quote Service* (Thanh Quy — Seminar môn Kiến trúc hướng dịch vụ, TDTU).

## Chạy

Cần **Docker Desktop** đang chạy.

1. Tạo `.env` từ `.env.example`, điền `GOONG_API_KEY` và `GOONG_MAPTILES_KEY`
   (khoá URL của Maptiles key phải có `http://localhost:8000/*`).
2. Chạy `start.bat`, hoặc `docker compose up -d --build`.
3. Mở <http://localhost:8000>. Tắt bằng `stop.bat`.

| Tài khoản dùng thử | Vai trò |
|---|---|
| `demo` / `demo123` | Khách |
| `taixe` / `taixe123` | Tài xế xe máy |
| `admin` / `admin123` | Quản trị |

Muốn mở khách và tài xế cùng lúc thì dùng cửa sổ ẩn danh cho một bên.

## Kiến trúc

```
Trình duyệt
    │  :8000 (cổng duy nhất mở ra ngoài)
    ▼
 gateway (nginx): giao diện, kiểm đăng nhập, định tuyến
    ├── /api/auth/...                        ──► auth ───────────► PostgreSQL: auth_db
    ├── /api/places/...                      ──► autocomplete ───┐
    ├── /api/geocode                         ──► geocoding ──────┤
    ├── /api/map/..., /api/route             ──► map ────────────┼──► Goong / Google Maps
    ├── /api/vouchers, admin/vouchers        ──► promotion ──────┼──► PostgreSQL: promotion_db
    ├── /api/tracking/...                    ──► tracking ───────┼──► PostgreSQL: tracking_db
    │                                              └──► order, map, distance-matrix
    ├── /api/dispatch, admin/dispatch|drivers ─► dispatch ───────┼──► PostgreSQL: dispatch_db
    │                                              └──► order, auth, distance-matrix, geocoding
    └── /api/quote, orders, driver, vehicles ──► order           │
                                                  ├──► promotion (giữ / trả lượt voucher)
                                                  ├──► distance-matrix ──┘
                                                  ├──► auth (tên, SĐT tài xế)
                                                  └──► PostgreSQL: order_db
```

| Service | Trách nhiệm | Được cấp |
|---|---|---|
| `gateway` | Giao diện tĩnh, xác thực mọi request, định tuyến | — |
| `auth` | Tài khoản, phiên đăng nhập | `auth_db` |
| `autocomplete` | Gợi ý địa chỉ, Place Detail | REST key |
| `geocoding` | Địa chỉ ↔ toạ độ | REST key |
| `distance-matrix` | Quãng đường giữa các cặp điểm, cache, gom request | REST key |
| `map` | Bản đồ nền, đường đi để vẽ | REST key, Maptiles key |
| `order` | Giá, đơn hàng, trạng thái, đánh giá, gom đơn | `order_db` |
| `promotion` | Voucher | `promotion_db` |
| `tracking` | Đồng hồ giả lập, vị trí xe | `tracking_db` |
| `dispatch` | Xếp hạng tài xế, hàng đợi nổ đơn, quản lý đội tài xế | `dispatch_db` |

Nguyên tắc:

- **Mỗi service một database** và một tài khoản DB riêng; không service nào đọc bảng của service khác.
- Các service gọi nhau qua HTTP bằng tên trong mạng nội bộ, lỗi theo `application/problem+json`.
- Gateway hỏi `auth` rồi gắn `X-User-Id/Role/Vehicle`; header client tự gửi bị ghi đè.
- Code dùng chung (lỗi, adapter Goong/Google, cache) nằm ở `shared/common`, chép vào từng image.
  Sửa nó thì phải build lại các service dùng nó.

```
gateway/           nginx.conf, frontend/ (HTML/CSS/JS + MapLibre)
services/          auth, autocomplete, geocoding, distance-matrix, map, order, promotion, tracking, dispatch + Dockerfile
shared/common/     code dùng chung
db/init.sh         tạo database còn thiếu, chạy mỗi lần up
tests/             test_units.py (không cần Docker), e2e.py (cần hệ thống đang chạy)
```

## Lệnh hay dùng

```powershell
docker compose ps
docker compose logs -f order
docker compose up -d --build order
python -m unittest discover tests
python tests/e2e.py
docker compose exec postgres psql -U postgres -d order_db
```

`docker compose down` giữ dữ liệu; thêm `-v` là **xoá sạch** database.

## Chức năng và API bản đồ đứng sau

| Trên màn hình | Dùng |
|---|---|
| Gõ địa chỉ, chọn gợi ý | Autocomplete + Place Detail (có session token) |
| Gõ rồi Enter khi không có gợi ý | Geocoding |
| Bấm lên bản đồ, kéo ghim | Reverse Geocoding |
| Giá từng loại xe, gom nhiều điểm giao (tối đa 8) | Distance Matrix |
| Đường đi trên bản đồ | Directions |
| Chọn tài xế để nổ đơn | Distance Matrix (N tài xế × 1 điểm lấy) |
| "3 tài xế quanh điểm lấy, gần nhất 4 phút" khi đặt | Distance Matrix |
| Khách xem tài xế đang ở đường nào | Reverse Geocoding (15 giây một lần) |
| Admin tạo tài xế mẫu, đặt vị trí theo địa chỉ | Reverse Geocoding, Autocomplete |

## Vòng đời một đơn

```
Chờ tài xế -> Tài xế đến lấy hàng -> Đang giao (1/n ... n/n) -> Hoàn thành
    │                  │                      └── không giao được điểm nào -> Giao không thành công
    └── khách huỷ ─────┘
```

| Tình huống | Kết quả |
|---|---|
| Tài xế **từ chối** đơn đang chờ (bắt buộc có lý do) | Đơn vẫn chờ người khác; tài xế đó không thấy lại |
| Tài xế **huỷ nhận** khi chưa lấy hàng (có lý do) | Đơn quay lại hàng chờ |
| Tài xế báo **không giao được** một điểm (có lý do) | Điểm đó đánh dấu X đỏ, các điểm khác giao tiếp |
| Khách **huỷ** khi chưa lấy hàng | Đơn huỷ, lượt voucher được trả lại |
| Đơn hoàn thành | Khách **đánh giá** 1–5 sao, một lần |

- Tài xế chỉ được mời đơn đúng loại xe của mình, gom được tối đa 3 đơn / 8 điểm giao một lúc.
- Tên, số điện thoại, ghi chú chỉ hiện sau khi nhận đơn.
- Mỗi thay đổi được ghi vào lịch sử đơn; khách nhận thông báo (màn hình hỏi server mỗi 2 giây).

## Nổ đơn

1. Đơn mới: `dispatch` lọc tài xế đúng loại xe, đang bật, có vị trí, còn rảnh, trong bán kính 5 km (đường chim bay).
   Không có ai thì nới gấp đôi dần (10, 20, 40, 60 km) để khu vắng vẫn có người nhận.
2. Hỏi Distance Matrix cho tối đa 10 người gần nhất, lấy **3 người gần nhất** theo đường đi vào hàng đợi.
3. Xếp lượt trong hàng đợi theo điểm tổng, rồi mời **từng người**. Từ chối hoặc hết 20 giây thì sang người kế.
4. Hết hàng đợi thì lập hàng mới. Người đã từ chối không được mời lại đơn đó.

| Tiêu chí (0–100%) | Trọng số mặc định | Cách tính |
|---|---|---|
| Khoảng cách | 45 | `1 − km / bán kính` |
| Ít huỷ đơn | 15 | `1 − đã bỏ / đã nhận` |
| Số sao | 15 | `(sao − 1) / 4` |
| Giao thành công | 10 | `thành công / đã giao` |
| Công bằng | 15 | vừa giao xong là 0, chờ đủ 30 phút là 100% |

Trọng số là lựa chọn của dự án: các hãng như Grab nói có xét khoảng cách, tỉ lệ huỷ, số sao... nhưng
không công bố công thức. Tài xế chưa có số liệu được tính ở mức khá để vẫn có cơ hội.
Mọi con số chỉnh được ở màn hình admin. Tắt nổ đơn thì trở lại kiểu cũ: ai cùng loại xe cũng thấy đơn.

### Chuẩn bị trước khi demo

1. `admin` → **Tài xế** → *Rải khắp TP.HCM* (73 tài khoản `taixe01`…`taixe73`, mật khẩu `taixe123`, đủ xe máy,
   ô tô, xe tải), hoặc chọn một địa chỉ rồi *Tạo / dời tài xế mẫu* để dồn tài xế quanh đó.
2. Muốn tự tay nhận đơn: *Sửa hồ sơ* một tài xế, đổi **Khi được mời** thành *Người thật tự bấm*, rồi đăng nhập tài khoản đó
   ở cửa sổ ẩn danh. Tăng *Thời gian chờ bấm* nếu cần thong thả.
3. `admin` → **Nổ đơn** để xem hàng đợi và điểm của từng người ngay khi khách đặt.

Tài xế giả lập tự nhận, tự chạy và tự xác nhận lấy/giao theo đồng hồ giả lập.

## Đồng hồ giả lập

Chưa có GPS thật nên xe được **giả lập**: chạy dọc đường đi, nhanh theo đồng hồ giả lập (mặc định x10).
Đăng nhập `admin` để dừng, đổi tốc độ hoặc tua tới. Khi bật *Tự xác nhận lấy/giao khi xe tới nơi*
(mặc định tắt), đơn tự chuyển trạng thái; tắt đi thì xe đứng chờ tài xế bấm. Xe xuất phát từ vị trí
tài xế đã đặt; chưa đặt thì cách điểm lấy khoảng 500 m. Đồng hồ này chỉ điều khiển xe; giờ đặt đơn và hạn voucher dùng giờ thật.

## Voucher

Admin tạo mã giảm theo phần trăm (có trần) hoặc số tiền, đặt được cước tối thiểu, loại xe, hạn, tổng
lượt và lượt mỗi khách. Khách trả cước trừ giảm giá; tài xế vẫn được tính đủ cước.

## Lộ trình phía tài xế

1. Đặt vị trí của mình: gõ địa chỉ (Autocomplete) hoặc bấm lên bản đồ (Reverse Geocoding).
2. Đơn đang chờ xếp theo khoảng cách tới điểm lấy (Distance Matrix, một ma trận 1 × n).
3. Nhận đơn: bản đồ vẽ **nhạt** lộ trình lấy → giao để xem trước, xe chưa chạy.
4. Bấm **Chấp nhận lộ trình**: chặng từ xe tới điểm lấy vẽ **đậm**, phần sau vẫn nhạt.
5. Bấm **Đã lấy hàng**: chặng tới điểm giao chuyển sang đậm. Đường đậm ngắn dần theo xe.

Đã chấp nhận rồi mà gom thêm đơn thì tuyến được tính lại ngay, không hỏi lại.

## Gom đơn của nhiều khách

Các đơn tài xế đang nhận được ghép thành **một tuyến** ([`services/order/app/trips.py`](services/order/app/trips.py)):

- Chọn **ít tốn xăng** (tổng km nhỏ nhất) hoặc **nhanh nhất** (tổng thời gian nhỏ nhất).
- Đơn nào cũng lấy hàng trước rồi mới giao. Khách tắt "Tự sắp thứ tự" thì các điểm của đơn đó
  được giữ đúng thứ tự.
- Giải chính xác (Held-Karp có ràng buộc), tính lại từ điểm vừa làm xong khi chuyến thay đổi.
- Phí của từng khách không đổi khi đơn được gom.
- Chưa xét tổng khối lượng hàng, giờ hẹn giao hay kẹt xe.

## Tính giá

Bảng giá nằm ở [`services/order/app/pricing.py`](services/order/app/pricing.py). Các con số hiện tại là **giá mẫu**:

| Xe | Chi phí phương tiện (đã gồm) | Mỗi km tiếp theo | Mỗi điểm giao thêm |
|---|---|---|---|
| Xe máy | 15.000đ (2 km) | 5.000đ | 5.000đ |
| Ô tô | 35.000đ (2 km) | 12.000đ | 10.000đ |
| Xe tải | 120.000đ (4 km) | 17.000đ | 20.000đ |

Server tính lại giá khi đặt đơn, không tin giá do trình duyệt gửi lên.

## Gom đơn và tiết kiệm Distance Matrix

Nhà cung cấp tính tiền theo số ô của ma trận.

- Thứ tự giao được tối ưu bằng Held-Karp (chính xác, ngắn nhất theo km của xe máy).
- Chỉ xe máy cần ma trận đầy đủ; ô tô và xe tải chỉ hỏi các chặng của thứ tự đã chọn.
  Vì vậy thứ tự đó có thể không phải ngắn nhất cho ô tô, xe tải (đường một chiều, cấm tải).
- Cache 10 phút theo từng cặp điểm: thêm một điểm giao chỉ hỏi các cặp mới.
- Tắt "Tự sắp thứ tự" thì chỉ hỏi đúng các chặng theo thứ tự đã nhập.

## Chưa có

GPS thật của tài xế, xác minh tài xế, thanh toán online, hoa hồng, quán ăn / sản phẩm,
giới hạn số lần đăng nhập sai, công cụ migration cho database (bảng được tạo lúc service khởi
động; đổi cấu trúc bảng thì phải tự viết lệnh `ALTER`). Đưa lên mạng thật thì chạy sau HTTPS, đặt
`COOKIE_SECURE=true`, `SEED_DEMO_USER=false` và đổi mật khẩu database.

## Giấy phép

[MIT](LICENSE).
