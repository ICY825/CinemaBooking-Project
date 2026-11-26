# Architecture (arc42 + C4)

Nhãn trạng thái dùng xuyên suốt tài liệu: **Implemented** = có mã chạy được và có test; **Model only** = đã có bảng (migration) và model nhưng chưa có API; **Proposed** = mới là thiết kế.

## 1. Mục tiêu và các bên liên quan

Cinema Booking quản lý một chuỗi rạp: phim, phòng và sơ đồ ghế, suất chiếu, giá vé, đặt vé online và tại quầy, thanh toán, vé QR, hoá đơn, báo cáo doanh thu. Phạm vi nghiệp vụ nằm ở [PRD](PRD.md), hành vi API ở [SPEC](SPEC.md), bảng và ràng buộc ở [ERD](ERD.md), luồng người dùng ở [USE_CASES](USE_CASES.md).

| Bên liên quan | Quan tâm |
|---|---|
| Giảng viên / người chấm | nghiệp vụ cốt lõi chạy được, demo khớp mã nguồn, có bằng chứng kiểm thử |
| Khách hàng | chọn ghế nhanh, không bị bán trùng ghế, nhận vé QR |
| Nhân viên rạp | bán vé quầy, soát vé nhanh, chỉ thấy dữ liệu rạp mình |
| Admin | quản lý danh mục, suất chiếu, giá, tài khoản; xem báo cáo và nhật ký |
| Người phát triển | module độc lập, môi trường dựng lại được bằng Docker Compose |

### 1.1 Mục tiêu chất lượng

| # | Mục tiêu | Tình huống | Thước đo | Ưu tiên |
|---|---|---|---|---|
| Q1 | **Không bán trùng ghế** | nhiều người cùng giữ một ghế lúc mở bán | đúng một request thắng, còn lại `409`; test 50 luồng trên MySQL (task 4.4) | 1 |
| Q2 | **Phân quyền đúng vai trò và phạm vi** | gọi API ngoài vai trò, nhân viên thao tác rạp khác | `401/403` cho 100% API cần quyền; nhân viên chỉ thấy rạp mình (PRD BR5) | 1 |
| Q3 | **Toàn vẹn và truy vết** | lỗi giữa chừng, hai admin sửa cùng lúc | rollback trọn transaction; `row_version` cũ trả `409`; mọi thao tác ghi của admin/nhân viên có `audit_logs` cùng transaction | 1 |
| Q4 | **Không lộ dữ liệu nhạy cảm** | ghi log, audit, lỗi validate | không log mật khẩu/token; audit bỏ `password_hash`, `token_version`; lỗi 422 không trả lại `input` | 1 |
| Q5 | **Chịu tải khi mở bán** | 200 người dùng ảo đặt vé | p95 < 500 ms (PRD NFR2, đo bằng k6 ở task 8.2) | 2 |
| Q6 | **Dễ bảo trì theo module** | thêm module mới (phim, suất chiếu...) | không sửa module khác; chiều phụ thuộc router → service → repository | 2 |
| Q7 | **Bàn giao kiểm chứng được** | nghiệm thu | CI: ruff + mypy + test trên SQLite và MySQL + coverage ≥ 80% + smoke test Compose | 2 |

## 2. Ràng buộc

| # | Ràng buộc | Hệ quả |
|---|---|---|
| C1 | Stack: FastAPI + SQLAlchemy 2 (sync) + MySQL 8 + Redis 7 + AngularJS 1.8 + Nginx + Docker Compose | đổi stack phải có ADR |
| C2 | MySQL là nơi lưu dữ liệu gốc; [ERD](ERD.md) là hợp đồng schema; mọi thay đổi schema đi qua Alembic | không sửa DB bằng tay |
| C3 | Test tự động chạy được không cần Docker (SQLite in-memory) và trên MySQL thật (CI) | SQL tay phải chạy được trên cả hai (ADR-003) |
| C4 | Frontend không truy cập DB/Redis; mọi quyền kiểm ở backend | UI ẩn nút chỉ để tiện, không phải lớp bảo vệ |
| C5 | Giao diện tiếng Việt, giờ `Asia/Ho_Chi_Minh`, tiền VND | DB lưu UTC, tiền `NUMERIC(12,2)` |
| C6 | Một người thực hiện, 9 tuần (PLAN) | ưu tiên M1; combo/voucher, thành viên có thể lùi |

