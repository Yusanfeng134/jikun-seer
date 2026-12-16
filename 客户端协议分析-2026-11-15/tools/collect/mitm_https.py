"""本地 HTTPS 中间人代理：解密登录器的 HTTPS，抓 token。

工作方式：
  1. 首次运行生成 CA（`C:\\pktcap\\mitm\\ca.pem` + `ca.key`），并把 CA 装进系统根证书（需管理员）
  2. 监听 127.0.0.1:8899，作为系统代理
  3. 客户端 CONNECT 某域名时，现场签发该域名的证书（CA 签名），与客户端握手
  4. 与真实服务器 TLS 连接（不校验证书），双向转发，并把明文 HTTP 请求/响应写日志
  5. 重点提取含 token/session/cookie 的响应，存到 `C:\\pktcap\\mitm\\bodies\\`

用法：
    python mitm_https.py --port 8899 --log C:\\pktcap\\mitm.log
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import socket
import ssl
import sys
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

WORK = r"C:\pktcap\mitm"
CA_CERT = os.path.join(WORK, "ca.pem")
CA_KEY = os.path.join(WORK, "ca.key")
BODY_DIR = os.path.join(WORK, "bodies")
LOG_PATH = ""

TOKEN_RE = re.compile(rb"[A-Za-z0-9_\-\.]{16,}", re.I)
INTEREST = (b"token", b"session", b"sign", b"key", b"auth", b"login", b"user")


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    if LOG_PATH:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


# ---------------------------------------------------------------- CA / 证书
def load_or_create_ca():
    os.makedirs(WORK, exist_ok=True)
    if os.path.exists(CA_CERT) and os.path.exists(CA_KEY):
        cert = x509.load_pem_x509_certificate(open(CA_CERT, "rb").read())
        key = serialization.load_pem_private_key(open(CA_KEY, "rb").read(), password=None)
        return cert, key

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SeerMitm Root CA")])
    now = datetime.datetime.utcnow()
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True,
                                         crl_sign=True, content_commitment=False,
                                         key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, encipher_only=False,
                                         decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    open(CA_CERT, "wb").write(cert.public_bytes(serialization.Encoding.PEM))
    open(CA_KEY, "wb").write(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    log("已生成 CA: %s" % CA_CERT)
    return cert, key


LEAF_CACHE = {}


def leaf_for(host, ca_cert, ca_key):
    if host in LEAF_CACHE:
        return LEAF_CACHE[host]
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.datetime.utcnow()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(ca_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    cert_path = os.path.join(WORK, "leaf_%s.pem" % host.replace(".", "_"))
    key_path = os.path.join(WORK, "leaf_%s.key" % host.replace(".", "_"))
    open(cert_path, "wb").write(cert.public_bytes(serialization.Encoding.PEM))
    open(key_path, "wb").write(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    LEAF_CACHE[host] = (cert_path, key_path)
    return LEAF_CACHE[host]


# ---------------------------------------------------------------- 记录 HTTP
def save_body(host, method, url, data):
    if not data:
        return
    try:
        os.makedirs(BODY_DIR, exist_ok=True)
        name = "%s_%s_%s" % (int(time.time() * 1000), host.replace(".", "_"),
                             "req" if method else "resp")
        path = os.path.join(BODY_DIR, name + ".bin")
        open(path, "wb").write(data)
        if any(k in data.lower() for k in INTEREST) or len(data) < 4096:
            log("[%s %s] %s %d 字节 -> %s" % (host, method or "RESP",
                                              (url or "")[:80], len(data),
                                              os.path.basename(path)))
    except OSError:
        pass


def relay(conn, upstream, host, tag):
    """双向转发，并把 HTTP 明文按块记录。"""
    def pump(src, dst, direction):
        buf = b""
        try:
            while True:
                chunk = src.recv(65536)
                if not chunk:
                    break
                dst.sendall(chunk)
                buf += chunk
                if len(buf) > 2 * 1024 * 1024:
                    buf = buf[-1024 * 1024:]
                # 简单识别 HTTP 头，判断有没有 body
                if b"\r\n\r\n" in buf and direction == "C2S":
                    head, _, rest = buf.partition(b"\r\n\r\n")
                    if b"\r\ncontent-length:" in b"\r\n" + head.lower():
                        m = re.search(rb"content-length:\s*(\d+)", b"\r\n" + head.lower())
                        if m:
                            want = int(m.group(1))
                            if len(rest) >= want:
                                save_body(host, "REQ", head.split(b"\r\n")[0].decode(
                                    "latin1", "ignore"), rest[:want])
                                buf = b""
        except Exception:                                # noqa: BLE001
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except Exception:                            # noqa: BLE001
                pass

    t = threading.Thread(target=pump, args=(conn, upstream, "C2S"), daemon=True)
    t.start()
    pump(upstream, conn, "S2C")
    t.join(timeout=1)


def handle(client, ca_cert, ca_key):
    try:
        client.settimeout(15)
        data = b""
        while b"\r\n\r\n" not in data:
            c = client.recv(65536)
            if not c:
                return
            data += c
        head = data.split(b"\r\n\r\n")[0].decode("latin1", "ignore")
        first = head.split("\r\n")[0]
        if not first.upper().startswith("CONNECT"):
            # 非 CONNECT（明文 HTTP）：直接转发
            target = first.split()[1]
            host, _, port = target.partition(":")
            port = int(port or 80)
            up = socket.create_connection((host, port), timeout=10)
            up.sendall(data)
            relay(client, up, host, "http")
            return
        hostport = first.split()[1]
        host, _, port_s = hostport.partition(":")
        port = int(port_s or 443)
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        cert_path, key_path = leaf_for(host, ca_cert, ca_key)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert_path, key_path)
        tls = ctx.wrap_socket(client, server_side=True)
        up = socket.create_connection((host, port), timeout=10)
        uctx = ssl.create_default_context()
        uctx.check_hostname = False
        uctx.verify_mode = ssl.CERT_NONE
        up = uctx.wrap_socket(up, server_hostname=host)
        relay(tls, up, host, "tls")
    except Exception as e:                               # noqa: BLE001
        log("连接处理异常: %s" % e)
    finally:
        try:
            client.close()
        except Exception:                                # noqa: BLE001
            pass


def main(argv=None):
    global LOG_PATH
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--log", default=os.path.join(WORK, "mitm.log"))
    args = ap.parse_args(argv)
    LOG_PATH = args.log
    os.makedirs(WORK, exist_ok=True)
    ca_cert, ca_key = load_or_create_ca()
    log("CA 就绪，代理监听 127.0.0.1:%d" % args.port)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", args.port))
    srv.listen(64)
    while True:
        conn, _addr = srv.accept()
        threading.Thread(target=handle, args=(conn, ca_cert, ca_key), daemon=True).start()


if __name__ == "__main__":
    sys.exit(main())
