# Smart Room — hai ESP32-S3 và gateway PC

ESP biên đọc DHT20, điều khiển GPIO, LCD 16×2, hai nút nhấn và webserver. Bridge chuyển tiếp JSON hai chiều giữa ESP-NOW và Serial. Gateway PC nhận số đo và gửi lệnh bật/tắt. Các thiết bị dùng chung cấu hình trong `common/settings.h`.

1. [ESP biên: đấu nối, nạp và thử web](yolouno/README.md)
2. [ESP bridge: chọn USB, nạp và ghép MAC](esp32_bridge/README.md)
3. [Gateway Python: chạy và thử lệnh từ PC](../gateway/README_UART.md)