## 3. Bối cảnh (C4 Level 1)

```mermaid
flowchart LR
    guest(["👤 Khách vãng lai"])
    customer(["👤 Khách hàng"])
    staff(["👤 Nhân viên rạp"])
    admin(["👤 Admin"])

    subgraph boundary["Cinema Booking System Boundary"]
        cb["Cinema Booking<br/><i>[Software System]</i><br/>Phim, suất chiếu, sơ đồ ghế, đặt vé, vé QR, hoá đơn, báo cáo"]
    end

    pay["Cổng thanh toán<br/><i>[External — VNPay sandbox / mock]</i>"]
    mail["Email SMTP<br/><i>[External — MailHog khi dev]</i>"]

    guest -- "xem phim, lịch chiếu, sơ đồ ghế; đăng ký" --> cb
    customer -- "đặt vé, thanh toán, xem/huỷ/đổi vé" --> cb
    staff -- "bán vé quầy, soát vé QR" --> cb
    admin -- "danh mục, suất chiếu, giá, tài khoản, báo cáo, audit" --> cb
    cb -- "tạo giao dịch, hoàn tiền" --> pay
    pay -- "IPN/webhook có checksum" --> cb
    cb -- "email đặt lại mật khẩu, vé PDF" --> mail

    style cb fill:#1168bd,color:#fff
    style pay fill:#999,color:#fff
    style mail fill:#999,color:#fff
```

## 4. Chiến lược giải pháp

**Một câu:** *modular monolith FastAPI giữ toàn bộ nghiệp vụ và transaction, MySQL quyết định cuối cùng chuyện ghế trống hay không, Redis chỉ làm việc phụ (rate limit, realtime, cache, hàng đợi), mọi hệ thống ngoài đi qua adapter.*

| Mục tiêu | Chiến lược | Ở đâu |
|---|---|---|
| Q1 | giữ ghế bằng một câu `UPDATE` có điều kiện trên `showtime_seats` + UNIQUE(showtime_id, seat_id) | SPEC mục 6, ADR-005 |
| Q2 | JWT + `require_permission` theo vai trò; phạm vi rạp kiểm ở `permissions.py` của module | mục 8, ADR-004 |
| Q3 | service sở hữu transaction; `update_versioned` kiểm `row_version`; `record_audit` cùng transaction | mục 5.3, ADR-003 |
| Q4 | `redact` + bỏ trường bí mật khỏi audit; error handler không trả `input` | mục 8 |
| Q6 | mỗi domain một thư mục `app/modules/<domain>/`, mỗi bảng đúng một repository sở hữu | mục 5.3, ADR-001 |
| Q7 | Makefile + CI: lint, type check, test hai loại DB, migration lên/xuống, smoke Compose | mục 7, mục 11 |

## 5. Khối xây dựng

### 5.1 C4 Level 2 — container

