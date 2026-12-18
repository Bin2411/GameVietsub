"""Chế độ bảo vệ máy khi dịch bằng AI chạy trên máy (Ollama).

- Nghỉ vài giây giữa các lô cho card đồ họa nguội bớt.
- Đọc nhiệt độ GPU (nvidia-smi, có sẵn trong driver NVIDIA): vượt ngưỡng thì tạm dừng tới khi nguội xuống mức an
  toàn rồi dịch tiếp. Máy không có nvidia-smi (card AMD/Intel) thì bỏ qua bước này, vẫn nghỉ giữa các lô.
- Giới hạn thời gian mỗi buổi dịch: hết giờ thì dừng, phần đã dịch được lưu, lần sau chạy tiếp từ chỗ đó.
"""
from __future__ import annotations

import subprocess
import sys
import time


def gpu_temp() -> int | None:
    """Nhiệt độ GPU NVIDIA nóng nhất (°C); None nếu không đọc được."""
    try:
        flags = 0x08000000 if sys.platform == "win32" else 0          # CREATE_NO_WINDOW: không hiện cửa sổ lệnh
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5, creationflags=flags)
        temps = []
        for x in out.stdout.split():                                 # driver mới trả số thập phân, vd. "37.58"
            try:
                temps.append(round(float(x.strip().strip(","))))
            except ValueError:
                continue
        return max(temps) if temps else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


class GpuGuard:
    def __init__(self, settings, log=print, cancelled=lambda: False, read_temp=gpu_temp, sleep=time.sleep,
                 clock=time.monotonic):
        self.s = settings
        self.log = log
        self.cancelled = cancelled
        self.read_temp = read_temp
        self.sleep = sleep
        self.clock = clock
        self.start = clock()
        self.first = True
        self.cool_waits = 0
        self.no_sensor = False

    def _wait(self, seconds: float) -> None:
        end = self.clock() + seconds
        while self.clock() < end and not self.cancelled():
            self.sleep(min(1.0, max(0.0, end - self.clock())))

    def session_over(self) -> bool:
        mins = getattr(self.s, "protect_session_min", 0) or 0
        return mins > 0 and self.clock() - self.start >= mins * 60

    def before_batch(self) -> bool:
        """Gọi trước mỗi lô. False = dừng buổi dịch (hết giờ hoặc người dùng hủy)."""
        if not getattr(self.s, "protect_enabled", True):
            return True
        if self.session_over():
            self.log(f"Bảo vệ máy: đã dịch {self.s.protect_session_min} phút, dừng buổi này cho máy nghỉ. "
                     "Phần đã dịch được lưu; bấm dịch lại để chạy tiếp.")
            return False
        if not self.first:
            self._wait(getattr(self.s, "protect_pause_s", 3) or 0)
        self.first = False
        if self.no_sensor:
            return not self.cancelled()
        hot, cool = self.s.protect_max_temp, self.s.protect_resume_temp
        t = self.read_temp()
        if t is None:
            self.no_sensor = True
            self.log("Bảo vệ máy: không đọc được nhiệt độ GPU (không có nvidia-smi), chỉ nghỉ giữa các lô.")
            return not self.cancelled()
        if t >= hot:
            self.cool_waits += 1
            self.log(f"Bảo vệ máy: GPU {t}°C (ngưỡng {hot}°C), tạm dừng cho nguội xuống {cool}°C...")
            while t is not None and t > cool and not self.cancelled():
                if self.session_over():
                    return False
                self._wait(10)
                t = self.read_temp()
            if not self.cancelled():
                self.log(f"Bảo vệ máy: GPU còn {t}°C, dịch tiếp.")
        return not self.cancelled()
