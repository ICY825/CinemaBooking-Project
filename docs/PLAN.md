# Kế hoạch triển khai – Cinema Booking (Python + FastAPI)

Tài liệu này chi tiết hoá `Cinema_Booking_Master_Plan.xlsx` thành thiết kế kỹ thuật và việc cần làm theo tuần.
Tiến độ (trạng thái, % hoàn thành) vẫn cập nhật trong file Excel; tài liệu này trả lời câu hỏi *làm thế nào*.

- Thời gian: 21/09/2026 – 22/11/2026 (~9 tuần, 3 sprint)
- Mốc: **M1 18/10** đặt vé + giữ ghế chạy được · **M2 08/11** thanh toán + quầy + báo cáo · **M3 20/11** demo & bàn giao
- Vai trò: Khách hàng · Nhân viên rạp (bán vé quầy, soát vé) · Admin

---

## 1. Đối chiếu yêu cầu đề tài với master plan

| # | Yêu cầu đề tài | Task trong master plan | Mốc |
|---|---|---|---|
| 1 | Danh mục phim (tên, thể loại, thời lượng, rating) | 2.1, 2.3 | M1 |
| 2 | Lịch chiếu, sơ đồ ghế, định giá theo giờ/ghế | 2.2, 3.1, 3.2, 3.3 | M1 |
| 3 | Đặt vé online, chọn ghế, hold ghế tạm thời | 4.1, 4.2, 4.3 | M1 |
| 4 | Check-in vé QR, hoàn/đổi vé theo chính sách | 5.2, 5.3, 6.2 | M2 |
| 5 | Báo cáo doanh thu theo phim, suất chiếu | 7.1, 7.3 | M2 |
| 6 | Chống đặt trùng ghế, xử lý đồng thời cao | 4.2, 4.4, 8.2 | M1 / M3 |
| NFR | Lock ghế · in vé PDF · rate-limit API đặt vé | 4.2 · 5.2 · 4.2 + 8.1 | |
| Bàn giao | Flow đặt vé → check-in · template sơ đồ ghế · dashboard doanh thu phim | 1.1 + 9.3 · 2.2 · 7.1 | M3 |

**Những điểm master plan còn thiếu, đề xuất bổ sung:**
- **Đổi vé**: task 5.3 mới ghi "hủy vé/hoàn tiền". Cần thêm đổi vé (xem mục 5.4).
- **Hoá đơn (invoices)**: có trong danh sách dữ liệu của đề tài nhưng chưa có task nào. Gộp vào 5.2 (sinh hoá đơn cùng lúc với vé).
- **Rate-limit API đặt vé**: hiện chỉ nằm trong bước rà soát 8.1. Nên làm ngay ở 4.2, vì đây là yêu cầu bắt buộc.

---

## 2. Công nghệ

Đề tài gợi ý .NET 8; nhóm chọn Python. Bảng quy đổi:

| Gợi ý của đề tài | Lựa chọn | Ghi chú |
|---|---|---|
| ASP.NET Core | **FastAPI** (Python 3.11), Pydantic v2 | Tự sinh OpenAPI/Swagger tại `/docs` |
| EF Core migration | **SQLAlchemy 2.0 + Alembic** | |
| SQL Server / PostgreSQL / MySQL | **MySQL 8** (InnoDB, utf8mb4) | Đổi từ PostgreSQL ngày 25/11/2026 theo yêu cầu (ADR-008). Test tự động chạy trên SQLite in-memory và MySQL thật |
| Cache | **Redis 7** | Pub/sub trạng thái ghế, rate limit, cache dashboard |
| Job nền | **Celery + Redis** (worker + beat) | Nhả ghế hết hạn, gửi email, render PDF |
| QuestPDF | **ReportLab** + `qrcode` | Vé, hoá đơn, báo cáo |
| HTML/CSS/JS (AngularJS) | **AngularJS 1.8** (file local trong `src/frontend/vendor/`) + nginx | Tận dụng giao diện sơ đồ ghế trong `src/frontend/prototype/seat-map.html` |
| Mail | **MailHog** | Xem mail tại http://localhost:8025 |
| Test | pytest + httpx `TestClient`, **k6** (load), Playwright (E2E) | |
| Triển khai | **Docker Compose**: api, worker, beat, db, redis, mailhog, web | |

---

## 3. Kiến trúc & thư mục