```mermaid
flowchart LR
    user(["👤 Người dùng (trình duyệt)"])

    subgraph system["Cinema Booking — Docker Compose"]
        direction TB
        nginx["Nginx<br/><i>[Implemented]</i><br/>phục vụ SPA, chuyển tiếp /api, sinh X-Request-ID"]
        web["AngularJS SPA<br/><i>[Implemented — tuần 1]</i><br/>layout 3 vai trò, tài khoản, hồ sơ"]
        api["FastAPI API<br/><i>[Implemented — toàn bộ nghiệp vụ backend: danh mục, suất, đặt vé, thanh toán, vé, POS, check-in, báo cáo]</i><br/>xác thực, phân quyền, nghiệp vụ, transaction"]
        worker["Celery worker + beat<br/><i>[Proposed — task 3.4; tạm thời job nhả ghế chạy trong API]</i><br/>nhả ghế hết hạn, email, PDF"]
        db[("MySQL 8<br/><i>[Implemented]</i><br/>16 bảng, Alembic")]
        redis[("Redis 7<br/><i>[Implemented — rate limit]</i><br/>rate limit; sau: pub/sub ghế, cache, broker")]
        mailhog["MailHog<br/><i>[Implemented]</i>"]
    end

    pay["Cổng thanh toán<br/><i>[External]</i>"]

    user -->|HTTP :8080| nginx
    nginx -->|tệp tĩnh| web
    nginx -->|"/api, /docs, /health, /ready"| api
    web -->|REST/JSON| api
    api -->|SQLAlchemy Session · SQL tay| db
    api -->|rate limit| redis
    api -->|SMTP| mailhog
    redis -.->|job đã commit| worker
    worker -.-> db
    worker -.-> mailhog
    api -.->|adapter HTTPS| pay
```

- **Nginx:** điểm vào duy nhất. SPA và API cùng origin nên không cần CORS. Giữ `X-Request-ID` của client hoặc sinh mới, ghi đè `X-Forwarded-For` để client không giả IP. Có IP tĩnh trong mạng Compose, API chỉ tin `X-Forwarded-For` từ IP này.
- **AngularJS SPA:** hiển thị, điều hướng, route guard theo vai trò (chỉ để tiện). Không có bước build: thư viện nằm trong `src/frontend/vendor/`.
- **FastAPI API:** nơi duy nhất đọc/ghi dữ liệu nghiệp vụ.
- **MySQL (InnoDB):** dữ liệu gốc, audit, trạng thái ghế. Phiên kết nối ép UTC.
- **Redis:** rate limit (đã có). Theo kế hoạch còn làm pub/sub trạng thái ghế, cache dashboard và broker Celery; Redis sập thì không bán trùng ghế vì DB mới là nơi quyết định.

### 5.2 C4 Level 3 — bên trong FastAPI API

```mermaid
flowchart TB
    client["Nginx / TestClient"]
    db[("MySQL / SQLite")]
    redis[("Redis")]

    subgraph api["FastAPI API"]
        direction TB
        subgraph pipeline["app/middleware — chạy cho mọi request"]
            direction LR
            rid["RequestIDMiddleware"] --> cors["CORS"] --> audit["AuditMiddleware<br/>log truy cập"] --> rl["RateLimitMiddleware"]
        end
        deps["app/dependencies.py<br/>get_current_user · require_permission"]
        subgraph modules["app/modules/&lt;domain&gt;"]
            direction LR
            router["router.py<br/>HTTP ↔ schema"] --> service["service.py<br/>nghiệp vụ, transaction, audit"] --> repo["repository.py<br/>SQL tay + dataclass"]
            service --> perms["permissions.py<br/>phạm vi bản ghi"]
        end
        common["app/common/db.py<br/>micro ORM"]
        core["app/core<br/>config · security · exceptions · permissions · logging"]
        errors["middleware/error_handler.py<br/>envelope lỗi"]
    end

    client --> rid
    rl --> router
    rl --> redis
    router --> deps
    repo --> common --> db
    service -.raise AppError.-> errors
```

### 5.3 Module nghiệp vụ và quyền sở hữu dữ liệu

Mỗi bảng có đúng một module sở hữu; chỉ `repository.py` của module đó viết SQL trên bảng. Module khác cần dữ liệu thì gọi `service` của module sở hữu (ví dụ `users` gọi `cinemas_service.cinema_exists`).

