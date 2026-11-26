# SPEC — Đặc tả triển khai Cinema Booking

Tài liệu này mô tả **hành vi** của hệ thống: quy ước API, mã lỗi, transaction và các thuật toán khó (giữ ghế, định giá, vé QR, hoàn/đổi vé). Phạm vi và yêu cầu nằm ở [PRD](PRD.md); bảng và ràng buộc ở [ERD](ERD.md); kiến trúc ở [ARCHITECTURE](ARCHITECTURE.md).

Nhãn: **Implemented** = đã có mã và test; **Planned** = thiết kế cho task trong [PLAN](PLAN.md).

## 1. Phạm vi và quy ước

- Base URL: `/api/v1`. Swagger tại `/docs`, OpenAPI tại `/openapi.json`.
- JSON UTF-8, response khai báo `Content-Type: application/json; charset=utf-8`.
- Thời gian: ISO 8601, lưu và trả UTC; frontend hiển thị `Asia/Ho_Chi_Minh`.
- Tiền: VND, số thập phân 2 chữ số (`NUMERIC(12,2)`), làm tròn giá vé đến 1.000đ.

## 2. Thành phần và trách nhiệm

| Tầng | Trách nhiệm | Không được |
|---|---|---|
| `router.py` | map HTTP ↔ schema Pydantic, gắn dependency quyền | chứa nghiệp vụ, viết SQL |
| `service.py` | nghiệp vụ, kiểm phạm vi, transaction (`commit`/`rollback`), ghi audit | viết SQL trực tiếp |
| `repository.py` | SQL tay qua `app/common/db.py`, trả dataclass | commit, raise lỗi HTTP |
| `permissions.py` | kiểm phạm vi bản ghi của module | truy cập HTTP |

## 3. Quy ước giao tiếp

### 3.1 Request và response

- **Xác thực:** header `Authorization: Bearer <access_token>`.
- **Mã tương quan:** client có thể gửi `X-Request-ID` (≤ 64 ký tự `[A-Za-z0-9._:-]`); không gửi hoặc sai định dạng thì server sinh mới. Mọi response đều có header này.
- **Phân trang:** query `page` (mặc định 1, ≥ 1) và `page_size` (mặc định 20, 1–100). Response:
  ```json
  {"items": [...], "page": 1, "page_size": 20, "total": 57}
  ```
  Thứ tự luôn có khoá phụ (`id`) để trang ổn định.
- **Khoá lạc quan:** tài nguyên có `row_version`. Lệnh sửa (PATCH) bắt buộc gửi `row_version` đọc được lần cuối; thiếu thì `422`, đã cũ thì `409 VERSION_CONFLICT`. Mỗi lần sửa thành công `row_version` tăng 1.
- **PATCH từng phần:** chỉ trường có trong body mới bị đổi. `null` tường minh chỉ xoá được cột cho phép null (`phone`, `cinema_id`); `null` cho cột bắt buộc bị bỏ qua.

### 3.2 Mã lỗi chuẩn

Mọi lỗi có dạng:

```json
{
  "error": {"code": "VERSION_CONFLICT", "message": "Dữ liệu đã bị người khác thay đổi, vui lòng tải lại.", "details": {"field": "row_version"}},
  "request_id": "req-7cfafba82ba044009d86c5fba7b0490f"
}
```

`message` là tiếng Việt để hiển thị; client rẽ nhánh theo `code`. `details` tuỳ lỗi.

