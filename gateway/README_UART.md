# Gateway UART trên PC

Chương trình `smartroom_uart.py` đọc liên tục dữ liệu do ESP bridge gửi. PC có thể đặt trạng thái đầu ra quạt, bơm, đèn. Khi người dùng bấm nút vật lý trên ESP biên, gateway hiển thị trạng thái mới từ telemetry.

## Chạy trên Windows

Từ thư mục `gateway`, dùng Python 3.10+ và đóng Serial Monitor của bridge.

```powershell
py -m pip install -r requirements-uart.txt
py smartroom_uart.py --list
py smartroom_uart.py --port COM7
```

Thay COM7 bằng cổng của **bridge**. Gateway chủ động hỏi trạng thái bridge lúc mở cổng. Nếu board vừa reset khi mở cổng, chờ telemetry đầu tiên (khoảng 5 giây) trước khi gửi lệnh. Mỗi lệnh sau được gõ trong chương trình, rồi nhấn Enter.

| Lệnh | Kết quả mong đợi |
|---|---|
| `fan on` / `fan off` | Đặt đầu ra quạt bật / tắt |
| `pump on` / `pump off` | Đặt đầu ra bơm bật / tắt |
| `lamp on` / `lamp off` | Đặt đèn bật / tắt |
| `quit` | Đóng cổng và thoát |

Mỗi yêu cầu có ID riêng. Gateway chỉ chấp nhận ACK đúng ID, đúng thiết bị và đúng giá trị đầu ra đã yêu cầu. Trong khi chờ, telemetry vẫn được đọc. Gateway gửi lại tối đa hai lần với cùng ID và hết hạn sau 3 giây. Nếu thấy TIMEOUT, kiểm tra telemetry tiếp theo để biết trạng thái. Khi rút USB, chương trình báo lỗi và thoát; cắm lại rồi mở lại đúng cổng.

## Kiểm tra hai chiều

1. Chờ một dòng có T, RH và ba trạng thái.
2. Gõ `pump on`. Đối chiếu ACK, LCD và LED chỉ thị bơm.
3. Bấm nút bơm trên ESP biên. Quan sát LCD chuyển về 0 và PC hiện pump=OFF.
4. Bật quạt từ web của ESP biên. Kiểm tra lại dòng telemetry trên PC.
5. Tắt nguồn ESP biên nhưng giữ bridge kết nối, rồi gửi `lamp on`. Kết quả mong đợi là TIMEOUT.

**Ghi chú CoreIoT:** Ở giai đoạn tích hợp cloud, gateway có thể chuyển telemetry thành MQTT và chuyển RPC dashboard thành cùng lệnh setActuator. Phiên bản này chạy cục bộ qua Serial.
