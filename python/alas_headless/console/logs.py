"""Read only the selected profile's native ALAS log, never the shared debug log."""

import os
import re
from datetime import date

from .files import Bundle

RECORD = re.compile(
    r"^\d{4}-(\d\d-\d\d \d\d:\d\d:\d\d)(?:\.\d+)?\s*\|\s*"
    r"(INFO|WARNING|WARN|ERROR|CRITICAL|DEBUG)\s*\|\s*(.*)"
)
# Rich tracebacks, wrapped data dumps and config updates are not suitable for a console.
PRIVATE = re.compile(
    r"token|authorization|bearer|password|secret|credential|onepush|cookie|proxy|login|"
    r"account|nickname|username|user[_ ]?id|player[_ ]?name|\buid\b|账号|密码|昵称|指挥官|"
    r"serial|adb|server|emulator|save config|(?:[A-Za-z]:[\\/])|https?://|@|"
    r"\b\d{5,}\b|\d+\.\d+\.\d+\.\d+|[A-Za-z0-9_-]{32,}",
    re.IGNORECASE,
)
CHUNK = 32 << 10


class LogTail:
    def __init__(self):
        self.path = None
        self.identity = None
        self.offset = 0
        self.pending = b""
        self.sequence = 0

    def read(self, bundle: Bundle):
        directory = bundle.root / "log"
        path = directory / f"{date.today().isoformat()}_{bundle.name}.txt"
        if not path.is_file():
            if self.path and self.path.is_file():
                path = self.path
            else:
                matches = directory.glob("????-??-??_" + bundle.name + ".txt")
                path = max(matches, default=None)
        if not path or path.resolve() != path:
            return []
        with path.open("rb") as source:
            stat = os.fstat(source.fileno())
            if path != self.path or self.identity != stat.st_ino or stat.st_size < self.offset:
                self.path, self.identity = path, stat.st_ino
                self.offset, self.pending = 0, b""
            if stat.st_size - self.offset > CHUNK:
                self.offset, self.pending = stat.st_size - CHUNK, b""
            source.seek(self.offset)
            data = self.pending + source.read(CHUNK)
            self.offset = source.tell()
        lines = data.split(b"\n")
        self.pending = lines.pop()[-CHUNK:]
        entries = []
        for raw in lines:
            match = RECORD.fullmatch(raw.decode("utf-8", errors="replace").rstrip())
            if not match:
                continue
            clock, level, message = match.groups()
            if PRIVATE.search(message) or not message.isprintable():
                continue
            self.sequence += 1
            entries.append({"id": self.sequence, "level": level, "text": f"{clock}  {message[:400]}"})
        return entries[-100:]