| HTTP | `code` | Khi nào |
|---|---|---|
| 400 | `WRONG_PASSWORD` | đổi mật khẩu với mật khẩu hiện tại sai |
| 400 | `SELF_LOCKOUT` | admin tự khoá hoặc tự hạ quyền mình |
| 401 | `UNAUTHENTICATED` | thiếu/sai token; đăng nhập sai email hoặc mật khẩu |
| 401 | `TOKEN_EXPIRED` | token hết hạn hoặc đã bị thu hồi (đăng xuất, đổi mật khẩu, khoá, đổi quyền) |
| 403 | `PERMISSION_DENIED` | vai trò không có quyền |
| 403 | `ACCOUNT_LOCKED` | đăng nhập vào tài khoản đã khoá |
| 404 | `RESOURCE_NOT_FOUND` | không có tài nguyên hoặc sai đường dẫn |
| 409 | `VERSION_CONFLICT` | `row_version` đã cũ |
| 409 | `DUPLICATE_RESOURCE` | trùng khoá duy nhất; `details.field` cho biết trường (ví dụ `email`) |
| 409 | `INVALID_STATE` | thao tác không hợp lệ với trạng thái hiện tại |
| 409 | `SHOWTIME_CONFLICT` | suất chiếu trùng phòng (tính cả thời gian dọn phòng); `details.conflicting_showtime_ids` |
| 409 | `SEAT_TAKEN` | có ghế đã bị giữ/bán (kể cả khi thua tranh khoá dòng); `details.seat_ids` |
| 409 | `PAYMENT_PROVIDER_UNAVAILABLE` | cổng chưa cấu hình hoặc bị tắt ở môi trường hiện tại; `details.provider` |
| 400 | `PAYMENT_SIGNATURE_INVALID` | chữ ký kết quả thanh toán sai |
| 400 | `PAYMENT_AMOUNT_MISMATCH` | số tiền cổng báo không khớp giao dịch |
| 409 | `RESERVATION_LIMIT` | khách đang giữ ghế ở đủ `MAX_PENDING_RESERVATIONS_PER_USER` (2) đơn chưa thanh toán; `details.max_pending` |
| 422 | `VALIDATION_ERROR` | body/query sai; `details` là danh sách `{location, message, type, context?}`, không bao giờ chứa giá trị đã gửi |
| 422 | `CINEMA_REQUIRED` | tạo/sửa nhân viên không có rạp |
| 422 | `RESET_TOKEN_INVALID` | liên kết đặt lại mật khẩu sai, hết hạn hoặc đã dùng |
| 422 | `VOUCHER_INVALID` | mã giảm giá không dùng được; `details.reason` = `not_found` \| `inactive` \| `not_started` \| `expired` \| `min_subtotal` (kèm `min_subtotal`) \| `exhausted` |
| 422 | `TICKET_INVALID` | QR sai định dạng/chữ ký, vé không tồn tại (422) hoặc vé đã huỷ/hoàn, suất đã huỷ (409) |
| 409 | `TICKET_ALREADY_USED` | vé đã soát; `details.checked_in_at` |
| 409 | `CHECKIN_WINDOW` | ngoài khoảng soát vé; `details.opens_at`, `details.closes_at` |
| 403 | `WRONG_CINEMA` | nhân viên bán/soát vé của rạp khác |
| 409 | `REFUND_NOT_ALLOWED` | vé không còn hiệu lực hoặc còn dưới 2 giờ trước giờ chiếu |
| 409 | `EXCHANGE_NOT_ALLOWED` | vé đã đổi một lần, khác phim/cùng suất, hoặc còn dưới 2 giờ |
| 429 | `RATE_LIMITED` | vượt giới hạn; header `Retry-After` (giây) |
| 500 | `INTERNAL_SERVER_ERROR` | lỗi không lường trước; chi tiết chỉ nằm trong log theo `request_id` |
| 503 | `DEPENDENCY_UNAVAILABLE` | Redis không phản hồi ở route nhạy cảm (đăng nhập, quên mật khẩu) |

## 4. Xác thực và phân quyền — SP-01 (Implemented)

- **Mật khẩu:** ≥ 8 ký tự, có cả chữ và số, ≤ 72 byte (giới hạn bcrypt). Băm bcrypt.
- **Token:** JWT HS256 với claim `sub` (id), `type` (`access`/`refresh`/`reset`), `ver` (= `users.token_version`), `iat`, `exp`, `jti`. Không mang vai trò. Access 15 phút, refresh 7 ngày, reset 30 phút. Token sai loại bị từ chối.
- **Thu hồi:** đăng xuất, đổi mật khẩu, đặt lại mật khẩu, khoá tài khoản, đổi vai trò → `token_version + 1` → mọi token cũ trả `401 TOKEN_EXPIRED`. Liên kết đặt lại mật khẩu vì thế chỉ dùng được một lần.
- **Chống dò tài khoản:** đăng nhập sai email hay sai mật khẩu cùng thông báo và cùng thời gian xử lý (luôn chạy bcrypt); quên mật khẩu luôn trả `202` với cùng thông điệp.
- **Quyền theo vai trò** (`app/core/permissions.py`):

  | Quyền | admin | staff | customer |
  |---|---|---|---|
  | `user.manage`, `audit.read`, `catalog.manage`, `showtime.manage`, `report.read` | ✓ | | |
  | `pos.sell`, `ticket.checkin` | ✓ | ✓ (chỉ rạp của mình) | |

- **Rate limit** (theo IP, Redis): `POST /auth/login` 10 lần/phút, `POST /auth/forgot-password` 5 lần/15 phút, route khác 120 lần/phút. `POST /reservations` 10 lần/phút theo người dùng (`sub` của access token; thiếu/sai token thì theo IP).

