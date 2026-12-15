"""Nơi app tìm bản cập nhật. Chỉ chứa mã app; dữ liệu người dùng nằm ở %APPDATA%\\GameVietsub."""

# Kho GitHub phát hành bản mới, dạng "chủ-sở-hữu/tên-kho". Điền khi kho đã được tạo.
UPDATE_REPO = "Bin2411/GameVietsub"

# Tên file đính kèm trong mỗi bản phát hành (do .github/workflows/release.yml tạo ra)
ASSET_WINDOWS = "GameVietsub-windows.zip"   # bản .exe đóng gói sẵn
ASSET_SOURCE = "GameVietsub-src.zip"        # bản mã nguồn (chạy bằng run.bat)
ASSET_SUMS = "SHA256SUMS.txt"
