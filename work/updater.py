# -*- coding: utf-8 -*-
"""自动更新：检查版本 / 下载更新包 / 启动替换脚本。

用法（调试）：
  python updater.py --check [URL]
  python updater.py --apply <zip> <install_dir> <exe_name> <pid>
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
import sys
import time
import urllib.request

WORK = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WORK)
import client_paths as CP  # noqa: E402

DEFAULT_URL = os.environ.get("FLASH_UPDATE_URL", "")


LANZOU_HOSTS = ("lanzou", "lanzn", "lanzt", "lanzv", "lanzb",
                 "lanzoui", "lanzoux", "lanzoue", "lanzouo", "lanzoup")

_BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
               "AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/120.0.0.0 Safari/537.36")


def _is_lanzou(url):
    try:
        host = url.split("//", 1)[-1].split("/", 1)[0].lower()
    except Exception:  # noqa: BLE001
        return False
    return any(h in host for h in LANZOU_HOSTS)


def _http_get(url, timeout=20, referer=None):
    import urllib.request
    req = urllib.request.Request(url, headers={
        "User-Agent": _BROWSER_UA,
        "Accept": "*/*",
        **({"Referer": referer} if referer else {}),
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _lanzou_read(share_url, timeout=20):
    """解析蓝奏云分享并读取文件内容。"""
    import urllib.request
    direct = lanzou_resolve(share_url, timeout=timeout)
    req = urllib.request.Request(direct, headers={
        "User-Agent": _BROWSER_UA,
        "Referer": share_url,
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _split_pwd(url):
    """从链接查询参数中拆出提取码，返回 (干净链接, 密码)。"""
    import urllib.parse
    try:
        parsed = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(parsed.query or "")
        pwd = (q.get("pwd") or q.get("pass") or [""])[0]
        if pwd:
            clean = urllib.parse.urlunparse(parsed._replace(query=""))
            return clean, pwd
    except Exception:  # noqa: BLE001
        pass
    return url, os.environ.get("FLASH_LZ_PWD", "")


def _lanzou_resolve_pwd(share_url, pwd, timeout=20):
    """带提取码的蓝奏云解析（apifile ajaxfile.php）。"""
    import json as _json
    import re as _re
    import urllib.parse
    import urllib.request

    html = _http_get(share_url, timeout=timeout).decode("utf-8", "replace")
    if "文件取消分享" in html or "来晚啦" in html:
        raise RuntimeError("蓝奏云分享已失效/被取消")
    m = _re.search(r"var isngis\s*=\s*'([^']+)'", html)
    fid = _re.search(r"ajaxfile\.php\?file=(\d+)", html)
    if not m or not fid:
        raise RuntimeError("蓝奏云密码页面解析失败（可能改版）")
    api = ("https://apifile2.woozooo.com/ajaxfile.php?file="
           + fid.group(1))
    data = urllib.parse.urlencode({
        "action": "downprocess", "sign": m.group(1),
        "kd": "1", "p": pwd,
    }).encode()
    req = urllib.request.Request(api, data=data, headers={
        "User-Agent": _BROWSER_UA,
        "Referer": share_url,
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        res = r.read().decode("utf-8", "replace")
    try:
        j = _json.loads(res)
    except Exception:  # noqa: BLE001
        raise RuntimeError("蓝奏云密码接口返回异常: %s" % res[:120])
    if str(j.get("zt")) != "1":
        raise RuntimeError("蓝奏云提取码错误或文件失效: %s"
                           % (j.get("inf") or res[:120]))
    dom = str(j.get("dom") or "")
    if not dom:
        raise RuntimeError("蓝奏云未返回直链域名")
    if not dom.startswith("http"):
        dom = "https://" + dom.strip("/")
    return dom.rstrip("/") + "/file/" + str(j.get("url") or "")


def lanzou_resolve(share_url, timeout=20):
    """把蓝奏云分享链接解析为直链（含跳转后的最终地址）。失败抛 RuntimeError。"""
    import json as _json
    import re as _re
    import urllib.parse
    import urllib.request

    share_url, _pwd = _split_pwd(share_url)
    html = _http_get(share_url, timeout=timeout).decode("utf-8", "replace")
    if _pwd and ("passwddiv" in html or "var isngis" in html):
        return _lanzou_resolve_pwd(share_url, _pwd, timeout=timeout)
    if "passwddiv" in html and not _pwd:
        raise RuntimeError("蓝奏云分享需要提取码：请在链接后加 ?pwd=xxxx")
    if ("文件取消分享" in html or "文件不存在" in html
            or "来晚啦" in html):
        raise RuntimeError("蓝奏云分享已失效/被取消")
    if ("输入密码" in html or "密码" in html and "ajaxm" not in html):
        raise RuntimeError("蓝奏云分享需要提取码，请改用无密码分享")

    def _m(pat):
        mm = _re.search(pat, html)
        return mm.group(1) if mm else ""

    sign = _m(r"['\"]sign['\"]\s*[:=]\s*['\"]([^'\"]+)['\"]")
    ajaxdata = _m(r"['\"]ajaxdata['\"]\s*[:=]\s*['\"]([^'\"]+)['\"]")
    if not sign:
        sign = _m(r"var sign\s*=\s*['\"]([^'\"]+)")
    # 文件 id：/xxxxxx（5~8 位字母数字）
    mm = _re.search(r"/([A-Za-z0-9]{4,12})(?:/|$|\?)", share_url)
    file_id = mm.group(1) if mm else ""
    host = share_url.split("//", 1)[-1].split("/", 1)[0]
    base = "https://" + host
    if not file_id or not sign:
        raise RuntimeError("蓝奏云页面解析失败（可能改版）")
    api = base + "/ajaxm.php?file=" + urllib.parse.quote(file_id)
    data = urllib.parse.urlencode({
        "action": "downprocess", "sign": sign, "ves": "1",
        "websign": "", "websignkey": "", "ajaxdata": ajaxdata,
        "kd": "1",
    }).encode()
    req = urllib.request.Request(api, data=data, headers={
        "User-Agent": _BROWSER_UA,
        "Referer": share_url,
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        res = r.read().decode("utf-8", "replace")
    try:
        j = _json.loads(res)
    except Exception:  # noqa: BLE001
        raise RuntimeError("蓝奏云接口返回异常: %s" % res[:120])
    if str(j.get("zt")) not in ("1", "0"):
        raise RuntimeError("蓝奏云解析失败: %s" % (j.get("inf") or res[:120]))
    dom = str(j.get("dom") or "")
    if not dom:
        raise RuntimeError("蓝奏云未返回直链域名")
    if dom.startswith("http"):
        direct = dom.rstrip("/") + "/file/" + str(j.get("url") or "")
    else:
        direct = "https://" + dom.strip("/") + "/file/" + str(j.get("url") or "")
    return direct


def current_version():
    return getattr(CP, "VERSION", "1.0.0")


def _ver_tuple(v):
    out = []
    for part in str(v).split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:4])


def check_update(url=None, timeout=8):
    """返回 info dict（有更新）或 None；异常抛 RuntimeError。"""
    url = url or DEFAULT_URL
    if not url:
        return None
    if _is_lanzou(url):
        data = _lanzou_read(url, timeout=timeout)
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "SeerPeakClient/%s"
                                                   % current_version()})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
    info = json.loads(data.decode("utf-8", "replace"))
    remote = str(info.get("version") or "")
    if not remote:
        return None
    if _ver_tuple(remote) > _ver_tuple(current_version()):
        info["version"] = remote
        return info
    return None


def update_dir():
    return os.path.join(CP.WORK, "update")


def log_path():
    return os.path.join(update_dir(), "updater.log")


def read_last_update():
    try:
        with open(os.path.join(update_dir(), "last_update.json"), encoding="utf-8-sig") as fh:
            result = json.load(fh)
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def recent_attempt(info, now=None):
    d = read_last_update()
    try:
        elapsed = (time.time() if now is None else now) - float(d.get("ts", 0))
        if (str(d.get("version")) == str(info.get("version")) and
                str(d.get("sha256") or "").lower() == str(info.get("sha256") or "").lower()
                and 0 <= elapsed < 3600):
            return d
    except (ValueError, TypeError):
        pass
    return {}


def package_url(base, info):
    from urllib.parse import urljoin, urlsplit
    value = str(info.get("zip") or info.get("update_zip") or "").strip()
    if not value:
        raise RuntimeError("version.json 缺少 zip 地址")
    url = urljoin(base, value)
    if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        raise RuntimeError("更新包地址不正确")
    return url


def manual_hint(base, info):
    from urllib.parse import urlsplit
    text = "更新记录：%s\n请正常退出本目录的客户端，手动解压更新包到原目录，保留 userdata。" % log_path()
    try:
        parts = urlsplit(package_url(base, info))
        if parts.scheme == "https" and not (parts.username or parts.password or parts.query or parts.fragment):
            text += "\n手动下载：" + parts.geturl()
    except (RuntimeError, ValueError):
        pass
    return text


def download_update(url, dest_dir=None, sha256=None, timeout=60, progress=None):
    """只替换已完整校验的下载，断流或校验失败时保留上次可用包。"""
    from urllib.parse import urlsplit
    dest_dir = dest_dir or update_dir()
    os.makedirs(dest_dir, exist_ok=True)
    name = os.path.basename(urlsplit(url).path)
    if not re.fullmatch(r"SeerPeakClient-v[0-9.]+-update\.zip", name, re.I):
        name = "update.zip"
    dest = os.path.join(dest_dir, name)
    if _is_lanzou(url):
        url = lanzou_resolve(url, timeout=timeout)
    req = urllib.request.Request(url, headers={"User-Agent": "SeerPeakClient/%s"
                                               % current_version(),
                                               "Referer": "https://www.lanzou.com/"})
    h = hashlib.sha256()
    tmp = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            total = int(response.headers.get("Content-Length") or 0)
            if total and shutil.disk_usage(dest_dir).free < total:
                raise RuntimeError("下载目录磁盘空间不足")
            with tempfile.NamedTemporaryFile(dir=dest_dir, suffix=".part", delete=False) as fh:
                tmp = fh.name
                done = 0
                for chunk in iter(lambda: response.read(65536), b""):
                    fh.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if progress:
                        try:
                            progress(done, total)
                        except Exception:  # noqa: BLE001
                            pass
        if total and done != total:
            raise RuntimeError("更新包下载不完整")
        if sha256 and h.hexdigest().lower() != str(sha256).lower():
            raise RuntimeError("更新包校验失败（SHA256 不匹配）")
        os.replace(tmp, dest)
    finally:
        if tmp and os.path.isfile(tmp):
            os.remove(tmp)
    return dest


def _save_failure(state, why):
    folder = update_dir()
    os.makedirs(folder, exist_ok=True)
    state.update(status="failed", reason=why, exit_code=1, ts=time.time())
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, encoding="utf-8", delete=False) as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(f.name, os.path.join(folder, "last_update.json"))
    with open(log_path(), "a", encoding="utf-8") as f:
        f.write("[%s] %s v%s attempt=%s failed: %s\n" %
                (time.strftime("%Y-%m-%d %H:%M:%S"), state["stage"],
                 state["version"], state["attempts"], why))


def _check_relative(root, raw):
    # Windows 会折叠路径大小写、结尾空格和点。安装目录的用户数据永不参与替换。
    parts = raw.replace("\\", "/").split("/")
    if not (parts[0] == "_internal" and len(parts) > 1 or
            len(parts) == 1 and parts[0] in {"SeerPeakClient.exe", "使用说明.txt", "抓帧启动.cmd",
                                               "pack_meta.json", "integrity.json"}):
        raise RuntimeError("更新包包含非发布目录或文件")
    current = root
    for part in parts:
        if (not part or part.endswith((" ", ".")) or any(c in part for c in ':<>|?*"\x00')
                or re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)):
            raise RuntimeError("更新包路径不安全")
        current = os.path.join(current, part)
        if os.path.islink(current) or os.path.isjunction(current):
            raise RuntimeError("安装文件包含重定向路径")
    return os.path.join(*parts)


def _sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _prepare(path, root, payload, expected, digest):
    if digest and _sha256(path) != digest.lower():
        raise RuntimeError("更新包 SHA256 不匹配")
    with zipfile.ZipFile(path) as z:
        files = {}
        required = 8 * 1024 * 1024
        for member in z.infolist():
            if member.is_dir():
                continue
            rel = _check_relative(root, member.filename)
            if rel.lower() in files or member.external_attr >> 28 == 10:
                raise RuntimeError("更新包含重复文件或链接")
            files[rel.lower()] = (rel, member)
            required += member.file_size
        if shutil.disk_usage(root).free < required:
            raise RuntimeError("安装目录磁盘空间不足，需至少 %d MB" % ((required + 1048575) // 1048576))
        if not {"pack_meta.json", "integrity.json", "seerpeakclient.exe"}.issubset(files):
            raise RuntimeError("更新包缺少启动程序或版本清单")
        version = str(json.loads(z.read("pack_meta.json"))["version"])
        manifest = json.loads(z.read("integrity.json"))
        if (not re.fullmatch(r"\d+(?:\.\d+){1,3}", version) or version != str(manifest["version"])
                or expected and version != expected):
            raise RuntimeError("安装包与目标版本不一致")
        if "SeerPeakClient.exe" not in manifest["files"]:
            raise RuntimeError("更新包缺少启动程序校验值")
        for rel, member in files.values():
            dest = os.path.join(payload, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(member) as src, open(dest, "xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
        hashes = {}
        for name, wanted in manifest["files"].items():
            rel = _check_relative(root, name)
            if rel.lower() not in files or _sha256(os.path.join(payload, rel)) != wanted.lower():
                raise RuntimeError("更新文件校验失败：" + os.path.basename(rel))
            hashes[rel] = wanted
        for rel in ("pack_meta.json", "integrity.json"):
            hashes[rel] = _sha256(os.path.join(payload, rel))
        return version, sorted((v[0] for v in files.values()),
                               key=lambda x: (x == "SeerPeakClient.exe", x)), hashes


# 固定脚本。路径与参数只从本次本地计划读取，不拼进 PowerShell 命令。
UPDATER_PS = r"""
$ErrorActionPreference = 'Stop'
$txn = [IO.Path]::GetFullPath($env:SEER_UPDATE_TXN)
$plan = [IO.File]::ReadAllText([IO.Path]::Combine($txn,'plan.json')) | ConvertFrom-Json
$root = [IO.Path]::GetFullPath($plan.root)
if ([IO.Path]::GetDirectoryName($txn) -ine $root -or [IO.Path]::GetFileName($txn) -notmatch '^\.seer-update-[a-z0-9_-]+$') { exit 9 }
$exe = [IO.Path]::Combine($root,'SeerPeakClient.exe')
$payload = [IO.Path]::Combine($txn,'payload')
$back = [IO.Path]::Combine($txn,'backup')
$last = [IO.Path]::Combine($plan.out,'last_update.json')
$log = [IO.Path]::Combine($plan.out,'updater.log')
$state = $plan.state
$enc = [Text.UTF8Encoding]::new($false)
$changes = [Collections.Generic.List[object]]::new()
$committed = $false
$keep = $false
$rc = 0
function Write-UpdateLog([string]$message) {
    [IO.File]::AppendAllText($log,('[' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '] v' +
        $state.version + ' attempt=' + $state.attempts + ' ' + $message + [Environment]::NewLine),$enc)
}
function Save-UpdateState([string]$status,[string]$reason='') {
    $state.status = $status
    $state.reason = $reason
    $state.exit_code = $rc
    $state.ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $tmp = $last + '.' + $state.id
    [IO.File]::WriteAllText($tmp,($state | ConvertTo-Json -Compress),$enc)
    if ([IO.File]::Exists($last)) {
        [IO.File]::Replace($tmp,$last,$tmp+'.prior')
        [IO.File]::Delete($tmp+'.prior')
    } else { [IO.File]::Move($tmp,$last) }
    Write-UpdateLog ($state.stage + ' ' + $status + ' rc=' + $rc + ' ' + $reason)
}
function Get-LocalClientCount {
    $n = 0
    foreach ($p in @(Get-Process -Name 'SeerPeakClient' -ErrorAction SilentlyContinue)) {
        try {
            if ($p.Path -and [IO.Path]::GetFullPath($p.Path) -ieq $exe) { $n++ }
        } catch { continue }
    }
    return $n
}
function Get-InstallPath([string]$name) {
    $full = [IO.Path]::GetFullPath([IO.Path]::Combine($root,$name))
    if (-not $full.StartsWith(($root+'\'),[StringComparison]::OrdinalIgnoreCase) -or
        $name -notmatch '^(_internal\\.+|SeerPeakClient\.exe|pack_meta\.json|integrity\.json|使用说明\.txt|抓帧启动\.cmd)$' -or
        $name -match '(^|\\)\.{1,2}(\\|$)|:') { throw 'unexpected path' }
    return $full
}
$lock = $null
try {
    $lock = [IO.FileStream]::new([IO.Path]::Combine($root,'.seer-install.lock'),[IO.FileMode]::CreateNew,
        [IO.FileAccess]::ReadWrite,[IO.FileShare]::None,1,[IO.FileOptions]::DeleteOnClose)
    $state.stage = 'waiting'
    Save-UpdateState 'waiting'
    [IO.File]::WriteAllText([IO.Path]::Combine($txn,'ready'),'1')
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while (-not [IO.File]::Exists([IO.Path]::Combine($txn,'go'))) {
        if ($timer.Elapsed.TotalSeconds -ge 15) { $rc = 2; throw '未收到更新启动确认' }
        Start-Sleep -Milliseconds 100
    }
    $timer.Restart()
    $n = Get-LocalClientCount
    if ($n) { Write-UpdateLog ('waiting local processes=' + $n) }
    while ($n) {
        if ($timer.Elapsed.TotalSeconds -ge $plan.wait) {
            $rc = 3
            throw '等待本安装目录的客户端退出超时，未替换文件。请正常退出后重试'
        }
        Start-Sleep -Milliseconds 300
        $n = Get-LocalClientCount
    }
    $state.stage = 'installing'
    Save-UpdateState 'installing'
    $dirs = @{}
    foreach ($name in $plan.files) {
        $dest = Get-InstallPath $name
        $src = [IO.Path]::Combine($payload,$name)
        $old = [IO.Path]::Combine($back,$name)
        $parent = [IO.Path]::GetDirectoryName($dest)
        if (-not $dirs.ContainsKey($parent)) {
            [void][IO.Directory]::CreateDirectory($parent)
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($old))
            $dir = [IO.DirectoryInfo]::new($parent)
            while ($dir -and $dir.FullName -ine $root) {
                if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '目标目录为链接' }
                $dir = $dir.Parent
            }
            $dirs[$parent] = $true
        }
        $exists = [IO.File]::Exists($dest)
        if ($exists) {
            if ([IO.File]::GetAttributes($dest) -band [IO.FileAttributes]::ReparsePoint) { throw '目标文件为链接' }
            [IO.File]::Replace($src,$dest,$old)
        } else { [IO.File]::Move($src,$dest) }
        $changes.Add(@($dest,$old,$src,$exists))
    }
    $state.stage = 'verifying'
    Save-UpdateState 'verifying'
    $meta = [IO.File]::ReadAllText([IO.Path]::Combine($root,'pack_meta.json')) | ConvertFrom-Json
    if ($meta.version -ne $state.version) { throw '安装后版本不一致' }
    foreach ($pair in $plan.hashes.PSObject.Properties) {
        $file = Get-InstallPath $pair.Name
        $hash = [Security.Cryptography.SHA256]::Create()
        $stream = [IO.File]::OpenRead($file)
        try { $actual = [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-','') }
        finally { $stream.Dispose(); $hash.Dispose() }
        if ($actual -ine $pair.Value) {
            throw ('安装后校验失败 ' + $pair.Name)
        }
    }
    $state.stage = 'installed'
    Save-UpdateState 'installed'
    $committed = $true
    if ($plan.restart) {
        $state.stage = 'restart'
        if ((Get-LocalClientCount) -eq 0) {
            $psi = [Diagnostics.ProcessStartInfo]::new($exe)
            $psi.WorkingDirectory = $root
            $psi.UseShellExecute = $false
            [void][Diagnostics.Process]::Start($psi)
        }
        Write-UpdateLog 'restart requested'
    }
} catch {
    $why = $_.Exception.Message
    if ($null -eq $lock) {
        $rc = 4
        Write-UpdateLog ('lock unavailable: ' + $why)
    } elseif ($committed) {
        $rc = 7
        Save-UpdateState 'restart_failed' $why
    } else {
        if (-not $rc) { $rc = 5 }
        if ($changes.Count) {
            for ($i = $changes.Count - 1; $i -ge 0; $i--) {
                $c = $changes[$i]
                try {
                    if ($c[3]) { [IO.File]::Replace($c[1],$c[0],$c[2]) }
                    else { [IO.File]::Move($c[0],$c[2]) }
                } catch { $keep = $true }
            }
            if ($keep) {
                $rc = 6
                $why += ' 回滚不完整，备份保留于 ' + $back
            } else { $why += ' 已回滚' }
        }
        Save-UpdateState 'failed' $why
    }
} finally {
    if ($lock) { $lock.Dispose() }
    if (-not $keep -and [IO.Path]::GetDirectoryName($txn) -ieq $root -and
        [IO.Path]::GetFileName($txn) -match '^\.seer-update-[a-z0-9_-]+$' -and
        -not ([IO.File]::GetAttributes($txn) -band [IO.FileAttributes]::ReparsePoint)) {
        Remove-Item -LiteralPath $txn -Recurse -Force -ErrorAction SilentlyContinue
    }
}
exit $rc
"""


def _attempt(expected_version, sha256):
    previous = read_last_update()
    same = (previous.get("version") == expected_version and
            str(previous.get("sha256") or "").lower() == str(sha256 or "").lower())
    attempts = previous.get("attempts", 1) if same else 0
    return dict(id=os.urandom(8).hex(), version=expected_version, sha256=sha256 or "",
                attempts=1 + (attempts if isinstance(attempts, int) else 0),
                status="", stage="preparing", reason="", exit_code=0, ts=time.time())


def report_download_failure(info, error):
    state = _attempt(info.get("version"), info.get("sha256"))
    state["stage"] = "download"
    # 网络异常可能含带签名的 URL，只记录错误类别和明确的本地校验失败。
    message = str(error)
    if not message.startswith(("更新包校验失败", "更新包下载不完整", "下载目录磁盘空间不足")):
        message = "下载失败（%s）" % type(error).__name__
    try:
        _save_failure(state, message)
    except OSError:
        pass
    return message


def launch_updater(zip_path, install_dir, exe_name, pid=None, wait_seconds=60, *,
                   expected_version="", sha256="", restart=True):
    """后台线程调用。先在同一磁盘预解压校验，再握手交给独立进程。兼容旧 pid 参数但不据此等待。"""
    root = os.path.realpath(install_dir)
    out = os.path.abspath(update_dir())
    os.makedirs(out, exist_ok=True)
    state = _attempt(expected_version, sha256)
    proc = txn = None
    try:
        if (exe_name.lower() != "seerpeakclient.exe" or not os.path.isdir(root)
                or os.path.dirname(root) == root):
            raise RuntimeError("安装目录或客户端文件名错误")
        txn = tempfile.mkdtemp(prefix=".seer-update-", dir=root)
        version, files, hashes = _prepare(zip_path, root, os.path.join(txn, "payload"),
                                          expected_version, sha256)
        state.update(version=version, stage="launch")
        plan = dict(root=root, out=out, wait=max(1, min(int(wait_seconds), 600)), files=files,
                    hashes=hashes, state=state, restart=bool(restart))
        with open(os.path.join(txn, "plan.json"), "x", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False)
        shell = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0",
                             "powershell.exe")
        with open(os.path.join(out, "updater-startup.log"), "ab") as log:
            proc = subprocess.Popen(
                [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                 "-Command", UPDATER_PS], cwd=out,
                env=dict(os.environ, SEER_UPDATE_TXN=txn, PYINSTALLER_RESET_ENVIRONMENT="1"),
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        deadline = time.monotonic() + 12
        while not os.path.isfile(os.path.join(txn, "ready")):
            if proc.poll() is not None:
                if proc.returncode == 4:
                    raise RuntimeError("本目录已有更新，或目录不可写")
                raise RuntimeError("更新进程启动失败，退出码 %s" % proc.returncode)
            if time.monotonic() >= deadline:
                raise RuntimeError("更新进程未就绪，已取消安装")
            time.sleep(.08)
        with open(os.path.join(txn, "go"), "xb"):
            pass
        return proc
    except Exception as exc:
        if proc is None and txn and os.path.dirname(txn) == root:
            shutil.rmtree(txn, ignore_errors=True)
        if proc is None or proc.returncode != 4:
            _save_failure(state, str(exc)[:360])
        raise


def main():
    args = sys.argv[1:]
    if not args:
        print("version:", current_version())
        print("url:", DEFAULT_URL or "(未配置 FLASH_UPDATE_URL)")
        info = check_update()
        print("update:", json.dumps(info, ensure_ascii=False) if info else "无更新")
        return 0
    if args[0] == "--check":
        url = args[1] if len(args) > 1 else None
        info = check_update(url)
        print(json.dumps(info, ensure_ascii=False) if info else "无更新")
        return 0
    if args[0] == "--apply" and len(args) >= 5:
        zip_path, install_dir, exe_name, pid = args[1], args[2], args[3], int(args[4])
        print("launch updater:", launch_updater(zip_path, install_dir, exe_name, pid))
        return 0
    print("unknown args")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