## 5. Tài khoản và audit — SP-02 (Implemented)

- Admin tạo tài khoản `staff` (bắt buộc `cinema_id` của rạp chưa xoá) hoặc `admin`. Khách tự đăng ký qua `/auth/register` luôn nhận vai trò `customer`.
- Đổi `role` hoặc đặt `is_active=false` thu hồi phiên của người đó ngay.
- Mỗi thao tác ghi của admin/nhân viên và mỗi lần đổi/đặt lại mật khẩu ghi một dòng `audit_logs` **trong cùng transaction**: `actor_id`, `action` (`user.create`, `user.update`, `user.change_password`, `user.reset_password`...), `entity_type/entity_id`, `before/after` (đã bỏ `password_hash`, `token_version`), `ip`, `request_id`.
- `GET /audit-logs` (admin): lọc `actor_id`, `action`, `entity_type`, `entity_id`; mới nhất trước.

## 6. Giữ ghế và chống đặt trùng — SP-03 (Implemented, task 4.1–4.4)

- Khi tạo suất chiếu, hệ thống sinh sẵn `showtime_seats` (mỗi ghế một dòng) và chốt giá vào cột `price`.
- **Giữ ghế là một câu UPDATE có điều kiện, chạy trong một transaction:**
  ```sql
  UPDATE showtime_seats
     SET status='held', reservation_id=:rid, held_until=:hold_until, row_version=row_version+1
   WHERE showtime_id=:sid AND seat_id IN (:seat_id_0, :seat_id_1, ...)   -- sql.in_params
     AND (status='available' OR (status='held' AND held_until < :now));
  ```
  Nếu số dòng bị ảnh hưởng nhỏ hơn số ghế yêu cầu thì rollback toàn bộ và trả `409 SEAT_TAKEN`. InnoDB (MySQL) khoá theo dòng nên hai request tranh cùng một ghế thì chỉ một request thắng. `:now` và `:hold_until` (= now + `SEAT_HOLD_MINUTES`) tính ở Python theo UTC để câu SQL chạy giống nhau trên MySQL và SQLite. Câu UPDATE luôn đổi `status`, nên số dòng MySQL trả về (số dòng thực sự thay đổi) đúng bằng số ghế giữ được.
- Ghế không thuộc suất → `422`. Deadlock hoặc hết thời gian chờ khoá của InnoDB cũng coi là thua tranh ghế → `409 SEAT_TAKEN`. Ghế được sắp theo id trước khi giữ để các request khoá dòng cùng thứ tự (ít deadlock).
- **Tạo đơn** (`POST /reservations`) là một transaction: suất còn bán → khách chưa giữ ghế ở quá `MAX_PENDING_RESERVATIONS_PER_USER` (2) đơn `pending` còn hạn (`409 RESERVATION_LIMIT`) → ghi đơn `pending`, `expires_at = now + SEAT_HOLD_MINUTES` → giữ ghế → combo theo giá hiện hành (chốt vào `reservation_combos.unit_price`) → voucher (giữ một lượt bằng `UPDATE vouchers SET used_count = used_count + 1 WHERE ... used_count < usage_limit`) → chốt `subtotal`, `discount`, `total` → commit. Bất kỳ bước nào lỗi thì rollback, ghế không bị giữ.
- **Voucher:** `percent` = tạm tính × % (trần `max_discount`), `amount` = số tiền; không vượt tạm tính, làm tròn xuống đến đồng. Kiểm `is_active`, `[valid_from, valid_to)`, `min_subtotal`, số lượt. Lượt dùng được trả lại khi đơn bị huỷ/hết hạn.
- **Huỷ** (`POST /reservations/{id}/cancel`, chủ đơn hoặc admin, chỉ đơn `pending`) và **hết hạn** dùng chung một bước: đổi trạng thái có điều kiện `WHERE status = 'pending'` (khách huỷ và job hết hạn tranh nhau thì chỉ một bên thắng), nhả ghế đơn còn giữ (ghế đã bị đơn khác lấy sau khi hết hạn thì không đụng), trả lượt voucher.
- **Xem đơn:** chủ đơn, admin, nhân viên của rạp chiếu suất đó (PRD BR5); người khác nhận `404`. Đơn quá hạn mà job chưa xử lý được đóng ngay khi xem.
- **Realtime** (`WS /api/v1/ws/showtimes/{id}`): gửi ảnh chụp `{"type": "snapshot", "seats": [{seat_id, status}]}` rồi mỗi lần giữ/nhả ghế gửi `{"type": "seats", "status", "seat_ids"}`, chỉ sau khi commit. Hub chạy trong tiến trình API (`app/modules/showtimes/realtime.py`); nhiều tiến trình thì thay bằng Redis pub/sub.
- **Rate limit:** `POST /reservations` 10 lần/phút theo người dùng (PRD NFR3, Redis), cộng giới hạn số đơn đang giữ theo người dùng nằm trong DB.
- Database là nơi quyết định cuối cùng. Redis chỉ làm các việc phụ: (a) có thể thêm `SET NX` để từ chối sớm khi quá tải, (b) pub/sub đẩy trạng thái ghế lên WebSocket, (c) rate limit. Vì vậy Redis có sập thì vẫn không bán trùng ghế.
- Khi thanh toán xong: `UPDATE ... SET status='sold' WHERE reservation_id=:rid AND held_until >= now()`. Nếu lúc đó ghế đã hết hạn giữ, đơn chuyển sang trạng thái hoàn tiền tự động.
- Job nền chạy mỗi `EXPIRE_JOB_INTERVAL_SECONDS` (30 giây) trong tiến trình API (tạm thay Celery beat, task 3.4): chuyển đơn quá hạn sang `expired` và nhả ghế. Job này có chạy chậm cũng không sao, vì câu UPDATE ở trên đã coi ghế hết hạn là ghế trống.
- Tối đa 8 ghế mỗi đơn (PRD F5.2). Không bán cho suất đã bắt đầu hoặc đã huỷ (PRD BR4).
- Test 4.4 (`tests/integration/test_concurrency.py`, chỉ chạy khi có `TEST_DATABASE_URL`): 50 luồng, mỗi luồng một kết nối, cùng giữ một ghế → đúng 1 thành công, 49 nhận `SEAT_TAKEN`, không để lại đơn rác; 30 luồng giữ các cặp ghế chồng lấn → mọi đơn thành công giữ đủ 2 ghế, không ghế nào thuộc hai đơn. Đã chạy lặp 5 lần trên MySQL 8.0.45 đều pass.

