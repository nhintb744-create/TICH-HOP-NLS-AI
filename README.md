# Tích hợp Năng lực số (NLS) & AI vào giáo án Tin học

Web app cho phép giáo viên upload file giáo án Word (.docx), tự động chèn
mục tiêu, mã năng lực số/AI và nội dung tích hợp vào đúng hoạt động phù hợp.

## Chạy thử trên máy cá nhân

```bash
pip install -r requirements.txt
python app.py
```
Mở trình duyệt tại http://localhost:5000

## Đưa lên mạng (deploy) — cách đơn giản nhất: Render.com (miễn phí)

1. Tạo tài khoản tại https://render.com (đăng nhập bằng GitHub)
2. Đưa toàn bộ thư mục này lên một GitHub repository
3. Trên Render: New → Web Service → chọn repo vừa tạo
4. Build Command: `pip install -r requirements.txt`
5. Start Command: `gunicorn app:app`
6. Bấm Deploy — sau vài phút sẽ có link dạng `https://ten-app.onrender.com`
   để chia sẻ cho các giáo viên khác dùng qua trình duyệt.

Các lựa chọn hosting miễn phí/giá rẻ tương tự: Railway.app, PythonAnywhere,
Fly.io — cách làm tương tự (cùng cần requirements.txt + Procfile/Start Command).

## Cấu trúc thư mục

```
app.py              - Flask app (giao diện + route xử lý)
pipeline.py          - Toàn bộ logic tích hợp NLS/AI (lõi xử lý .docx)
templates/           - Giao diện HTML (trang upload + trang kết quả)
data/khoi6.json ...  - Dữ liệu tham chiếu (mã NLS/AI, mô tả, hoạt động) từng khối
uploads/             - Thư mục tạm chứa file người dùng upload (tự xoá sau xử lý)
outputs/             - Thư mục chứa file kết quả để tải về
```

## Thêm khối mới (ví dụ khối 10, 11, 12)

1. Tạo file `data/khoiN.json` theo đúng cấu trúc các file khoi6.json…khoi9.json
   (mỗi bài có: ma_nls, mo_ta_nls, ma_ai, mo_ta_ai, muc_tieu_chung,
   nls_hoat_dong, ai_hoat_dong)
2. Thêm "N" vào danh sách `AVAILABLE_KHOI` trong `app.py`

## Giới hạn cần biết

- Hệ thống dò các mốc chuẩn trong giáo án: "BÀI n", "Hoạt động n:", "Phẩm chất",
  "Bước 2"/"Thực hiện nhiệm vụ", "Mục tiêu", "Nội dung". Giáo án dùng từ ngữ
  khác có thể không chèn được đầy đủ ở một số bài — nên kiểm tra lại kết quả.
- Việc chọn hoạt động phù hợp dựa trên so khớp từ khóa đơn giản, không phải
  hiểu ngữ nghĩa sâu — nên rà soát trước khi dùng chính thức.
- File PDF không được hỗ trợ trực tiếp — cần file Word (.docx) gốc.