```
CinemaBooking/
├─ docker-compose.yml
├─ Makefile
├─ .env.example
├─ infrastructure/nginx/      # reverse proxy
├─ docs/                      # PRD, SPEC, ERD, USE_CASES, ARCHITECTURE, PLAN
└─ src/
   ├─ frontend/                # AngularJS SPA (public / staff / admin), không cần build
   │  └─ prototype/            # sơ đồ ghế demo độc lập, chưa nối API
   └─ backend/
      ├─ app/
      │  ├─ main.py            # create_app(): middleware, router, /health, /ready
      │  ├─ dependencies.py    # get_current_user, require_permission
      │  ├─ core/              # config, database, security (JWT/bcrypt), exceptions,
      │  │                     # constants, permissions (vai trò → quyền), logging
      │  ├─ common/            # db.py (micro ORM kiểu Dapper), mixins, enums, schemas, utils
      │  ├─ middleware/        # request id, envelope lỗi, audit log, rate limit
      │  ├─ integrations/      # adapter SMTP (thanh toán, PDF: sau)
      │  ├─ workers/           # Celery tasks (từ tuần 3, task 3.4)
      │  └─ modules/<domain>/  # models, schemas, repository, service, router,
      │                        # permissions, exceptions — mỗi bảng một module sở hữu
      ├─ migrations/           # Alembic
      ├─ scripts/              # seed.py, create_admin.py
      └─ tests/{unit,integration}/
```

Nguyên tắc: router chỉ nhận/trả dữ liệu và kiểm quyền; nghiệp vụ nằm trong `service.py`; mọi SQL trên một bảng chỉ nằm trong `repository.py` của module sở hữu bảng đó (chi tiết ở ARCHITECTURE mục 5.3 và ADR-001, ADR-003).

---

## 4. Mô hình dữ liệu

| Bảng | Cột chính | Ràng buộc quan trọng |
|---|---|---|
| `users` | email, password_hash, full_name, role (customer/staff/admin), cinema_id (phạm vi của nhân viên), token_version, loyalty_points | email unique |
| `cinemas` | name, city, address | xoá mềm |
| `auditoriums` | cinema_id, name, cleaning_minutes | unique (cinema_id, name) |
| `seats` | auditorium_id, row_label, col_number, seat_type (standard/vip/couple), is_active | unique (auditorium_id, row_label, col_number) |
| `genres`, `movie_genres` | | |
| `movies` | title, duration_minutes, age_rating (P/K/T13/T16/T18), rating (điểm), release_date, poster_url, trailer_url | xoá mềm |
| `showtimes` | movie_id, auditorium_id, starts_at, ends_at, format (2D/3D/IMAX), base_price, status | chặn trùng phòng (kiểm tra ở service) |
| `price_rules` | seat_type, day_type, time_from/time_to, format, surcharge, priority | |
| `holidays` | date, name | |
| `showtime_seats` | showtime_id, seat_id, status (available/held/sold/blocked), reservation_id, held_until, price | **unique (showtime_id, seat_id)** |
| `reservations` | code, user_id, showtime_id, channel (online/counter), status, expires_at, subtotal, discount, total | code unique |
| `tickets` | reservation_id, showtime_seat_id, code (QR), price, status (valid/used/cancelled/refunded), checked_in_at/by | code unique |
| `invoices` | reservation_id, number, subtotal, discount, vat, total, pdf_path | number unique |
| `payments` | reservation_id, provider, amount, status, provider_txn_id, idempotency_key | idempotency_key unique |
| `audit_logs` | actor_id, action, entity_type, entity_id, before, after, ip | |

Mọi bảng có `created_at`/`updated_at`. Các bảng hay bị sửa đồng thời (users, showtimes, showtime_seats, reservations, payments) có thêm `row_version` để khoá lạc quan (optimistic lock): client gửi kèm `row_version`, và nếu bản ghi đã bị người khác sửa trước thì API trả 409.

---

## 5. Thiết kế các phần khó

### 5.1 Giữ ghế và chống đặt trùng (yêu cầu 3, 6)

- Khi tạo suất chiếu, hệ thống sinh sẵn `showtime_seats` (mỗi ghế một dòng) và chốt giá vào cột `price`.
- **Giữ ghế là một câu UPDATE có điều kiện, chạy trong một transaction:**
  ```sql
  UPDATE showtime_seats
     SET status='held', reservation_id=:rid, held_until=:hold_until, row_version=row_version+1
   WHERE showtime_id=:sid AND seat_id IN (:seat_id_0, :seat_id_1, ...)   -- sql.in_params
     AND (status='available' OR (status='held' AND held_until < :now));
  ```
  Nếu số dòng bị ảnh hưởng nhỏ hơn số ghế yêu cầu thì rollback toàn bộ và trả `409 SEAT_TAKEN`. InnoDB (MySQL) khoá theo dòng nên hai request tranh cùng một ghế thì chỉ một request thắng. `:now` và `:hold_until` (= now + `SEAT_HOLD_MINUTES`) tính ở Python theo UTC để câu SQL chạy giống nhau trên MySQL và SQLite. Câu UPDATE luôn đổi `status`, nên số dòng MySQL trả về (số dòng thực sự thay đổi) đúng bằng số ghế giữ được.