## 7. Suất chiếu và định giá — SP-04 (Implemented, task 3.1–3.3)

`giá = làm_tròn_1000( base_price + phụ thu ghế + phụ thu thời gian )`, cài đặt ở `app/modules/showtimes/pricing.py` (thuần logic, có unit test).

- `base_price` đặt theo từng suất (thường theo định dạng: seed dùng 2D 75k, 3D 95k, IMAX 130k).
- **Phụ thu ghế** = quy tắc có `seat_type`; **phụ thu thời gian** = quy tắc không có `seat_type` (cuối tuần, ngày lễ, khung giờ, định dạng). Mỗi nhóm chỉ áp dụng **một** quy tắc khớp có `priority` cao nhất (bằng nhau thì id nhỏ hơn thắng); hai nhóm cộng với nhau. Muốn cộng dồn hai điều kiện thời gian (ví dụ "tối cuối tuần") thì tạo một quy tắc gộp với `priority` cao hơn.
- Tiêu chí để trống khớp mọi giá trị. `day_type` của suất: `holiday` nếu ngày (giờ Việt Nam) nằm trong bảng `holidays`, `weekend` nếu thứ Bảy/Chủ nhật, còn lại `weekday`. Khung giờ `[time_from, time_to)` theo giờ Việt Nam; `time_from > time_to` là khung qua nửa đêm.
- Phụ thu có thể âm (giảm giá suất sáng); giá cuối không âm. Tính bằng `Decimal`, làm tròn nửa lên đến 1.000đ.
- Giá được chốt vào `showtime_seats.price` lúc tạo (hoặc sửa) suất, nên sửa bảng giá sau đó không ảnh hưởng suất đã có (PRD F4.4). `GET /price-rules/quote` xem trước giá một ghế kèm quy tắc đã áp dụng.

**Xếp suất** (`POST /showtimes`), một transaction:
1. Phim chưa xoá; phòng và rạp chưa xoá; `starts_at` có múi giờ, ở tương lai, nằm trong `[release_date, end_date]` của phim (nếu có) — sai thì `422`.
2. `ends_at = starts_at + thời lượng phim`. Khoá dòng phòng chiếu (`UPDATE auditoriums SET cleaning_minutes = cleaning_minutes`, chạy được cả trên SQLite) để hai admin không cùng xếp vào một khoảng.
3. Trùng phòng: mỗi suất `scheduled` chiếm `[starts_at, ends_at + cleaning_minutes)`; giao nhau thì `409 SHOWTIME_CONFLICT` với `details.conflicting_showtime_ids`. Sát ranh giới (bắt đầu đúng lúc dọn xong) là hợp lệ.
4. Phòng phải có ghế đang dùng (không thì `409 INVALID_STATE`); sinh một dòng `showtime_seats` (`available`, giá chốt) cho mỗi ghế đang dùng.

