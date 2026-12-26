"""Chạy nhiều việc mạng cùng lúc bằng luồng nền (daemon): đóng app giữa chừng thì không phải chờ các việc còn lại."""
from __future__ import annotations

import queue
import threading


def pmap(fn, items, workers: int = 6):
    """Yield (mục, kết quả) theo thứ tự xong trước. Lỗi trong `fn` được ném ra ở nơi gọi.
    Bỏ vòng lặp giữa chừng (break, lỗi) thì các mục chưa bắt đầu sẽ không chạy nữa."""
    items = list(items)
    todo: queue.SimpleQueue = queue.SimpleQueue()
    done: queue.SimpleQueue = queue.SimpleQueue()
    stop = threading.Event()
    for it in items:
        todo.put(it)

    def run():
        while not stop.is_set():
            try:
                it = todo.get_nowait()
            except queue.Empty:
                return
            try:
                done.put((it, fn(it), None))
            except Exception as e:
                done.put((it, None, e))

    for _ in range(min(workers, len(items))):
        threading.Thread(target=run, daemon=True).start()
    try:
        for _ in items:
            it, res, err = done.get()
            if err is not None:
                raise err
            yield it, res
    finally:
        stop.set()
