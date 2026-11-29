# ESP biên • YoloUNO ESP32-S3

Board này sở hữu trạng thái đèn, quạt và bơm. Nút nhấn, trang web và lệnh từ gateway đều tác động đến cùng ba đầu ra. Khi trạng thái thay đổi, board cập nhật LCD và gửi telemetry ngay. Ngoài ra board đọc DHT20 và phát telemetry khoảng 5 giây/lần.

## Cấu hình phần cứng

| Chức năng | Giá trị mặc định trong `../common/settings.h` |
|---|---|
| DHT20 và LCD I²C 16×2 | SDA GPIO11, SCL GPIO12. LCD dùng địa chỉ 7 bit `0x21` (33) theo lab. Sửa `lcdAddress` nếu module thực tế dùng địa chỉ khác. |
| Nút quạt / bơm | GPIO4 / GPIO5, chế độ `INPUT_PULLUP`, nhấn nối xuống GND. Một lần nhấn ổn định ít nhất 35 ms đổi trạng thái một lần. |
| Quạt / bơm | GPIO6 / GPIO7, mức HIGH biểu diễn bật. Có thể demo bằng hai LED ngoài có điện trở. Đây là tín hiệu điều khiển logic. |
| Đèn | LED GPIO48 như bài lab. Điều khiển từ web hoặc gateway. |

GPIO4–7 là cấu hình đề xuất, cần khớp với dây trên bộ kit. Để kiểm tra logic mà chưa gắn tải, dùng LED chỉ thị. Các trạng thái trên LCD và ACK biểu thị lệnh GPIO đã áp dụng. Firmware chưa đo phản hồi cơ khí của bơm hay quạt.

## Build, ghép cặp và nạp

Giữ thư mục `common` ngang hàng với hai thư mục firmware. Mở terminal PlatformIO trong `firmware/yolouno`.

```powershell
pio run -e yolo_uno
pio run -e yolo_uno -t upload --upload-port COM5
pio device monitor -p COM5 -b 115200
```

1. Thay COM5 bằng cổng của **ESP biên**. Có thể nạp lần đầu khi MAC đang để trống.
2. Gửi một ký tự và Enter qua monitor. Board trả về STA MAC, mật khẩu Wi-Fi của phiên hiện tại và IP web.
3. Ghi MAC này vào `nodeMac`. Lấy STA MAC của bridge theo README bridge, điền vào `bridgeMac`. Ví dụ cú pháp sáu byte là `{0x02,0x00,0x00,0x00,0x00,0x01}`. Nạp lại cả hai board sau khi sửa. Hai board dùng cùng channel (mặc định 6).

## Kiểm tra độc lập

- Dòng đầu LCD hiển thị nhiệt độ và độ ẩm. Dòng dưới hiển thị trạng thái quạt, bơm và đèn bằng 1 hoặc 0. Nếu đọc DHT20 lỗi, LCD hiện dấu gạch và telemetry mang giá trị null. Nếu LCD không trả lời tại địa chỉ cấu hình khi khởi động, web và ESP-NOW vẫn hoạt động; kiểm tra lại địa chỉ rồi reset.
- Kết nối điện thoại vào Wi-Fi **SmartRoom-YoloUNO**. Dùng mật khẩu và IP in qua Serial của ESP biên. Mật khẩu đổi sau reset. Trang web cập nhật khoảng 2 giây/lần.
- Bật bơm trên web, kiểm tra LCD và LED đầu ra. Nhấn nút bơm để tắt, kiểm tra lại trên web. Thử cả khi gateway chưa chạy.
- Khi đã ghép bridge, chạy gateway và gửi `lamp on`. LED GPIO48 sáng và PC nhận ACK cùng trạng thái cả ba đầu ra.

## Nguồn tham khảo

Board definition lấy từ dự án YoloUNO của nhóm. Cấu hình I²C và driver LCD trong `lib/LCD` kế thừa từ lab `YoloUNO_PlatformIO-main`. Web dùng Arduino WebServer như lab `WebServer`.