**Sửa suất** (`PATCH`, có `row_version`): chỉ khi chưa huỷ, chưa bắt đầu và chưa có ghế `sold` hoặc `held` còn hạn; kiểm lại như khi tạo (bỏ qua chính nó) rồi sinh lại tồn kho ghế với giá mới. **Huỷ suất** (`POST /showtimes/{id}/cancel`, có `row_version`): chỉ khi chưa kết thúc; phòng được giải phóng ngay. Hoàn tiền vé đã bán của suất bị huỷ (PRD F4.5) làm cùng luồng hoàn vé ở task 5.3.

**Đọc công khai:** `GET /showtimes` mặc định chỉ suất `scheduled` chưa bắt đầu, sắp theo giờ bắt đầu; lọc `movie_id`, `cinema_id`, `date` (ngày giờ Việt Nam), `format`, `status`, `include_past`. Mỗi suất kèm phim, rạp/phòng, `total_seats`, `available_seats`, `price_from` (giá thấp nhất trong ghế còn trống). `GET /showtimes/{id}/seats` trả sơ đồ ghế theo hàng kèm trạng thái và giá; ghế `held` quá hạn hiển thị `available` (PRD BR2).

## 8. Vé QR, check-in, hoàn/đổi vé — SP-05 (Implemented, task 5.2, 5.3, 6.1–6.3)

- `tickets.code` = `secrets.token_urlsafe(16)`. Nội dung QR = `CB1.<code>.<HMAC-SHA256 rút gọn>`, nên không thể đoán mã hoặc tự tạo vé giả.
- Check-in: `UPDATE tickets SET status='used', checked_in_at=now(), checked_in_by=:staff WHERE code=:c AND status='valid'`. Câu lệnh atomic nên một vé không thể dùng lại lần hai.
- Trước khi check-in, kiểm tra thêm: vé đúng rạp của nhân viên, và thời điểm quét nằm trong khoảng từ 30 phút trước đến 15 phút sau giờ chiếu.
- Khoá ký QR: `TICKET_SIGNING_KEY`, để trống thì dẫn xuất từ `JWT_SECRET_KEY` (`app/modules/bookings/tickets.py`). Chữ ký = 32 ký tự hex đầu của HMAC-SHA256.
- Vé PDF (mỗi vé một trang: suất, phòng, ghế, giá, mã QR) và hoá đơn PDF dựng khi tải qua endpoint có xác thực (`GET /reservations/{id}/tickets.pdf`, `/invoice.pdf`), không lưu file; font DejaVu Sans (Docker) hoặc Arial (Windows) cho tiếng Việt. `GET /tickets/{id}/qr.png` trả ảnh QR.
- Hoá đơn (`invoices`) sinh cùng lúc với vé khi đơn được xác nhận: số `HD<yyyymmdd>-<id đơn 6 chữ số>`, giá đã gồm VAT `VAT_RATE_PERCENT` (10%): `vat = floor(total × rate / (100 + rate))`.
- Email vé (kèm PDF vé và hoá đơn) dựng trong request rồi gửi SMTP trong BackgroundTasks sau khi xác nhận (IPN, đơn 0đ, POS, đổi vé); lỗi gửi chỉ ghi log. Đơn tại quầy không gắn tài khoản thì không gửi.
- `tickets.paid_amount` = tiền khách thực trả cho vé = giá vé × `total / subtotal` của đơn (giảm giá phân bổ đều cho vé và combo), làm tròn xuống; vé đổi = tiền vé cũ + chênh lệch đã trả. Đây là căn cứ tính tiền hoàn.
- Điểm thành viên: cộng `floor(total / LOYALTY_VND_PER_POINT)` (1 điểm / 10.000đ) khi đơn có tài khoản được xác nhận (online hoặc gắn email tại quầy); trừ tương ứng tiền hoàn, không âm.
- Chính sách hoàn/đổi (lưu trong cấu hình nên có thể chỉnh):

  | Thời điểm so với giờ chiếu | Huỷ vé | Đổi vé |
  |---|---|---|
  | ≥ 24 giờ | Hoàn 100% | Được đổi (cùng phim, tối đa 1 lần) |
  | 2 – 24 giờ | Hoàn 70% | Được đổi |
  | < 2 giờ hoặc đã check-in | Không hoàn | Không đổi |