- Database là nơi quyết định cuối cùng. Redis chỉ làm các việc phụ: (a) có thể thêm `SET NX` để từ chối sớm khi quá tải, (b) pub/sub đẩy trạng thái ghế lên WebSocket, (c) rate limit. Vì vậy Redis có sập thì vẫn không bán trùng ghế.
- Khi thanh toán xong: `UPDATE ... SET status='sold' WHERE reservation_id=:rid AND held_until >= now()`. Nếu lúc đó ghế đã hết hạn giữ, đơn chuyển sang trạng thái hoàn tiền tự động.
- Celery beat chạy mỗi 30 giây: nhả các ghế `held` đã quá hạn và chuyển đơn sang `expired`. Job này có chạy chậm cũng không sao, vì câu UPDATE ở trên đã coi ghế hết hạn là ghế trống.
- Test 4.4: 50 luồng cùng giữ một ghế thì đúng 1 luồng thành công, 49 luồng nhận 409. Chạy trên MySQL thật, không chạy trên SQLite.

### 5.2 Định giá (yêu cầu 2)

`giá = base_price(suất, theo định dạng) + phụ thu loại ghế + phụ thu khung giờ/ngày (cuối tuần, ngày lễ)`

- Luôn tính bằng `Decimal` và làm tròn đến 1.000đ.
- Giá được chốt vào `showtime_seats.price` lúc tạo suất, nên sửa bảng giá sau đó không ảnh hưởng tới vé đã bán.
- Khi có nhiều quy tắc cùng khớp thì áp dụng theo `priority`.

### 5.3 Vé QR và check-in (yêu cầu 4)

- `tickets.code` = `secrets.token_urlsafe(16)`. Nội dung QR = `CB1.<code>.<HMAC-SHA256 rút gọn>`, nên không thể đoán mã hoặc tự tạo vé giả.
- Check-in: `UPDATE tickets SET status='used', checked_in_at=now(), checked_in_by=:staff WHERE code=:c AND status='valid'`. Câu lệnh atomic nên một vé không thể dùng lại lần hai.
- Trước khi check-in, kiểm tra thêm: vé đúng rạp của nhân viên, và thời điểm quét nằm trong khoảng từ 30 phút trước đến 15 phút sau giờ chiếu.
- Vé PDF gồm thông tin suất chiếu và mã QR. Worker render PDF, lưu vào thư mục private, người dùng tải qua endpoint có xác thực.

### 5.4 Hoàn / đổi vé (yêu cầu 4)

Chính sách được lưu trong cấu hình nên có thể chỉnh:

| Thời điểm so với giờ chiếu | Hủy vé | Đổi vé |
|---|---|---|
| ≥ 24 giờ | Hoàn 100% | Được đổi (cùng phim, tối đa 1 lần) |
| 2 – 24 giờ | Hoàn 70% | Được đổi |
| < 2 giờ hoặc đã check-in | Không hoàn | Không đổi |

Đổi vé gồm 3 bước trong một transaction: giữ ghế ở suất mới, hủy vé cũ, rồi thu thêm tiền chênh lệch (nếu vé mới rẻ hơn thì không hoàn phần chênh lệch).

### 5.5 Rate limit (NFR)

Dùng Redis, đếm theo cửa sổ thời gian cố định, khoá theo `user_id` (hoặc IP nếu chưa đăng nhập):
- `POST /reservations` (giữ ghế): 10 lần/phút
- `POST /auth/login`: 5 lần/phút

Vượt ngưỡng thì trả `429` kèm header `Retry-After`.

### 5.6 Thanh toán

- Dùng VNPay sandbox, cộng thêm một provider `mock` để demo mà không cần mạng.
- Luồng trạng thái: `pending → succeeded | failed`, sau đó có thể `→ refunded`.
- Webhook/IPN phải kiểm tra checksum và xử lý idempotent theo `provider_txn_id`: nhận trùng webhook không làm đổi kết quả.
- Việc gửi email và tạo PDF được ghi vào outbox, rồi worker xử lý.

### 5.7 Báo cáo (yêu cầu 5)

- Doanh thu = tổng thanh toán thành công trừ tổng tiền đã hoàn, nhóm theo phim / suất chiếu / rạp / ngày.
- Tỉ lệ lấp đầy = số ghế đã bán / tổng số ghế của suất.
- Kết quả cache trong Redis 5 phút, key gồm phạm vi (rạp, khoảng ngày).
- Xuất được PDF và CSV.

---

## 6. API chính (`/api/v1`)

