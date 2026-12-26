"""Nén / giải nén zstd: có sẵn trong Python 3.14 trở lên, bản cũ hơn dùng gói backports.zstd (cùng cách gọi)."""
try:
    from compression import zstd
except ImportError:
    from backports import zstd

__all__ = ["zstd"]