- **Huỷ vé** `POST /tickets/{id}/cancel` (chủ đơn/admin; xem trước bằng `GET /tickets/{id}/refund-quote`): vé `valid → refunded` (UPDATE có điều kiện), ghế `sold → available` để bán lại, ghi `refunds` (`reason = ticket_cancel`, số tiền = `paid_amount × %`). Combo không hoàn khi huỷ từng vé. Đơn không còn vé dùng được thì `confirmed → refunded`.
- **Đổi vé** `POST /tickets/{id}/exchange {showtime_id, seat_id}`: sang suất khác của cùng phim, vé chưa từng là vé đổi (`exchanged_from_id IS NULL`). Tạo đơn mới (`exchange_ticket_id` = vé cũ) giữ ghế ở suất mới với tiền vé cũ trừ vào (`discount`). Chênh lệch = 0 (vé mới rẻ hơn hoặc bằng, không hoàn phần dư) → xác nhận ngay; > 0 → đơn `pending`, khách checkout như đơn thường. Khi đơn đổi vé được xác nhận: vé mới có `exchanged_from_id`, vé cũ `valid → cancelled`, ghế cũ trả về trống. Khách không trả chênh lệch thì đơn hết hạn và vé cũ vẫn giữ nguyên.
- **Huỷ suất** (PRD F4.5): trong transaction huỷ suất, đơn `pending` bị huỷ (nhả ghế, trả lượt voucher); đơn `confirmed` được hoàn toàn bộ phần chưa hoàn (vé + combo, `reason = showtime_cancel`), vé `refunded`, đơn `refunded`.
- **Bán tại quầy** `POST /pos/sales` (`pos.sell`): nhân viên chỉ bán suất ở rạp của mình (`403 WRONG_CINEMA`), dùng chung `new_reservation` (giữ ghế, combo, voucher), ghi giao dịch `cash` `succeeded` rồi xác nhận ngay trong cùng transaction; `customer_email` gắn đơn vào tài khoản để tích điểm.
- **Check-in** `POST /checkin {qr}` (`ticket.checkin`): kiểm chữ ký QR → vé tồn tại → đúng rạp của nhân viên (admin rạp nào cũng được) → vé `valid`, suất chưa huỷ → trong `[giờ chiếu - 30 phút, giờ chiếu + 15 phút]` → UPDATE có điều kiện.

## 9. Thanh toán — SP-06 (Implemented, task 5.1)

- **Provider:** `mock` (dev/demo, tắt hẳn khi `ENVIRONMENT=production`) và `vnpay` (VNPay sandbox API 2.1.0, bật khi có `VNPAY_TMN_CODE`, `VNPAY_HASH_SECRET`; thiếu thì `409 PAYMENT_PROVIDER_UNAVAILABLE`). Adapter thuần logic ở `app/integrations/payments/`.
- **Checkout** `POST /reservations/{id}/checkout {provider}`: chỉ chủ đơn, đơn `pending` còn hạn, suất còn bán. Tạo giao dịch `pending` với `amount = reservations.total`, `idempotency_key` (header `Idempotency-Key` hoặc sinh mới, dùng làm `vnp_TxnRef`) rồi trả `payment_url`. Gửi lại cùng `Idempotency-Key` trả đúng giao dịch cũ; key đã dùng cho đơn khác → `409`. Đơn 0đ (voucher trả hết) xác nhận ngay, không qua cổng.
- **Chữ ký:** VNPay `HMAC-SHA512` trên các tham số `vnp_*` sắp theo tên (urlencode, dấu cách thành `+`), `vnp_Amount` = VND × 100, giờ GMT+7. Mock `HMAC-SHA256(PAYMENT_MOCK_SECRET, "txn_ref|transaction_id|amount|status")`. Sai chữ ký → `400 PAYMENT_SIGNATURE_INVALID` (VNPay: `RspCode 97`); sai số tiền → `400 PAYMENT_AMOUNT_MISMATCH` (VNPay: `04`).
- **Xử lý kết quả (đúng một lần):** mọi bước đổi trạng thái là UPDATE có điều kiện `WHERE status = 'pending'`, nên IPN gửi lặp/đồng thời chỉ có tác dụng một lần (lần sau trả `duplicate`, VNPay `RspCode 02`; test 10 luồng gửi cùng IPN trên MySQL).
  - thất bại → giao dịch `failed`, đơn vẫn `pending` giữ ghế tới hết hạn, khách checkout lại được;
  - thành công, đơn còn `pending` và chưa quá `expires_at` → giao dịch `succeeded`, đơn `confirmed`, ghế `held → sold` (UPDATE có điều kiện `held_until >= now`), mỗi ghế một vé (mã QR có chữ ký, mục 8), sinh hoá đơn, cộng điểm;
  - thành công nhưng đơn đã hết hạn/huỷ hoặc ghế không còn giữ đủ (PRD BR3) → rollback, giao dịch `refunded`, đơn `refunded`, nhả ghế còn giữ, trả lượt voucher. Khách trả hai lần cho một đơn: giao dịch sau `refunded`, đơn giữ `confirmed`. Gọi API hoàn tiền của cổng là việc đối soát (task 5.4); hệ thống chỉ đánh dấu.
