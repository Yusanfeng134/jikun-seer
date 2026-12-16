"""轮询等待客户端进程出现（供编排用）。"""

import sys
import time

import frida

TARGETS = ["seer.exe", "\u91cd\u805a\u8131\u673a\u5dc5\u5cf0\u30102.9.1\u3011.exe"]


def main():
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    device = frida.get_local_device()
    deadline = time.time() + seconds
    last = []
    while time.time() < deadline:
        procs = [(p.pid, p.name) for p in device.enumerate_processes()]
        last = [x for x in procs if x[1].lower().startswith("seer")
                or "\u91cd\u805a" in x[1]]
        game = [x for x in last if "launcher" not in x[1].lower()]
        if game:
            print("FOUND", game)
            return 0
        time.sleep(1.0)
    print("NOTFOUND", last)
    return 1


if __name__ == "__main__":
    sys.exit(main())
