# Cinema Booking

Hệ thống quản lý rạp chiếu phim: phim, suất chiếu, sơ đồ ghế, đặt vé, vé QR, hoá đơn, báo cáo.
Backend dùng **Python + FastAPI**, kiến trúc modular monolith với micro ORM (xem [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).
Kế hoạch và thiết kế nằm trong [docs/PLAN.md](docs/PLAN.md); tiến độ theo dõi trong `docs/Cinema_Booking_Master_Plan.xlsx`.

## Chạy bằng Docker (MySQL + Redis + MailHog + Nginx)

```bash
cp .env.example .env        # rồi đổi JWT_SECRET_KEY
docker compose up -d --build
```

`api` tự chạy migration và seed dữ liệu mẫu khi khởi động — không cần lệnh nào thêm.

| Địa chỉ | Dùng để |
|---|---|
| http://localhost:8080 | Giao diện web (AngularJS) |
| http://localhost:8080/docs | Swagger: thử trực tiếp từng API (bấm **Authorize**, dán `access_token`) |
| http://localhost:8025 | MailHog: xem email đặt lại mật khẩu |

Tài khoản demo (tự seed khi khởi động), mật khẩu `Cinema@123`:
`admin@cinema.example.com` · `staff@cinema.example.com` · `customer@cinema.example.com`.
Trang đăng nhập có sẵn nút điền nhanh các tài khoản này.

Xoá sạch dữ liệu và seed lại: `docker compose down -v && docker compose up -d --build`.
Có `make` thì dùng `make up` / `make reseed` / `make logs` (xem `make help` cho danh sách đầy đủ).

## Chạy local với MySQL cài trên máy (không cần Docker)

1. Tạo database và user `cinema`: mở `src/backend/scripts/mysql_init.sql` trong MySQL Workbench (đăng nhập root) rồi bấm Execute, hoặc `mysql -u root -p < src/backend/scripts/mysql_init.sql`.
2. Chạy backend:

```bash
cd src/backend
python -m venv .venv
.venv/Scripts/activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # đổi JWT_SECRET_KEY; RATE_LIMIT_ENABLED=false vì không có Redis
alembic upgrade head
python scripts/seed.py          # thêm --large cho bộ dữ liệu lớn (task 2.4)
uvicorn app.main:app --reload   # http://localhost:8000/docs
```

## Test API bằng Postman

Import `postman/CinemaBooking.postman_collection.json` (biến `baseUrl` mặc định `http://localhost:8000`), rồi bấm **Run** cả collection. Thư mục `11. Kết thúc phiên` đổi mật khẩu rồi đăng xuất, nên luôn để chạy cuối. Chạy bằng dòng lệnh:

```bash
npx -y newman@6 run postman/CinemaBooking.postman_collection.json --env-var baseUrl=http://localhost:8000
```

Xem kết quả dạng trang web (từng request, mã HTTP, kiểm tra đạt/trượt, body gửi/nhận; token được che):

```bash
npx -y newman@6 run postman/CinemaBooking.postman_collection.json --env-var baseUrl=http://localhost:8000 \
  -r cli,json --reporter-json-export postman/reports/ket-qua.json
python src/backend/scripts/newman_report.py postman/reports/ket-qua.json postman/reports/bao-cao-api.html
```

Newman không ghi vào tab History/Runs của ứng dụng Postman; muốn có lịch sử trong ứng dụng thì chạy bằng nút **Run** trên collection.

Chạy qua Nginx của Docker (có rate limit thật) thì dùng `make api-test`: lệnh này giãn 600 ms giữa các request để cả collection không tự chạm giới hạn 120 request/phút.

## Test

```bash
cd src/backend
pytest                                              # SQLite in-memory, không cần DB ngoài
TEST_DATABASE_URL=mysql+pymysql://cinema:cinema_dev_pw@127.0.0.1:3306/cinema_booking_test pytest
                                                    # cùng bộ test, chạy trên MySQL thật
pytest --cov=app --cov-report=term-missing          # kèm coverage
ruff check . && ruff format --check . && mypy app   # lint + type check
```

## Migration

Mỗi lần sửa model trong `src/backend/app/modules/<module>/models.py`:

```bash
cd src/backend
alembic revision --autogenerate -m "mo ta thay doi"
alembic upgrade head
```

`app/models.py` gom import mọi model cho Alembic — thêm bảng mới thì thêm import vào đó, nếu không autogenerate sẽ bỏ sót.

## Cấu trúc thư mục

```text
.
├── docker-compose.yml          # mysql, redis, api, nginx, mailhog
├── Makefile
├── .env.example                # cấu hình compose (cổng, JWT_SECRET_KEY)
├── infrastructure/nginx/       # reverse proxy
├── infrastructure/mysql/init/  # tạo DB test khi khởi tạo container MySQL
├── docs/                       # PRD, SPEC, ERD, USE_CASES, ARCHITECTURE, PLAN
└── src/
    ├── frontend/                # AngularJS 1.8, không cần bước build
    │   └── prototype/           # sơ đồ ghế demo độc lập, chưa nối API
    └── backend/
        ├── app/
        │   ├── main.py          # create_app(): middleware, router, /health, /ready
        │   ├── dependencies.py  # get_current_user, require_permission
        │   ├── core/            # config, database, security (JWT/bcrypt), exceptions,
        │   │                    # constants, permissions (vai trò → quyền), logging
        │   ├── common/          # db.py (micro ORM), mixins, enums, schemas, utils
        │   ├── middleware/      # request id, envelope lỗi, audit log, rate limit
        │   ├── integrations/    # adapter SMTP (thanh toán, PDF: sau)
        │   └── modules/         # mỗi domain: models, schemas, repository, service,
        │                        # router, permissions, exceptions
        ├── migrations/          # Alembic
        ├── scripts/             # seed.py, create_admin.py, mysql_init.sql
        └── tests/{unit,integration}/
```

## Tài liệu

| Tài liệu | Nội dung |
| --- | --- |
| [PRD](docs/PRD.md) | Phạm vi, vai trò, yêu cầu chức năng và phi chức năng, tiêu chí bàn giao |
| [SPEC](docs/SPEC.md) | Hành vi API, mã lỗi, transaction, thuật toán giữ ghế/định giá/vé QR |
| [ERD](docs/ERD.md) | Bảng, ràng buộc, module sở hữu dữ liệu |
| [USE_CASES](docs/USE_CASES.md) | Sơ đồ và đặc tả use case |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Kiến trúc C4, ADR, runtime view, rủi ro |
| [PLAN](docs/PLAN.md) | Kế hoạch theo tuần, nhật ký thực hiện |

Sơ đồ viết bằng Mermaid: xem được trên GitHub/GitLab, hoặc trong VS Code với extension *Markdown Preview Mermaid Support*.

## Trạng thái

| Task | Nội dung | Trạng thái |
|---|---|---|
| 1.1 | Đặc tả, use case, ERD, sequence diagram | Xong |
| 1.2 | Schema + migration | Xong |
| 1.3 | Auth JWT access/refresh, logout thu hồi token, quên/đặt lại mật khẩu, RBAC 3 vai trò, `row_version`, audit log + tra cứu | Xong, 41 test backend |
| 1.4 | UI: đăng nhập, đăng ký, quên/đặt lại mật khẩu, hồ sơ, đổi mật khẩu, quản lý tài khoản, layout 3 vai trò | Xong, E2E 18 bước |
| 1.5 | Tái cấu trúc backend theo modular monolith + micro ORM (`app/common/db.py`), envelope lỗi thống nhất, request id, rate limit, CI | Xong |
| — | Đổi CSDL sang MySQL 8 (ADR-008) | Xong, test trên SQLite và MySQL |
| 2.1 | API phim + thể loại: lọc, tìm kiếm, phân trang, CRUD admin | Xong (backend), 55 test, Postman |
| 2.2 | API rạp, phòng chiếu, template sơ đồ ghế | Xong (backend), 55 test, Postman |
| 2.4 | Seed dữ liệu lớn: `python scripts/seed.py --large` (> 6.000 bản ghi + ~36.000 ghế theo suất) | Xong |
| 3.1–3.3 | API suất chiếu (chặn trùng phòng + thời gian dọn), bảng giá, ngày lễ, giá chốt từng ghế | Xong (backend), 70 test, Postman 88 request |
| 4.1–4.4 | Giữ ghế 10 phút chống đặt trùng, combo, voucher, WebSocket trạng thái ghế, test 50 luồng trên MySQL | Xong (backend) → **M1**, 86 test, Postman 122 request |
| 5.1 | Thanh toán: cổng mock + VNPay sandbox, IPN có chữ ký và idempotent, xác nhận đơn + sinh vé, hoàn tiền tự động khi ghế hết hạn | Xong (backend), 102 test, Postman 150 request |
| 5.2–5.4 | Vé QR ký HMAC, PDF vé, hoá đơn, email; huỷ/hoàn theo chính sách, đổi vé, hoàn khi huỷ suất; đối soát | Xong (backend) |
| 6.1–6.4 | Bán tại quầy (tiền mặt), check-in QR, điểm thành viên, tra cứu audit | Xong (backend) |
| 7.1–7.3 | Báo cáo doanh thu (phim/suất/rạp/ngày), lấp đầy, xuất CSV/PDF; voucher | Xong (backend) → **M2**, 118 test, Postman 197 request |