| Module | Bảng sở hữu | Trạng thái | Task |
|---|---|---|---|
| `auth` | (không có; dùng `users` qua repository của users) | Implemented | 1.3 |
| `users` | `users` | Implemented | 1.3 |
| `audit_logs` | `audit_logs` | Implemented (ghi + tra cứu) | 1.3, 6.4 |
| `cinemas` | `cinemas`, `auditoriums`, `seats` | Implemented (đọc danh sách rạp); CRUD + editor sơ đồ ghế: Model only | 2.2 |
| `movies` | `movies`, `genres`, `movie_genres` | Model only | 2.1 |
| `showtimes` | `showtimes`, `showtime_seats`, `price_rules`, `holidays` | Model only | 3.1–3.3 |
| `bookings` | `reservations`, `tickets` | Model only | 4.1–4.4, 5.2–5.3, 6.2 |
| `payments` | `payments` | Model only | 5.1 |
| `invoices` | `invoices` | Model only | 5.2 |
| `reports` | (chỉ đọc) | Proposed | 7.1 |

### 5.4 Cấu trúc mã nguồn

```text
src/backend/
├── app/
│   ├── main.py            # create_app(): middleware, router, /health, /ready
│   ├── dependencies.py    # get_current_user, require_permission, client_ip
│   ├── models.py          # gom model cho Alembic
│   ├── core/              # config, database, security (JWT, bcrypt), exceptions, constants,
│   │                      # permissions (vai trò → quyền), logging (redact)
│   ├── common/            # db.py (micro ORM), mixins, enums, schemas (Page, fields), utils
│   ├── middleware/        # request_id, error_handler, audit, rate_limit
│   ├── integrations/      # email (SMTP); thanh toán, PDF: sau
│   └── modules/<domain>/  # models, schemas, repository, service, router, permissions, exceptions
├── migrations/            # Alembic
├── scripts/               # seed.py (--reset), create_admin.py
└── tests/{unit,integration}/
```

## 6. Runtime view

### 6.1 Giữ ghế và thanh toán online (task 4.2, 5.1)

```mermaid
sequenceDiagram
  autonumber
  actor KH as Khách hàng
  participant UI as Web (AngularJS)
  participant API as FastAPI
  participant R as Redis
  participant DB as MySQL
  participant PG as Cổng thanh toán
  participant W as Worker (Celery)

  KH->>UI: Chọn suất chiếu
  UI->>API: GET /showtimes/{id}/seats
  API->>DB: SELECT showtime_seats (status, price)
  API-->>UI: Sơ đồ ghế
  UI->>API: WS /ws/showtimes/{id} (theo dõi realtime)

  KH->>UI: Chọn ghế A5, A6 → Tiếp tục
  UI->>API: POST /reservations {showtime_id, seat_ids}
  API->>R: Rate limit INCR user:{id} (≤ 10/phút)
  API->>DB: BEGIN · INSERT reservations (pending, expires_at = now+10 phút)
  API->>DB: UPDATE showtime_seats SET status='held', reservation_id, held_until<br/>WHERE seat_id IN (...) AND (available OR held hết hạn)
  alt Số dòng cập nhật = số ghế yêu cầu
    API->>DB: COMMIT
    API->>R: PUBLISH showtime:{id} {A5,A6: held}
    R-->>UI: Các client khác thấy ghế chuyển sang "đang giữ"
    API-->>UI: 201 {reservation, expires_at}
  else Có ghế đã bị người khác giữ
    API->>DB: ROLLBACK
    API-->>UI: 409 SEAT_TAKEN {seat_ids}
  end

  KH->>UI: Thanh toán
  UI->>API: POST /reservations/{id}/checkout {provider}
  API->>DB: INSERT payments (pending, idempotency_key)
  API-->>UI: redirect_url
  UI->>PG: Chuyển sang trang thanh toán
  PG->>API: IPN /payments/vnpay/ipn (checksum)
  API->>DB: BEGIN · payment đã xử lý? (idempotent theo provider_txn_id)
  API->>DB: UPDATE showtime_seats SET status='sold'<br/>WHERE reservation_id=:r AND held_until >= now()
  alt Ghế vẫn đang được giữ cho đơn này
    API->>DB: reservation → confirmed · INSERT tickets (code QR), invoices · payment → succeeded
    API->>DB: INSERT outbox (email vé + PDF) · COMMIT
    API->>R: PUBLISH ghế → sold
    W->>DB: Đọc outbox
    W->>W: Render PDF vé + hoá đơn (ReportLab, QR)
    W-->>KH: Email xác nhận kèm PDF
  else Hết thời gian giữ ghế
    API->>DB: payment → succeeded, reservation → refunded · COMMIT
    API->>PG: Yêu cầu hoàn tiền
  end
  PG-->>UI: Quay về trang kết quả
  UI->>API: GET /reservations/{id}
  API-->>UI: confirmed + danh sách vé
```

