import mmap
import os
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIRECTORY = ROOT / "loops"
RUNTIME = Path(os.environ["XDG_RUNTIME_DIR"]) / "pig-loop-banks"
COUNT, RATE = 10, 48000
FRAMES = RATE * 30
HEADER = struct.Struct("<13I")
WORD = struct.Struct("<I")
TUNER_HEAD = HEADER.size + COUNT * FRAMES * WORD.size
TUNER_FRAMES = 2048
SIZE = TUNER_HEAD + WORD.size + TUNER_FRAMES * WORD.size
NO_BANK = 0xFFFFFFFF


def offset(bank):
    return HEADER.size + bank * FRAMES * WORD.size


def bank_path(bank):
    return DIRECTORY / f"bank-{bank + 1:02}.f32"


def write_file(path, data):
    temporary = path.with_suffix(".tmp")
    with temporary.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def initialize():
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    temporary = RUNTIME.with_suffix(".tmp")
    lengths = [0] * COUNT
    with temporary.open("w+b") as runtime:
        os.fchmod(runtime.fileno(), 0o600)
        runtime.truncate(SIZE)
        for index in range(COUNT):
            path = bank_path(index)
            if not path.exists():
                continue
            samples = path.read_bytes()
            if len(samples) % WORD.size or len(samples) > FRAMES * WORD.size:
                raise ValueError(f"Invalid loop data in bank {index + 1}.")
            lengths[index] = len(samples) // WORD.size
            runtime.seek(offset(index))
            runtime.write(samples)
        runtime.seek(0)
        runtime.write(HEADER.pack(*lengths, NO_BANK, 0, 0))
    temporary.replace(RUNTIME)


class LoopStore:
    def __init__(self):
        self.stream = None
        self.memory = None
        self.inode = None

    def open(self):
        inode = RUNTIME.stat().st_ino
        if self.inode != inode:
            if self.memory:
                self.memory.close()
                self.stream.close()
            self.stream = RUNTIME.open("r+b")
            self.memory = mmap.mmap(self.stream.fileno(), SIZE)
            self.inode = inode
        return self.memory

    def metadata(self):
        return HEADER.unpack_from(self.open())

    def lengths(self):
        return list(self.metadata()[:COUNT])

    @staticmethod
    def selected():
        try:
            index = int((DIRECTORY / "selected").read_text())
            if 0 <= index < COUNT:
                return index
        except (OSError, ValueError):
            pass
        return 0

    @staticmethod
    def select(index):
        write_file(DIRECTORY / "selected", str(index).encode())

    def prepare(self, index):
        if self.lengths()[index] == 0:
            start = offset(index)
            self.open()[start:start + FRAMES * WORD.size] = bytes(FRAMES * WORD.size)

    def wait(self, index, mode):
        for _ in range(32):
            if self.metadata()[COUNT:COUNT + 2] == (index, mode):
                return
            time.sleep(0.025)
        raise RuntimeError("The looper is waiting for an active Scarlett connection.")

    def save(self, index):
        length = self.lengths()[index]
        if not 0 <= length <= FRAMES:
            raise RuntimeError("The looper returned an invalid loop length.")
        start = offset(index)
        write_file(bank_path(index), self.open()[start:start + length * WORD.size])

    def feedback(self):
        return self.metadata()[COUNT:]

    def tuning_audio(self, count=1024):
        memory = self.open()
        head = WORD.unpack_from(memory, TUNER_HEAD)[0]
        if head < count:
            return ()
        start = (head - count) % TUNER_FRAMES
        available = min(count, TUNER_FRAMES - start)
        base = TUNER_HEAD + WORD.size
        values = struct.unpack_from(f"<{available}f", memory, base + WORD.size * start)
        if available < count:
            values += struct.unpack_from(f"<{count - available}f", memory, base)
        later = WORD.unpack_from(memory, TUNER_HEAD)[0]
        return values if head <= later <= head + TUNER_FRAMES - count else ()


if __name__ == "__main__" and sys.argv[1:] == ["prepare"]:
    initialize()
