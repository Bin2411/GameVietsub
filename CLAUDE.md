# GameVietsub – hướng dẫn cho AI

Ứng dụng Việt hóa game Steam (Python 3.14, PySide6, anthropic SDK, UnityPy). Trả lời người dùng bằng tiếng Việt.

**Trước khi sửa phần quét / dịch / ghi bản dịch, đọc [docs/QUY_TRINH_DICH_GAME.md](docs/QUY_TRINH_DICH_GAME.md)**:
quy tắc bắt buộc, sơ đồ quy trình, bản đồ mã nguồn, cách thêm định dạng game mới, các mức kiểm chứng và bảng trạng
thái từng engine. Thay đổi quy trình thì cập nhật luôn tài liệu đó.

Tóm tắt quy tắc quan trọng nhất:
- Không sửa file game thật khi thử nghiệm; luôn sao lưu trước khi ghi; ưu tiên gói/mod riêng.
- Không gọi API trả tiền khi chưa hiện ước tính và chưa được đồng ý; thử nghiệm dùng bản dịch giả ("Việt " + câu gốc).
- Không đọc / commit `.env` hay khóa API. Test không gọi mạng.
- Không động vào mod Việt hóa người dùng đã cài.
- Chỉ push lên GitHub khi người dùng nói "Đẩy lên GitHub".

Chạy test:
```
QT_QPA_PLATFORM=offscreen .venv/Scripts/python -m pytest -q -p no:cacheprovider
```
