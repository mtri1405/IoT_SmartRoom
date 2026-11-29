# ESP32-S3 bridge • ESP-NOW ↔ Serial

Bridge nhận telemetry và ACK từ ESP biên rồi ghi ra cổng Serial cho PC. Theo chiều ngược lại, bridge đọc lệnh JSON từ PC, kiểm tra phiên bản, loại bản tin và device_id, sau đó gửi lệnh qua ESP-NOW. ESP biên phát ACK sau khi áp dụng lệnh.

## Chọn cổng USB và build

Hai cấu hình mặc định cùng dùng board definition YoloUNO ESP32-S3. Nếu bridge là kit ESP32-S3 khác, chọn board definition tương ứng bộ nhớ và phần cứng của kit trong `platformio.ini`.

| Cổng nối với PC | PlatformIO environment |
|---|---|
| USB native của ESP32-S3, Serial qua USB CDC | `bridge_s3` |
| Cổng USB–UART của kit nối UART0 | `bridge_s3_uart0` |

Mở terminal PlatformIO trong `firmware/esp32_bridge`. Thay COM7 và environment theo board thực tế.

```powershell
pio run -e bridge_s3
pio run -e bridge_s3 -t upload --upload-port COM7
pio device monitor -p COM7 -b 115200
```

1. Nạp lần đầu rồi gửi một dòng **chỉ chứa LF** để lấy event và STA MAC. Hoặc mở monitor trước rồi reset board. `peer_setup_failed` khi MAC chưa cấu hình là trạng thái dự kiến.
2. Sửa `../common/settings.h`: `bridgeMac` là STA MAC của bridge, `nodeMac` là STA MAC in từ ESP biên. Đặt cùng channel và nạp lại cả hai board.
3. Kiểm tra event `bridge_ready` rồi chờ telemetry từ ESP biên. Event ready xác nhận bộ thu phát đã khởi tạo. Một bản tin telemetry mới xác nhận được đường truyền từ biên.
4. Gửi ví dụ dưới đây, kết thúc bằng LF hoặc CRLF. Kiểm tra ACK có cùng request_id và `state.pump=true`. Sau đó **đóng monitor** trước khi chạy gateway Python để nhả cổng COM.

```json
{"v":1,"type":"rpc","device_id":"room-01","request_id":"demo-1","method":"setActuator","params":{"target":"pump","value":true}}
```

## Giao thức và xử lý lỗi

UART dùng 115200, 8N1, mỗi dòng tối đa 240 byte JSON. ESP-NOW mang cùng JSON, bỏ ký tự kết thúc dòng. Đích điều khiển gồm `fan`, `pump` và `lamp`. Giá trị `value` là boolean. Sau khi bấm nút trên ESP biên, PC cũng nhận telemetry chứa cả ba trạng thái.

Bridge báo `line_too_long`, `line_timeout` hoặc `invalid_rpc` khi đầu vào Serial sai. Với `send_failed`, kiểm tra MAC và cấu hình ESP-NOW. Nếu có `bridge_ready` nhưng thiếu telemetry/ACK, kiểm tra nguồn ESP biên, MAC **STA** của cả hai board và channel. Khi ESP biên mất nguồn, gateway phải báo timeout.
