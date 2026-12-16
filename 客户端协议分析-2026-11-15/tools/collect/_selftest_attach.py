"""自检：Frida 能否在本机附加到同用户进程。

用法：python _selftest_attach.py <pid>
"""

import sys
import time

import frida


def main():
    pid = int(sys.argv[1])
    device = frida.get_local_device()
    try:
        session = device.attach(pid)
    except Exception as e:  # noqa: BLE001
        print("attach FAILED: %s: %s" % (type(e).__name__, e))
        return 1
    got = []

    def on_msg(m, data):
        got.append(m)

    try:
        script = session.create_script("send({sum: 1+1, arch: Process.arch, "
                                       "modules: Process.enumerateModules().length});")
        script.on("message", on_msg)
        script.load()
        time.sleep(1.0)
    finally:
        try:
            session.detach()
        except Exception:  # noqa: BLE001
            pass
    print("attach+eval OK:", got)
    return 0


if __name__ == "__main__":
    sys.exit(main())
