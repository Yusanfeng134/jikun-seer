"""Ed25519 密钥对生成（仅在开发者机器运行，私钥绝不随包分发）。

输出：
    E:\\seer研究室\\keys\\license_private.key  （私钥，发卡用）
    tools\\collect\\license_pub.key             （公钥，打进客户端）
"""

import os
import sys

from nacl.signing import SigningKey

OUT_PRIV = r"E:\seer研究室\keys\license_private.key"
OUT_PUB = r"E:\seer研究室\客户端协议分析-2026-11-15\tools\collect\license_pub.key"


def main(force=False):
    if os.path.exists(OUT_PRIV) and not force:
        print("私钥已存在，跳过（如需重建加 --force）")
        return 0
    sk = SigningKey.generate()
    vk = sk.verify_key
    os.makedirs(os.path.dirname(OUT_PRIV), exist_ok=True)
    os.makedirs(os.path.dirname(OUT_PUB), exist_ok=True)
    with open(OUT_PRIV, "wb") as fh:
        fh.write(bytes(sk))
    with open(OUT_PUB, "wb") as fh:
        fh.write(bytes(vk))
    # 同时放一份到 data/runtime 供打包后用
    print("私钥:", OUT_PRIV)
    print("公钥:", OUT_PUB)
    print("公钥(hex):", bytes(vk).hex())
    return 0


if __name__ == "__main__":
    sys.exit(main("--force" in sys.argv))