### 6.2 Nhả ghế hết hạn (task 3.4)

```mermaid
sequenceDiagram
  participant B as Celery beat (mỗi 30s)
  participant W as Worker
  participant DB as MySQL
  participant R as Redis

  B->>W: release_expired_holds
  W->>DB: UPDATE showtime_seats SET status='available', reservation_id=NULL<br/>WHERE status='held' AND held_until < now() RETURNING showtime_id, seat_id
  W->>DB: UPDATE reservations SET status='expired' WHERE status='pending' AND expires_at < now()
  W->>R: PUBLISH ghế → available
  Note over W,DB: Job có chạy chậm cũng không sao:<br/>câu giữ ghế luôn coi ghế held đã hết hạn là trống.
```

### 6.3 Check-in tại cửa phòng chiếu (task 6.2)

```mermaid
sequenceDiagram
  autonumber
  actor NV as Nhân viên
  participant UI as Web (camera)
  participant API as FastAPI
  participant DB as MySQL

  NV->>UI: Quét QR "CB1.<code>.<sig>"
  UI->>API: POST /checkin {qr}
  API->>API: Kiểm tra chữ ký HMAC
  API->>DB: SELECT ticket + showtime + cinema
  API->>API: Kiểm tra đúng rạp của nhân viên, từ -30' đến +15' so với giờ chiếu
  API->>DB: UPDATE tickets SET status='used', checked_in_at, checked_in_by<br/>WHERE code=:c AND status='valid'
  alt 1 dòng được cập nhật
    API-->>UI: 200 {phim, phòng, ghế} → màn hình xanh
  else 0 dòng (vé đã dùng / đã huỷ)
    API-->>UI: 409 TICKET_USED {checked_in_at} → màn hình đỏ
  end
```

### 6.4 Admin sửa tài khoản — thành công và xung đột phiên bản (Implemented)

```mermaid
sequenceDiagram
  autonumber
  actor A as Admin
  participant N as Nginx
  participant API as FastAPI
  participant DB as MySQL

  A->>N: PATCH /api/v1/users/5 {is_active:false, row_version:3}
  N->>API: + X-Request-ID, X-Forwarded-For
  API->>API: get_current_user (JWT, token_version) · require_permission(user.manage)
  API->>DB: SELECT users WHERE id=5
  API->>DB: UPDATE users SET is_active=false, token_version=token_version+1,<br/>row_version=row_version+1 WHERE id=5 AND row_version=3
  alt 1 dòng được cập nhật
    API->>DB: INSERT audit_logs (before, after, ip, request_id)
    API->>DB: COMMIT
    API-->>A: 200 {..., row_version: 4}
  else 0 dòng (người khác đã sửa trước)
    API->>DB: ROLLBACK
    API-->>A: 409 {error:{code:"VERSION_CONFLICT"}, request_id}
  end
```

## 7. Triển khai

| Môi trường | Cách chạy | Ghi chú |
|---|---|---|
| Dev / demo | `docker compose up -d --build` | api tự chạy `alembic upgrade head` + `scripts/seed.py` rồi uvicorn `--reload`; mã nguồn mount vào container |
| Local không Docker | `uvicorn app.main:app` với `src/backend/.env` (SQLite, `RATE_LIMIT_ENABLED=false`) | để sửa nhanh; không có Redis/MailHog |
| CI | GitHub Actions `.github/workflows/ci.yaml` | lint → test (SQLite + MySQL) → migration lên/xuống → smoke Compose |
| Production | chưa có | cần HTTPS, secret quản lý ngoài repo, worker tách beat |

