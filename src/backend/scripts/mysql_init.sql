-- Tạo database và tài khoản MySQL cho môi trường dev (chạy một lần, bằng tài khoản root).
--
--   MySQL Workbench: File > Open SQL Script... > chọn file này > bấm biểu tượng tia sét (Execute).
--   Dòng lệnh:       mysql -u root -p < src/backend/scripts/mysql_init.sql
--
-- Sau đó đặt trong src/backend/.env:
--   DATABASE_URL=mysql+pymysql://cinema:cinema_dev_pw@127.0.0.1:3306/cinema_booking?charset=utf8mb4
-- Mật khẩu này chỉ dùng cho máy dev.

CREATE DATABASE IF NOT EXISTS cinema_booking
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

-- Database riêng cho bộ test (bị xoá sạch dữ liệu sau mỗi test).
CREATE DATABASE IF NOT EXISTS cinema_booking_test
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

DROP USER IF EXISTS 'cinema'@'localhost';
CREATE USER 'cinema'@'localhost' IDENTIFIED BY 'cinema_dev_pw';
GRANT ALL PRIVILEGES ON cinema_booking.* TO 'cinema'@'localhost';
GRANT ALL PRIVILEGES ON cinema_booking_test.* TO 'cinema'@'localhost';
FLUSH PRIVILEGES;

-- Kiểm tra: phải thấy một dòng cinema | localhost
SELECT user, host FROM mysql.user WHERE user = 'cinema';