- **Endpoint cổng gọi:** `GET /payments/vnpay/ipn` (trả `{"RspCode","Message"}` đúng định dạng VNPay), `GET /payments/vnpay/return` (chỉ đọc trạng thái sau khi kiểm chữ ký), `POST /payments/mock/ipn`; `POST /payments/mock/{id}/simulate?result=success|failed` là "trang cổng giả" (server tự ký rồi gọi IPN).
- Email vé và PDF: xem mục 8.

## 10. Báo cáo — SP-07 (Implemented, task 7.1, 7.3, 5.4)

- Module `reports` chỉ đọc, được phép ghép nhiều bảng (ngoại lệ có chủ đích của "mỗi bảng một module sở hữu", ADR-009). Khoảng `[date_from, date_to]` theo ngày giờ Việt Nam (mặc định 30 ngày gần nhất, tối đa 366 ngày); nhóm theo ngày làm ở Python để SQL chạy giống nhau trên MySQL và SQLite.
- **Doanh thu** `GET /reports/revenue?group_by=movie|showtime|cinema|day&cinema_id`: đã thu = giao dịch `succeeded` hoặc `refunded` (đã thu rồi hoàn) theo `paid_at`; đã hoàn = `refunds.amount` theo `created_at`; doanh thu = đã thu − đã hoàn (PRD F8.1). Kèm số đơn và số vé còn hiệu lực. Xuất `.csv` (UTF-8 có BOM cho Excel) và `.pdf`.
- **Lấp đầy** `GET /reports/occupancy` (+ `.csv`): theo ngày chiếu, ghế `sold` / tổng ghế của suất (PRD F8.2).
- **Đối soát** `GET /reports/reconciliation`: giao dịch theo cổng × trạng thái, khoản hoàn theo lý do, tổng cần hoàn qua cổng (khoản hoàn mà giao dịch gốc không phải tiền mặt), và các lệch: tiền về mà đơn không `confirmed`/`refunded`, đơn `confirmed` có tiền phải thu mà không có giao dịch thành công, giao dịch `pending` quá 30 phút.
- Chưa cache: với dữ liệu demo truy vấn trực tiếp đủ nhanh; cache Redis 5 phút là việc khi tải tăng.

## 11. Danh mục endpoint