## 8. Khái niệm xuyên suốt

- **Xác thực:** access token 15 phút, refresh token 7 ngày, liên kết đặt lại mật khẩu 30 phút, đều là JWT mang `ver = users.token_version`. Đăng xuất, đổi/đặt lại mật khẩu, khoá tài khoản, đổi vai trò đều tăng `token_version`, nên token cũ hết hiệu lực ngay. JWT không mang vai trò: quyền luôn đọc lại từ DB mỗi request.
- **Phân quyền:** `require_permission(code)` tra bảng `ROLE_PERMISSIONS` trong `app/core/permissions.py`. Phạm vi bản ghi (nhân viên chỉ ở rạp của mình, admin không tự khoá mình) nằm ở `permissions.py` của module.
- **Envelope lỗi:** mọi lỗi trả `{"error": {"code", "message", "details"?}, "request_id"}` (SPEC mục 3.2), do `middleware/error_handler.py` dựng. Lỗi 422 liệt kê `location/message/type/context`, không bao giờ trả `input`.
- **Request ID:** `X-Request-ID` đi từ Nginx → log truy cập → header response → cột `audit_logs.request_id`, nên từ một dòng audit tìm được đúng dòng log.
- **Audit:** `record_audit` ghi trong transaction nghiệp vụ; audit lỗi thì thay đổi cũng rollback. `before/after` qua `redact` và bỏ `password_hash`, `token_version`.
- **Khoá lạc quan:** client gửi `row_version`; `update_versioned` kiểm và tăng trong cùng câu UPDATE; sai phiên bản trả `409 VERSION_CONFLICT`.
- **Rate limit:** Redis, cửa sổ cố định, khoá theo IP đã băm. Đăng nhập 10 lần/phút, quên mật khẩu 5 lần/15 phút, giữ ghế 10 lần/phút theo người dùng (khoá theo `sub` của access token), còn lại 120 lần/phút. Redis lỗi: hai route nhạy cảm trả 503, route khác vẫn chạy.
- **Logging:** một dòng mỗi request (method, mẫu route, status, thời gian, actor, request_id), không có body; `SensitiveDataFilter` che key nhạy cảm.
- **Thời gian và tiền:** DB lưu UTC (`timestamptz`), hiển thị `Asia/Ho_Chi_Minh`; tiền `NUMERIC(12,2)` và `Decimal`.

## 9. Quyết định kiến trúc (ADR)