| Module | Endpoint | Quyền |
|---|---|---|
| Auth | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/forgot-password`, `/auth/reset-password` | public |
| Users | `GET/PATCH /users/me`, `POST /users/me/change-password` | đã đăng nhập |
| | `GET/POST /users`, `PATCH /users/{id}` | admin |
| Movies | `GET /movies`, `GET /movies/{id}` | public |
| | `POST/PATCH/DELETE /movies/{id}` | admin |
| Cinemas | `GET /cinemas`, `/auditoriums/{id}/seat-map` | public |
| | CRUD cinemas/auditoriums, `PUT /auditoriums/{id}/seats` (lưu template sơ đồ ghế) | admin |
| Showtimes | `GET /showtimes?movie&cinema&date&format`, `GET /showtimes/{id}/seats` | public |
| | CRUD showtimes, price rules | admin |
| Booking | `POST /reservations` (giữ ghế), `POST /reservations/{id}/checkout`, `POST /reservations/{id}/cancel`, `POST /tickets/{id}/exchange` | khách / nhân viên |
| Payment | `POST /payments/{provider}/ipn` | cổng thanh toán |
| Staff | `POST /pos/sales`, `POST /checkin` | nhân viên |
| Reports | `GET /reports/revenue?group_by=movie\|showtime\|cinema`, `/reports/occupancy`, `.pdf/.csv` | admin |
| Realtime | `WS /ws/showtimes/{id}` | public |

---

## 7. Lịch làm việc theo tuần

| Tuần | Ngày | Task | Kết quả cần có |
|---|---|---|---|
| 1 | 21–27/09 | 1.1–1.4 | Đặc tả, use case, ERD, sequence đặt vé; schema + Alembic; auth JWT/refresh/reset, RBAC, row_version, audit; UI đăng nhập/hồ sơ, layout 3 vai trò |
| 2 | 28/09–04/10 | 2.1–2.4 | CRUD phim, rạp/phòng, **editor sơ đồ ghế**; trang public; seed ≥ 2.000 bản ghi |
| 3 | 05–11/10 | 3.1–3.5 | CRUD suất chiếu (chặn trùng phòng, cộng thời gian dọn phòng), bảng giá, trang chọn suất; Celery/Redis; thử nghiệm PDF/QR |
| 4 | 12–18/10 | 4.1–4.4 | Sơ đồ ghế realtime, giữ ghế 10 phút, rate limit, đơn + combo + voucher, **test đồng thời** → **M1** |
| 5 | 19–25/10 | 5.1–5.4 | VNPay sandbox/mock, vé QR + PDF + hoá đơn + email, hủy/đổi vé, đối soát |
| 6 | 26/10–01/11 | 6.1–6.4 | POS tại quầy, **check-in QR**, thành viên/điểm, xem audit |
| 7 | 02–08/11 | 7.1–7.3 | **Dashboard doanh thu**, khuyến mãi, xuất nhập CSV/Excel, báo cáo PDF → **M2** |
| 8 | 09–11/11 | 8.1–8.3 | Rà soát bảo mật, load test k6, E2E |
| 9 | 12–20/11 | 9.1–9.3 | CI/CD, deploy demo, tài liệu + Postman, video demo → **M3** |

**Trạng thái hiện tại (25/11):** tuần 1 đã xong (1.1–1.5); task 2.1, 2.2, 2.4, 3.1–3.3, 4.1–4.4, 5.1–5.4, 6.1–6.4, 7.1–7.3 xong phần backend (xem mục 10); đạt mốc M1, M2 phía backend. Từ 25/11 chỉ làm backend, kiểm thử API bằng pytest + Postman (không làm thêm frontend). Xem `README.md` để chạy, `docs/` cho tài liệu.

---

## 8. Definition of Done cho mỗi task

- API có schema Pydantic, kiểm quyền đúng vai trò và có test pytest (cả trường hợp thành công lẫn lỗi 400/401/403/409).
- Thay đổi schema phải đi kèm migration Alembic; không sửa DB bằng tay.
- Mọi thao tác ghi của admin/nhân viên đều ghi `audit_logs`.
- Có UI tương ứng, và hiển thị lỗi từ API bằng tiếng Việt.
- Đánh dấu hoàn thành trong file Excel master plan.

## 9. Rủi ro và cách giảm thiểu

| Rủi ro | Cách giảm thiểu |
|---|---|
| Chỉ một người làm (mọi task giao "Đạt"), dễ trễ | Giữ phạm vi M1 tối thiểu; combo/voucher (4.3) và thành viên (6.3) có thể lùi nếu chậm |
| Sandbox cổng thanh toán không ổn định khi demo | Provider `mock` bật bằng biến môi trường |
| Test đồng thời trên SQLite không phản ánh đúng thực tế | Test 4.4 và k6 bắt buộc chạy trên MySQL thật |
| Lệch múi giờ giữa server và suất chiếu | Lưu UTC; hiển thị theo `Asia/Ho_Chi_Minh` |

---

## 10. Nhật ký thực hiện

### Task 1.5 — Tái cấu trúc backend theo modular monolith + micro ORM (hoàn thành 28/09/2026)

Mục tiêu: bám theo cấu trúc một repo tham khảo (FastAPI modular monolith, micro ORM kiểu Dapper), để dễ mở rộng khi vào tuần 2 trở đi (mỗi domain thêm một `app/modules/<domain>/`).

**Đã làm:**
- Chuyển layout sang `src/backend/`, `src/frontend/`, `infrastructure/nginx/`, gom tài liệu đặt tên chuẩn (`PRD.md`, `SPEC.md`, `ERD.md`, `USE_CASES.md`, `ARCHITECTURE.md`) trong `docs/`.
- Tách `app/models/`, `app/api/v1/`, `app/schemas/`, `app/services/` thành `app/modules/<domain>/{models,schemas,repository,service,router,permissions,exceptions}.py` cho `auth`, `users`, `audit_logs`, `cinemas`; các module chưa có API (`movies`, `showtimes`, `bookings`, `payments`, `invoices`) mới có `models.py` và docstring ghi rõ bảng sở hữu + task sẽ triển khai.
- Thêm **micro ORM** `app/common/db.py`: SQL viết tay qua `text()` + tham số bind, map sang dataclass bất biến, ép kiểu theo driver (SQLite trả int/str, Postgres trả đúng kiểu), `update_versioned` cho khoá lạc quan, `order_by`/`where` với allowlist cột. Vẫn dùng `Session`/transaction của SQLAlchemy nên không đổi stack.
- Envelope lỗi thống nhất `{"error": {"code","message","details"?}, "request_id"}` (đổi từ `{"detail": {...}}` cũ), middleware `RequestIDMiddleware` (`X-Request-ID`), `AuditMiddleware` (log truy cập không có body), `RateLimitMiddleware` (Redis, cửa sổ cố định, fail-closed cho route nhạy cảm).
- Bảng quyền theo vai trò `app/core/permissions.py` + `require_permission`; thêm API `GET /audit-logs` (admin, lọc theo actor/action/entity).
- Cột mới `audit_logs.request_id` (migration `0002`), nối một dòng audit với đúng dòng log.
- pyproject.toml (ruff + mypy + pytest + coverage), pin phiên bản trong `requirements.txt`/`requirements-dev.txt`, `Makefile`, `.github/workflows/ci.yaml` (lint → test SQLite+Postgres → migration check → smoke Compose).
- Cập nhật `docker-compose.yml` (service đổi tên theo chuẩn `cinema-booking-*`, api tự `alembic upgrade head` + seed khi start), `infrastructure/nginx/nginx.conf`.
- Frontend: `ApiError` đọc envelope lỗi mới; `admin-users.js`/`dashboards.js` đổi tham số phân trang `size` → `page_size`.
- Viết lại test cũ theo envelope mới, thêm `tests/unit/test_micro_orm.py`, `tests/unit/test_middleware.py`, `tests/integration/test_audit_logs.py`, `tests/integration/test_catalog.py`. **41/41 test pass**, coverage 94%, ruff/mypy sạch, `alembic check` không lệch model.
- Đã build và chạy thử toàn bộ stack bằng Docker Compose (Postgres thật), chạy Postman collection (20 request) và một kịch bản E2E bằng Playwright qua Nginx — tất cả pass.

**Quyết định đã chốt với người dùng (26–28/09):** commit theo nhóm chức năng (không phải mỗi file một commit); micro ORM chạy đồng bộ trên `Session` hiện có (không đổi sang async/asyncpg); đổi định dạng lỗi API sang kiểu envelope mới và sửa luôn frontend + Postman cho khớp.

**Việc còn treo / cần làm tiếp:**
- Chưa commit lên git — đang ở trạng thái working tree có thay đổi lớn, cần commit theo nhóm rồi hỏi trước khi push (theo yêu cầu người dùng).
- `docs/postman/CinemaBooking.postman_collection.json` đã chuyển thành `postman/` ở gốc repo và được `.gitignore` (không commit) — nếu muốn chia sẻ collection cho người chấm/nhóm thì cần bỏ ignore hoặc đính kèm riêng.
- Chưa thêm Celery worker/beat vào compose (vẫn để comment "task 3.4").
- Task 2.1 (phim), 2.2 (rạp/phòng/sơ đồ ghế) là bước tiếp theo hợp lý: đã có sẵn `models.py` cho `movies`, khung `cinemas` đã có router đọc-only, chỉ cần thêm repository/service/router CRUD theo đúng mẫu của `users`/`cinemas`.

### Đổi CSDL sang MySQL 8 + task 2.1, 2.2 (backend) — 25/11/2026

Phạm vi từ ngày này: **chỉ backend**, kiểm thử API bằng pytest và Postman collection (Newman). Frontend AngularJS giữ nguyên, không phát triển thêm.

**Đổi PostgreSQL → MySQL 8 (ADR-008):**
- Driver PyMySQL (+ `cryptography` cho xác thực `caching_sha2_password`). Phiên MySQL ép `time_zone = '+00:00'` (`app/core/database.py::engine_options`), dùng chung cho app, Alembic và test.
- Micro ORM: thêm `insert()` (lấy `lastrowid`, thay `RETURNING`), `execute_many()`, `in_params()` (thay `= ANY(:ids)`); chuẩn hoá tham số bind (datetime có múi giờ → UTC naive, Decimal → chuỗi, Enum → value); đọc cột TIME dạng `timedelta`. LIKE dùng `ESCAPE '!'`; cột trùng từ khoá (`before`) bọc backtick.
- Migration 0001: downgrade chỉ xoá bảng (MySQL không cho xoá index mà khoá ngoại đang dùng). Đã chạy `upgrade → downgrade base → upgrade → alembic check` trên MySQL 8.0.45 và SQLite.
- `docker-compose.yml`: service `mysql` (mysql:8.4, cổng máy 3307); `infrastructure/mysql/init/` tạo DB test; CI chạy test trên MySQL 8.4. `src/backend/scripts/mysql_init.sql` tạo DB + user cho MySQL cài trên máy.

**Task 2.1 — phim, thể loại:** `GET /movies` (lọc `q`, `genre_id`, `age_rating`, `status` = now_showing/coming_soon/ended theo ngày giờ Việt Nam; sắp xếp; phân trang), `GET /movies/{id}`, CRUD admin (PATCH có `row_version`, DELETE xoá mềm, chặn khi còn suất chưa chiếu); `GET/POST /genres`, `PATCH/DELETE /genres/{id}`. Migration `0003` thêm `row_version` cho `movies`, `cinemas`, `auditoriums`.

**Task 2.2 — rạp, phòng, sơ đồ ghế:** CRUD rạp và phòng (xoá mềm; xoá rạp kéo theo phòng; chặn khi còn suất chưa chiếu); `GET /auditoriums/{id}/seat-map` (công khai, nhóm theo hàng, đếm theo loại ghế); `PUT /auditoriums/{id}/seats` nhận `seats` (danh sách tường minh, cho phòng có lối đi) hoặc `layout` (sinh tự động). Lưu sơ đồ theo kiểu đồng bộ: ghế cùng vị trí giữ id, ghế bỏ khỏi template chỉ bị tắt (`is_active = 0`) vì có thể nằm trong vé cũ; kiểm `row_version` của phòng.

**Kiểm chứng:** 55/55 test pass trên SQLite và trên MySQL 8.0.45 thật; ruff, mypy sạch; Postman collection 57 request / 144 assertion pass bằng Newman với API chạy trên MySQL (chạy lặp lại 2 lần vẫn pass).

**Còn treo:** seed ≥ 2.000 bản ghi (task 2.4); chưa chạy thử compose với MySQL bằng Docker (Docker Desktop chưa bật trên máy dev; `docker compose config` hợp lệ); xoá rạp chưa kiểm tra nhân viên đang được gán vào rạp đó.

### Task 2.4, 3.1–3.3 (backend) — 26/11/2026

**Task 3.1 — suất chiếu:** `POST/PATCH /showtimes`, `POST /showtimes/{id}/cancel`, `GET /showtimes` (lọc phim, rạp, ngày giờ Việt Nam, định dạng, trạng thái), `GET /showtimes/{id}`, `GET /showtimes/{id}/seats`. Chặn trùng phòng theo `[starts_at, ends_at + cleaning_minutes)` với mã lỗi mới `409 SHOWTIME_CONFLICT`; khoá dòng phòng chiếu khi xếp suất. Kiểm suất nằm trong khoảng chiếu của phim, ở tương lai, phòng có ghế. Sửa suất chỉ khi chưa có ghế bán/giữ, sinh lại tồn kho và tính giá lại.

**Task 3.2 — bảng giá:** `app/modules/showtimes/pricing.py` (thuần logic): nhóm ghế + nhóm thời gian, mỗi nhóm lấy quy tắc khớp có `priority` cao nhất, làm tròn 1.000đ, khung giờ qua nửa đêm, ngày lễ thắng cuối tuần theo priority. CRUD `/price-rules`, `GET /price-rules/quote` (xem trước giá kèm quy tắc đã áp dụng), CRUD `/holidays`. Giá chốt vào `showtime_seats.price`.

**Task 3.3 — tồn kho ghế theo suất:** mỗi suất có một dòng `showtime_seats` cho mỗi ghế đang dùng; danh sách suất trả `available_seats`, `price_from`; ghế giữ quá hạn coi như trống (BR2).

**Task 2.4 — seed:** `python scripts/seed.py --large` thêm 8 rạp ở 3 thành phố, ~40 phòng (~4.600 ghế), 60 phim, 500 khách, 16 nhân viên, 7 quy tắc giá, 10 ngày lễ và ~310 suất chiếu 2 ngày tới (~36.000 dòng tồn kho ghế): hơn 6.000 bản ghi nghiệp vụ. Mỗi phần dùng bộ sinh số ngẫu nhiên riêng với seed cố định nên chạy lại không sinh thêm bản ghi. Seed thường cũng có bảng giá, ngày lễ và vài suất ngày mai. Suất seed đi qua `showtimes_service.create_showtime`.

**Micro ORM:** tham số datetime/date/time được chuẩn hoá thành chuỗi cùng định dạng SQLAlchemy ghi vào SQLite (luôn có micro giây) để so sánh mốc bằng nhau đúng trên SQLite; thêm converter `int` (SUM của MySQL trả Decimal).

**Kiểm chứng:** 70/70 test (thêm 6 unit test định giá, 9 integration test suất chiếu) pass trên SQLite và MySQL 8.0.45; ruff, mypy sạch; Postman 88 request / 239 assertion pass bằng Newman với API chạy trên MySQL, chạy lặp lại 2 lần.

**Còn treo:** hoàn tiền tự động khi huỷ suất đã bán vé (PRD F4.5) chờ task 5.3; Celery job nhả ghế hết hạn (task 3.4); thử nghiệm PDF/QR (3.5).

### Task 4.1–4.4 (backend) — 26/11/2026 → M1

**4.2 — giữ ghế:** `POST /reservations` giữ ghế 10 phút bằng UPDATE có điều kiện trên `showtime_seats` (SPEC mục 6), nguyên tử (thiếu một ghế là rollback cả đơn), `409 SEAT_TAKEN` kèm ghế bị chiếm; deadlock/lock timeout của InnoDB cũng trả 409. Tối đa 8 ghế/đơn, tối đa 2 đơn `pending` mỗi khách (`409 RESERVATION_LIMIT`, kiểm trong DB nên không phụ thuộc Redis), rate limit 10 lần/phút theo người dùng (PRD NFR3). `GET /reservations`, `GET /reservations/{id}` (chủ đơn, admin, nhân viên đúng rạp), `POST /reservations/{id}/cancel`. Job nền trong tiến trình API (lifespan, mỗi 30 giây) chuyển đơn quá hạn sang `expired` và nhả ghế; đơn quá hạn cũng được đóng ngay khi có người xem.

**4.3 — combo, voucher:** module mới `concessions` (`combos`) và `promotions` (`vouchers`), migration `0004` (thêm `reservation_combos`, `reservations.voucher_id`). Voucher `percent` (có trần) / `amount`, thời hạn, giá trị đơn tối thiểu, số lượt (giữ lượt bằng UPDATE có điều kiện, trả lại khi huỷ/hết hạn), mã lỗi `422 VOUCHER_INVALID` với `details.reason`. `POST /vouchers/check` cho khách xem trước. Quyền mới `promotion.manage` (admin).

**4.1 — realtime:** `WS /api/v1/ws/showtimes/{id}` gửi ảnh chụp trạng thái ghế rồi đẩy sự kiện giữ/nhả sau khi commit; hub trong tiến trình (`showtimes/realtime.py`). Nginx thêm `location /api/v1/ws/` chuyển tiếp header `Upgrade`. Đã thử trên server thật bằng client `websockets`.

**4.4 — test đồng thời:** `tests/integration/test_concurrency.py` (chỉ chạy trên MySQL): 50 luồng cùng giữ một ghế → đúng 1 thắng, 49 `SEAT_TAKEN`; 30 luồng giữ cặp ghế chồng lấn → không ghế nào thuộc hai đơn, mọi đơn thắng giữ đủ ghế. Chạy lặp 5 lần đều pass.

**Kiểm chứng:** pytest 84 pass + 2 skip trên SQLite, 86/86 pass trên MySQL 8.0.45; coverage 94%; ruff, mypy sạch; Postman 122 request / 337 assertion pass bằng Newman, chạy lặp 2 lần (thư mục đặt vé tự huỷ đơn còn treo của lần trước). CI trên GitHub (gồm smoke Docker Compose với MySQL) pass cho các commit trước.

**Còn treo:** thanh toán và xác nhận đơn (5.1: `checkout`, IPN, chuyển ghế `sold`), vé QR + PDF + hoá đơn (5.2), hoàn/đổi vé (5.3); Celery thay job nền (3.4); k6 load test (8.2).

### Kiểm tra tổng thể + task 5.1 (backend) — 26/11/2026

**Kiểm tra tổng thể trước khi làm tiếp:** dựng lại DB dev từ con số 0 trên MySQL (`alembic downgrade base` → `upgrade head` → `alembic check` → `seed.py --large`), lint/mypy/test trên SQLite và MySQL, CI GitHub (gồm smoke Docker Compose với MySQL) pass. Sửa: rate limit giữ ghế đúng PRD NFR3 (10 lần/phút theo người dùng, khoá theo `sub` của access token); seed thêm combo và voucher mẫu; `make api-test` giãn 600 ms vì Nginx có rate limit thật.

**Task 5.1 — thanh toán:** module `payments` + adapter `app/integrations/payments/{mock,vnpay}.py`. Checkout có `Idempotency-Key`, IPN có chữ ký (mock HMAC-SHA256, VNPay HMAC-SHA512 theo API 2.1.0), xử lý kết quả đúng một lần bằng UPDATE có điều kiện; thành công → đơn `confirmed`, ghế `sold`, sinh vé; tiền về khi đơn không còn giữ ghế → hoàn tiền tự động (PRD BR3); đơn 0đ xác nhận ngay. Mã lỗi mới `PAYMENT_PROVIDER_UNAVAILABLE`, `PAYMENT_SIGNATURE_INVALID`, `PAYMENT_AMOUNT_MISMATCH`.

**Kiểm chứng:** pytest 99 pass + 3 skip trên SQLite, 102/102 trên MySQL 8.0.45 (thêm test 10 luồng gửi cùng IPN → đúng 1 lần xác nhận; chạy lặp 3 lần), coverage 94%; Postman 150 request / 416 assertion pass bằng Newman (IPN mock ký bằng CryptoJS trong Postman), chạy lặp 2 lần.

**Còn treo:** VNPay sandbox mới kiểm bằng chữ ký tự sinh trong test, cần `VNPAY_TMN_CODE`/`VNPAY_HASH_SECRET` thật để thử với cổng; vé QR có chữ ký + PDF + hoá đơn + email (5.2); hoàn/đổi vé (5.3); đối soát (5.4).

### Task 5.2–5.4, 6.1–6.4, 7.1–7.3 (backend) — 27/11/2026 → M2

**5.2 — vé, hoá đơn, email:** QR `CB1.<code>.<HMAC>` (`bookings/tickets.py`), PDF vé và hoá đơn bằng fpdf2 + qrcode (font DejaVu/Arial cho tiếng Việt, Docker cài `fonts-dejavu-core`), module `invoices` sinh hoá đơn khi xác nhận (giá đã gồm VAT 10%), email vé kèm 2 PDF gửi trong BackgroundTasks.

**5.3 — hoàn/đổi vé:** `refund_service.py`: huỷ vé theo chính sách (≥24h 100%, 2–24h 70%, <2h không hoàn) dựa trên `tickets.paid_amount`; đổi vé cùng phim tối đa 1 lần (đơn bù chênh lệch, trả xong mới huỷ vé cũ); huỷ suất hoàn toàn bộ (F4.5). Bảng `refunds` ghi từng khoản (migration `0005`).

**5.4 — đối soát:** `GET /reports/reconciliation` (giao dịch theo cổng/trạng thái, khoản hoàn, tổng cần hoàn qua cổng, các lệch cần xử lý tay).

**6.1 — POS:** `POST /pos/sales` bán tại rạp của nhân viên, tiền mặt, xác nhận ngay, gắn email khách. **6.2 — check-in:** `POST /checkin` (đúng rạp, 30 phút trước–15 phút sau giờ chiếu, mỗi vé một lần). **6.3 — điểm thành viên:** 1 điểm/10.000đ, trừ khi hoàn. **6.4 — xem audit:** đã có từ tuần 1 (`GET /audit-logs`).

**7.1, 7.3 — báo cáo:** module `reports` chỉ đọc (ADR-009): doanh thu theo phim/suất/rạp/ngày = đã thu − đã hoàn, tỉ lệ lấp đầy, xuất CSV (BOM cho Excel) và PDF. **7.2 — khuyến mãi:** voucher đã làm ở 4.3.

**Kiểm chứng:** 118/118 pytest trên MySQL 8.0.45; ruff, mypy sạch; Postman 197 request (200 lần gọi) / 542 assertion pass bằng Newman, chạy lặp 2 lần; báo cáo HTML `postman/reports/bao-cao-api.html` (`scripts/newman_report.py`).

**Còn lại (không bắt buộc cho backend):** Celery thay job nền (3.4), cache Redis cho báo cáo, load test k6 (8.2), deploy demo (9.2), video (9.3).