| Module | Endpoint | Quyền | Trạng thái |
|---|---|---|---|
| Auth | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/forgot-password`, `/auth/reset-password` | public | Implemented |
| | `POST /auth/logout` | đã đăng nhập | Implemented |
| Users | `GET/PATCH /users/me`, `POST /users/me/change-password` | đã đăng nhập | Implemented |
| | `GET/POST /users`, `GET/PATCH /users/{id}` | `user.manage` | Implemented |
| Audit | `GET /audit-logs` | `audit.read` | Implemented |
| Cinemas | `GET /cinemas` | public | Implemented |
| | `GET /cinemas/{id}`, `GET /cinemas/{id}/auditoriums`, `GET /auditoriums/{id}`, `GET /auditoriums/{id}/seat-map` | public | Implemented (2.2) |
| | `POST /cinemas`, `PATCH/DELETE /cinemas/{id}`, `POST /cinemas/{id}/auditoriums`, `PATCH/DELETE /auditoriums/{id}`, `PUT /auditoriums/{id}/seats` (template sơ đồ ghế) | `catalog.manage` | Implemented (2.2) |
| Movies | `GET /movies?q&genre_id&age_rating&status&sort`, `GET /movies/{id}`, `GET /genres` | public | Implemented (2.1) |
| | `POST /movies`, `PATCH/DELETE /movies/{id}`, `POST /genres`, `PATCH/DELETE /genres/{id}` | `catalog.manage` | Implemented (2.1) |
| Showtimes | `GET /showtimes?movie_id&cinema_id&date&format&status&include_past`, `GET /showtimes/{id}`, `GET /showtimes/{id}/seats`, `GET /holidays` | public | Implemented (3.1–3.3) |
| | `POST /showtimes`, `PATCH /showtimes/{id}`, `POST /showtimes/{id}/cancel`, `GET/POST /price-rules`, `GET /price-rules/quote`, `PATCH/DELETE /price-rules/{id}`, `POST /holidays`, `DELETE /holidays/{day}` | `showtime.manage` | Implemented (3.1–3.3) |
| Booking | `POST /reservations` (giữ ghế + combo + voucher), `GET /reservations` (của tôi), `GET /reservations/{id}`, `POST /reservations/{id}/cancel` | đã đăng nhập | Implemented (4.1–4.3) |
| | `POST /reservations/{id}/checkout` (header `Idempotency-Key`), `GET /reservations/{id}/payments`, `GET /payments/{id}` | chủ đơn (xem: cả admin, nhân viên đúng rạp) | Implemented (5.1) |
| Tickets | `GET /reservations/{id}/tickets.pdf`, `GET /reservations/{id}/invoice`, `/invoice.pdf`, `GET /tickets/{id}/qr.png`, `GET /tickets/{id}/refund-quote`, `POST /tickets/{id}/cancel`, `POST /tickets/{id}/exchange` | chủ đơn (xem: cả admin, nhân viên đúng rạp) | Implemented (5.2, 5.3) |
| Combo | `GET /combos` | public | Implemented (4.3) |
| | `GET /combos/all`, `POST /combos`, `PATCH /combos/{id}` | `catalog.manage` | Implemented (4.3) |
| Voucher | `POST /vouchers/check` (xem trước mức giảm) | đã đăng nhập | Implemented (4.3) |
| | `GET/POST /vouchers`, `PATCH /vouchers/{id}` | `promotion.manage` | Implemented (4.3) |
| Payment | `GET /payments/vnpay/ipn`, `GET /payments/vnpay/return`, `POST /payments/mock/ipn`, `POST /payments/mock/{id}/simulate` | cổng thanh toán (chữ ký) | Implemented (5.1) |
| Staff | `POST /pos/sales`, `POST /checkin` | `pos.sell`, `ticket.checkin` | Implemented (6.1–6.2) |
| Reports | `GET /reports/revenue?group_by=movie\|showtime\|cinema\|day`, `/reports/revenue.csv`, `/reports/revenue.pdf`, `/reports/occupancy`, `/reports/occupancy.csv`, `/reports/reconciliation` | `report.read` | Implemented (7.1, 7.3, 5.4) |
| Realtime | `WS /api/v1/ws/showtimes/{id}` | public | Implemented (4.1) |
| Hệ thống | `GET /health` (liveness), `GET /ready` (DB + Redis) | public | Implemented |

## 12. Bảo mật, vận hành và kiểm thử — SP-08

- Secret (`JWT_SECRET_KEY`, mật khẩu DB) lấy từ biến môi trường; thiếu `JWT_SECRET_KEY` thì ứng dụng không khởi động.
- Log: một dòng mỗi request, không có body, có `request_id`; key nhạy cảm bị che.
- `/health` không chạm DB (dùng cho healthcheck container); `/ready` kiểm DB và Redis, trả `503` nếu một trong hai lỗi.
- Kiểm thử:

  | Mức | Nội dung | Chạy |
  |---|---|---|
  | Unit | micro ORM, JWT/bcrypt, bảng quyền, middleware (request id, envelope lỗi, rate limit với Redis giả) | `pytest tests/unit` |
  | Integration | API qua `TestClient` với DB thật: auth, tài khoản, khoá lạc quan, audit, rạp, phòng, sơ đồ ghế, phim, thể loại, suất chiếu (trùng lịch, giá chốt), bảng giá, ngày lễ, giữ ghế, combo, voucher, WebSocket, thanh toán mock/VNPay (IPN, hoàn tiền tự động), vé QR/PDF/hoá đơn/email, check-in, hoàn/đổi vé, huỷ suất, POS, điểm, báo cáo/đối soát; test đồng thời 50 luồng giữ ghế và 10 luồng gửi lặp IPN (chỉ MySQL) | `pytest` (SQLite) và `TEST_DATABASE_URL=... pytest` (MySQL) |
  | API end-to-end | Postman collection qua Nginx | `make api-test` |
  | Tải | k6: 200 VU giữ ghế cùng suất | task 8.2 |