| ADR | Quyết định | Trạng thái |
|---|---|---|
| ADR-001 | **Modular monolith** theo `app/modules/<domain>/` (router → service → repository), mỗi bảng một module sở hữu. Không tách microservice: một người làm, một DB, transaction cần xuyên nhiều bảng (giữ ghế + đơn + thanh toán) | Accepted 25/09/2026 |
| ADR-002 | ~~**PostgreSQL là nơi quyết định**~~ (thay bởi ADR-008), Alembic quản lý schema. Enum lưu VARCHAR để thêm giá trị không cần `ALTER TYPE` và để chạy được trên SQLite trong test | Superseded 25/11/2026 |
| ADR-003 | **Micro ORM kiểu Dapper** cho mọi module (`app/common/db.py`): SQL viết tay chạy qua SQLAlchemy `text()` với tham số bind, kết quả map sang dataclass bất biến; không dùng query/unit-of-work của ORM trong code nghiệp vụ. Vẫn dùng engine/`Session`/transaction của SQLAlchemy nên không đổi stack; model ORM chỉ còn cho Alembic, seed và test factory. Lý do: câu giữ ghế, check-in, báo cáo cần SQL tường minh (UPDATE có điều kiện, GROUP BY) và dễ đọc lại khi review. Hệ quả: repository tự đặt `updated_at`, tên cột động phải qua allowlist, SQL phải chạy được trên cả SQLite và MySQL (CI chạy test trên cả hai) | Accepted 28/09/2026 — Implemented cho auth, users, audit_logs, cinemas, movies |
| ADR-004 | **JWT access/refresh + `token_version`** thay cho bảng phiên: thu hồi tức thì bằng một phép tăng số, không cần lưu từng token | Accepted 25/09/2026 |
| ADR-005 | **Giữ ghế bằng UPDATE có điều kiện trên `showtime_seats`**, không dùng khoá Redis làm nguồn sự thật (SPEC mục 6) | Accepted 25/09/2026 — Implemented 26/11/2026, test 50 luồng trên MySQL |
| ADR-006 | **Envelope lỗi thống nhất + X-Request-ID** cho mọi response lỗi, kể cả 429 từ middleware | Accepted 28/09/2026 |
| ADR-007 | **AngularJS 1.8 không có bước build**, Nginx phục vụ tĩnh: tận dụng prototype sơ đồ ghế có sẵn, không cần Node trong môi trường chạy | Accepted 25/09/2026 |
| ADR-008 | **MySQL 8 (InnoDB, utf8mb4) là nơi quyết định**, thay PostgreSQL theo yêu cầu. Alembic quản lý schema, enum vẫn lưu VARCHAR. Hệ quả cho SQL tay: không `RETURNING` (dùng `sql.insert` lấy `lastrowid`), không `= ANY(:ids)` (dùng `sql.in_params`), LIKE `ESCAPE '!'`, cột trùng từ khoá bọc backtick, phiên ép `time_zone='+00:00'`; `rowcount` của MySQL là số dòng thực sự đổi nên UPDATE có điều kiện luôn đổi ít nhất một cột. SQLite vẫn dùng cho test nhanh; CI chạy cùng bộ test trên MySQL 8.4 | Accepted 25/11/2026 |
| ADR-009 | **Module `reports` chỉ đọc, được ghép nhiều bảng**: ngoại lệ của "mỗi bảng một module sở hữu" (ADR-001) vì báo cáo cần tổng hợp giao dịch, khoản hoàn, đơn, suất, phim, rạp; gọi lần lượt từng service sẽ chậm và rối. Ràng buộc: chỉ SELECT, không bao giờ ghi; đổi schema các bảng liên quan phải sửa cả `reports/repository.py` | Accepted 27/11/2026 |

## 10. Rủi ro và nợ kỹ thuật

| Rủi ro | Ảnh hưởng | Giảm thiểu |
|---|---|---|
| Test đồng thời trên SQLite không phản ánh MySQL | bán trùng ghế lọt qua test | test 4.4 và k6 bắt buộc chạy trên MySQL (`make test-mysql`, CI) |
| SQL tay khác nhau giữa SQLite và MySQL | chạy đúng khi test, sai khi thật | CI chạy toàn bộ test trên cả hai; quy ước SQL ở docstring `app/common/db.py` |
| Rate limit theo IP chặn nhầm nhiều người sau cùng NAT | khách bị 429 lúc mở bán | giới hạn giữ ghế theo `user_id` ở task 4.2 |
| Worker/beat chưa có | ghế hết hạn chỉ được "nhả" logic, email chạy trong BackgroundTasks | task 3.4 |
| Chưa có HTTPS, secret trong `.env` | chỉ dùng cho demo | ghi rõ trong README; production phải khác |

## 11. Fitness functions (kiểm tra tự động)

| Kiểm tra | Công cụ | Ở đâu |
|---|---|---|
| Không lỗi lint, format đúng | `ruff check`, `ruff format --check` | CI job `lint`, `make lint` |
| Kiểu dữ liệu | `mypy app` | CI job `lint`, `make typecheck` |
| Hành vi API + micro ORM trên SQLite và MySQL | `pytest` (+ `TEST_DATABASE_URL`) | CI job `test`, `make test`, `make test-mysql` |
| Coverage backend ≥ 80% | `pytest --cov --cov-fail-under=80` | CI job `test`, `make coverage` |
| Model khớp migration | `alembic check`, `alembic downgrade base && upgrade head` | CI job `test` |
| Stack dựng được từ repo sạch | `docker compose up --wait` + đăng nhập qua Nginx | CI job `smoke` |
