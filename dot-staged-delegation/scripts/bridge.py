"""Portable inventory, scoped file checks and transport. Python 3.9+, stdlib."""
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from collections import Counter
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

VERSION = 1
INDEX = "_package.json"
TEMPLATES = Path(__file__).resolve().parents[1] / "assets" / "templates"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode() if isinstance(data, str) else encode(data)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(raw)
    os.replace(f.name, path)


def digest(file):
    h = hashlib.sha256()
    with Path(file).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def identifier(name):
    require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name),
            "标识应使用字母、数字、下划线或连字符")
    return relative(name)


def relative(name):
    require(isinstance(name, str) and name and not re.search(r'[\\:*?"<>|\x00-\x1f]', name),
            "需要使用 / 分隔的安全相对路径")
    for part in name.split("/"):
        require(part and part == part.rstrip(" .") and part not in (".", "..")
                and not re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])", part.split(".")[0].strip()),
                "路径越界或存在设备名: " + name)
    return name


def link(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def under(root, name):
    root = Path(root).resolve()
    p = root
    for part in relative(name).split("/"):
        p = p / part
        if p.is_symlink() or (p.exists() and link(p)):
            raise ValueError("拒绝穿过链接或重解析点: " + name)
    require(root in p.resolve().parents, "路径不在指定根目录")
    return p


def within(path, folder):
    return (path.casefold() + "/").startswith(folder.casefold() + "/")


def private(name):
    s = name.casefold()
    return (s.startswith((".env", "credential", "secret", "id_rsa", "id_ed25519"))
            or s in {".ssh", ".aws", ".git", ".codex", ".agents", ".gnupg", ".azure",
                     ".netrc", ".npmrc", ".pypirc", ".venv", "venv", "node_modules",
                     "__pycache__", ".cache", ".pytest_cache", "$recycle.bin", "desktop.ini"}
            or s.endswith((".pem", ".key", ".pfx", ".p12", ".kdbx"))
            or re.search(r"(^|[._-])(passwords?|tokens?|api[_-]?key|secrets?)([._-]|$)", s))


def public(name):
    return not any(private(x) for x in relative(name).split("/"))


def scan(root, scopes=None, depth=2, limit=10000, exclude=(), hashes=False):
    """Walk once. Depth limits exported detail, not recursive directory totals."""
    root = Path(root).resolve(strict=True)
    require(root.is_dir() and depth >= 0 and limit > 0, "检查目录、深度和上限")
    summary, files, missing, issues = {}, {}, [], []
    types, skipped = Counter(), Counter()
    total = size = omitted = 0
    count_dirs = 0

    def visit(p):
        nonlocal total, size, omitted, count_dirs
        rel = p.relative_to(root).as_posix()
        try:
            if p != root:
                if private(p.name):
                    skipped["private_or_cache"] += 1
                    return
                if any(within(rel, x) for x in exclude):
                    skipped["excluded"] += 1
                    return
                if link(p):
                    skipped["link"] += 1
                    return
            if p.is_dir():
                count_dirs += 1
                before = (total, size)
                with os.scandir(p) as it:
                    for entry in it:
                        visit(Path(entry.path))
                if p != root and rel.count("/") < depth and len(summary) < limit:
                    summary[rel] = dict(files=total-before[0], bytes=size-before[1])
                return
            if not p.is_file():
                skipped["special"] += 1
                return
            st = p.stat()
            total += 1
            size += st.st_size
            types[p.suffix.lower() or "(none)"] += 1
            if scopes is not None or (rel.count("/") <= depth and len(files) < limit):
                record = dict(bytes=st.st_size, mtime_ns=st.st_mtime_ns)
                if hashes:
                    record["sha256"] = digest(p)
                files[rel] = record
            else:
                omitted += 1
        except OSError as exc:
            issues.append([rel, type(exc).__name__])

    if scopes is None:
        visit(root)
    else:
        for name in sorted(set(scopes)):
            p = under(root, name)
            if p.exists():
                visit(p)
            else:
                missing.append(name)
    return dict(scanned_at=now(), scope=scopes, total_files=total, total_bytes=size,
                directories=count_dirs, extensions=dict(types.most_common(50)),
                missing=missing, skipped=dict(skipped), errors=issues, omitted_files=omitted,
                folders=dict(sorted(summary.items())), files=dict(sorted(files.items())))


def diff(before, after):
    a, b = before["files"], after["files"]
    return dict(added=sorted(b.keys()-a.keys()), deleted=sorted(a.keys()-b.keys()),
                modified=sorted(k for k in a.keys() & b.keys() if a[k] != b[k]))


def pack(dest, kind, identity, entries):
    """Write only explicitly named regular files. Hash during streaming."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    require(not dest.exists(), "目标包已存在，请选择新位置")
    manifest = dict(version=VERSION, kind=kind, identity=identity, created=now(), files={})
    seen = {INDEX.casefold()}
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
            for name, source in sorted(entries.items()):
                require(public(name) and name.casefold() not in seen, "重复或受保护的包内路径: "+name)
                seen.add(name.casefold())
                p = Path(source)
                require(p.is_file() and not link(p), "只允许普通文件: "+name)
                h = hashlib.sha256()
                with p.open("rb") as src, z.open(name, "w", force_zip64=True) as dst:
                    for buf in iter(lambda: src.read(1024*1024), b""):
                        dst.write(buf)
                        h.update(buf)
                manifest["files"][name] = h.hexdigest()
        with zipfile.ZipFile(temp, "a") as z:
            z.writestr(INDEX, encode(manifest))
        inspect_zip(temp, kind)
        require(not dest.exists(), "目标包已存在")
        temp.rename(dest)
    finally:
        if temp.exists():
            temp.unlink()
    return str(dest)


def inspect_zip(path, kind=None, target=None, cap=2048):
    """Validate names, size and all SHA-256 before writing into a fresh directory."""
    with zipfile.ZipFile(path) as z:
        items = z.infolist()
        require(len(items) <= 100000 and sum(i.file_size for i in items) <= cap*1024**2,
                "包体超过展开上限，请核查或拆包")
        seen = set()
        for i in items:
            require(public(i.filename) and i.filename.casefold() not in seen and
                    not stat.S_ISLNK(i.external_attr >> 16) and not (i.flag_bits & 1),
                    "不安全、加密或重复条目")
            seen.add(i.filename.casefold())
        require(INDEX in z.namelist() and z.getinfo(INDEX).file_size < 32*1024**2, "缺少可读包清单")
        m = json.loads(z.read(INDEX))
        require(m["version"] == VERSION and (kind is None or m["kind"] == kind), "包类型或版本不符")
        require(set(m["files"]) == set(z.namelist())-{INDEX}, "包清单不完整")
        for name, expected in m["files"].items():
            h = hashlib.sha256()
            with z.open(name) as f:
                for buf in iter(lambda: f.read(1024*1024), b""):
                    h.update(buf)
            require(h.hexdigest() == expected, "校验不符: "+name)
        if target:
            target = Path(target)
            target.mkdir(parents=True, exist_ok=False)
            for i in items:
                out = under(target, i.filename)
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, out.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
        return m


def profile(root, out, machine, workspace, depth, limit, exclude, packages, include):
    root = root.resolve(strict=True)
    out = out.resolve()
    require(root != out, "输出请使用独立新目录")
    exclusions = ["delegation"] + [relative(x) for x in exclude]
    if root in out.parents:
        exclusions.append(out.relative_to(root).as_posix())
    inv = scan(root, depth=depth, limit=limit, exclude=exclusions)
    identity = dict(machine=identifier(machine), workspace=identifier(workspace),
                    snapshot=hashlib.sha256(encode(inv)).hexdigest())
    versions = {}
    for name in packages:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    env = dict(python=platform.python_version(), system=platform.system(), release=platform.release(),
               processor=platform.machine(), logical_cpu=os.cpu_count(),
               free_bytes=shutil.disk_usage(root).free, packages=versions)
    rows = ["# 工作区档案", "", f"{machine} / {workspace} · {inv['scanned_at']}",
            f"共统计 {inv['total_files']} 个文件，{inv['total_bytes']:,} 字节。",
            f"明细深度 {depth}，最多 {limit} 个文件。省略 {inv['omitted_files']} 条文件明细。",
            f"读取异常 {len(inv['errors'])}，跳过 {inv['skipped']}。以 inventory.json 为准。",
            "本次按元信息统计。目录名和扩展名不保证内容、版本或可用性。", "",
            "## 顶层目录", ""]
    rows += [f"- {k}　{v['files']} 个文件，{v['bytes']:,} 字节" for k,v in inv["folders"].items() if "/" not in k]
    out.mkdir(parents=True, exist_ok=False)
    entries = {}
    for name, data in (("workspace.md", "\n".join(rows)+"\n"), ("inventory.json", inv),
                       ("environment.json", env)):
        save(out/name, data)
        entries[name] = out/name
    if include:
        entries["conventions.md"] = Path(include)
    return pack(out/"WORKSPACE_PROFILE.zip", "profile", identity, entries)
