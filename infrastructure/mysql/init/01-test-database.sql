-- Chạy một lần khi container MySQL khởi tạo volume mới (docker-entrypoint-initdb.d).
-- Database `cinema_booking` và user `cinema` do biến MYSQL_DATABASE/MYSQL_USER của compose tạo;
-- file này thêm database riêng cho bộ test (`make test-mysql`).
CREATE DATABASE IF NOT EXISTS cinema_booking_test
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
GRANT ALL PRIVILEGES ON cinema_booking_test.* TO 'cinema'@'%';
FLUSH PRIVILEGES;
