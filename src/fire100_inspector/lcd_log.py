"""Opt-in summaries of completed LCD operations. No HID access or raw payloads."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic


class LcdLog:
    """One writer at a time. Keep up to 50 operations, newest first."""

    def __init__(self, path: Path):
        self.path = path
        self.enabled = False
        self.failed = False
        self._lock = Lock()

    def _read(self):
        try:
            with self.path.open("rb") as stream:
                return stream.read(128 * 1024).decode("utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def read_text(self):
        with self._lock:
            try:
                return self._read()
            except OSError:
                self.failed = True
                return ""

    def clear(self):
        with self._lock:
            try:
                self.path.unlink(missing_ok=True)
                self.failed = False
                return True
            except OSError:
                self.failed = True
                return False

    def _save(self, record):
        with self._lock:
            tmp = None
            try:
                old = self._read().strip().split("\n\n")[:49]
                data = "\n\n".join([record, *old]).rstrip() + "\n"
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                    tmp = Path(stream.name)
                    stream.write(data.encode("utf-8"))
                os.replace(tmp, self.path)
                self.failed = False
            except OSError:
                self.failed = True
                if tmp is not None:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass

    def trace(self, *, clock: bool, style: str = ""):
        return _Trace(self, clock, style) if self.enabled else None


class _Trace:
    def __init__(self, log, clock, style):
        self.log = log
        self.title = "USB 校时" if clock else "USB 图片传输"
        self.lines = []
        self.stage = "检查 USB 接口"
        if clock:
            name = {"song": "宋体", "modern": "现代", "digital": "数码"}.get(
                style, "本机字体"
            )
            self.lines.append(f"电脑预览选用{name}。校时仅发送日期和时间，不传字体。")

    def __enter__(self):
        self.when = datetime.now().isoformat(sep=" ", timespec="seconds")
        self.start = monotonic()
        return self

    def command(self, command):
        self.stage = {
            0x18: "准备 04 18",
            0x28: "校时 04 28",
            0x72: "上传 04 72",
            0x02: "提交 04 02",
            None: "时间数据",
        }[command]
        self.sent = monotonic()

    def response(self, reply, *, valid, echo=False):
        ms = (monotonic() - self.sent) * 1000
        if echo:
            status = "完整回显" if valid else "回显不符"
        else:
            ack = f"{reply[4]:02X}" if len(reply) > 4 else "缺失"
            status = f"确认位 {ack}" + ("" if valid else "，校验失败")
        self.lines.append(f"{self.stage} · {len(reply)} B · {status} · {ms:.1f} ms")

    def begin_image(self, frames, total):
        self.lines.append(f"RGB565 · {frames} 帧 · {total} 包")
        self.transfer = monotonic()

    def progress(self, done, total):
        if done in (1, total) or done % 500 == 0:
            self.lines.append(
                f"图像回应 {done}/{total} 包 · 累计 {monotonic() - self.transfer:.2f} 秒"
            )

    def __exit__(self, exc_type, exc, tb):
        status = "已确认" if exc is None else "失败"
        if exc is not None:
            reason = exc.__cause__ or exc
            kind = "超时" if isinstance(reason, TimeoutError) else "未完成"
            code = getattr(reason, "winerror", None) or getattr(reason, "errno", None)
            detail = f" · 系统错误 {code}" if type(code) is int else ""
            self.lines.append(f"{self.stage} · {kind}{detail}")
        elapsed = (monotonic() - self.start) * 1000
        header = f"{self.when}   {self.title} · {status} · {elapsed:.0f} ms"
        self.log._save("\n".join([header, *self.lines]))
