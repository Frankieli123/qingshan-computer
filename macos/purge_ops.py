"""Ticket-bound removal of ordinary files beneath a writable, pinned Reader root.

The caller owns the local consent window. No filenames are accepted from it:
a confirmation can only be used with the exact snapshot shown previously.
"""
import hashlib
import os
import stat
import sys

R = sys.modules["qs_reader"]
MAX_ITEMS = 20000
MAX_PATH_BYTES = 16 * 1024 * 1024
CHANGED = "位置、内容或版本已变化。请重新列出目录并预览。"
DENIED = "包含隐藏、受保护、非个人或不可写项目，不能永久删除。"
LIMIT = "目录过大或层级过深，请分成较小的子目录分别核对。"
TOP = frozenset(("desktop", "documents", "downloads", "movies", "music", "pictures",
                 "public", "shared", "sites", "icloud drive", "桌面", "文稿", "下载",
                 "影片", "音乐", "图片", "共享", "公共", "应用程序"))
SPECIAL = frozenset(("siyuan", "思源笔记", "siyuan.app", "org.b3log.siyuan"))
FLAGS = (getattr(stat, "UF_IMMUTABLE", 2) | getattr(stat, "UF_APPEND", 4) |
         getattr(stat, "SF_IMMUTABLE", 0x20000) | getattr(stat, "SF_APPEND", 0x40000))


class PurgeError(Exception):
    pass


def _require(condition, message=DENIED):
    if not condition:
        raise PurgeError(message)


def _identity(st):
    return (st.st_dev, st.st_ino)


def _record(st):
    return (_identity(st), R.version(st), st.st_mode, st.st_uid, st.st_gid,
            st.st_nlink, getattr(st, "st_flags", 0))


def _isdir(fd, name):
    try:
        return stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode)
    except FileNotFoundError:
        return False


def _directory(reader, fd):
    reader.protected(fd)
    _require(not (getattr(os.fstat(fd), "st_flags", 0) & FLAGS))
    if os.access in os.supports_dir_fd:
        _require(os.access(".", os.W_OK | os.X_OK, dir_fd=fd))
    # Also protect workspaces whose directory name has been changed.
    if _isdir(fd, "conf") and _isdir(fd, "data"):
        device = os.fstat(fd).st_dev
        expected = reader.inspect(fd, "conf", device)
        with_conf = os.open("conf", R.DIR, dir_fd=fd)
        try:
            _require(_record(os.fstat(with_conf)) == _record(expected), CHANGED)
            try:
                os.stat("conf.json", dir_fd=with_conf, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise PurgeError("思源工作区须通过专用卸载预览单独核对。")
        finally:
            os.close(with_conf)


def _safe_leaf(name):
    _require(R.safe(name))
    _require(R.normalized(name) not in SPECIAL)
    R.extension(name)


def _translate(exc):
    if isinstance(exc, PurgeError):
        return exc
    if isinstance(exc, R.Refused) and exc.info.get("code") == "CONFLICT":
        return PurgeError(CHANGED)
    if isinstance(exc, FileNotFoundError):
        return PurgeError(CHANGED)
    return PurgeError(DENIED)


class _Revoked(Exception):
    """Do not convert a callback failure into a file-level error."""


class PurgeOps:
    def __init__(self, reader, check):
        self.r = reader
        self.check = check

    def _tick(self):
        try:
            self.check()
        except Exception as exc:
            raise _Revoked() from exc
        self.r.check()

    def _root(self, root):
        r = self.r
        _require(root in r.writable and root not in r.locked and root not in r.demo_roots)
        pinned = os.fstat(r.roots[root])
        _require(r.identities.get(_identity(pinned)) is True)
        location = r.locations[root]
        _require(not any(R.normalized(n) in SPECIAL for n in location.split("/")))
        # Re-open using the original path, refusing symlink components, stale
        # mount points and a new root at the same path.
        fd, _ = r.open_root(dict(path=location, dev=pinned.st_dev, ino=pinned.st_ino,
                                 volume=root in r.volumes), True)
        os.close(fd)

    def _scan(self, path, expected_version):
        self._tick()
        _require(isinstance(path, str) and 0 < len(path.encode("utf-8")) <= 4096)
        _require(isinstance(expected_version, str) and 0 < len(expected_version) <= 96
                 and expected_version.startswith("v1:"), CHANGED)
        parts = path.split("/")
        _require(2 <= len(parts) <= 64)
        root = parts[0]
        self._root(root)
        for part in parts[1:]:
            _safe_leaf(part)
        _require(len(parts) != 2 or R.normalized(parts[1]) not in TOP,
                 "常用目录本身不可删除，请只选其中需要移除的内容。")
        for end in range(1, len(parts)):
            with self.r.item("/".join(parts[:end]), True, changing=True) as parent:
                _directory(self.r, parent)

        actual = os.path.join(self.r.locations[root], *parts[1:])
        digest = hashlib.sha256()
        digest.update(R.encode([path, actual, expected_version, _identity(os.fstat(self.r.roots[root]))]).encode())
        # Postorder: children first, then their empty parent. Never stream
        # deletions from a live directory listing.
        order = []
        count = dict(files=0, directories=0, bytes=0)
        seen = set()
        paths_size = 0
        item_count = 0
        pending = 0

        def visit(parent, name, virtual):
            nonlocal item_count, paths_size, pending
            item_count += 1
            paths_size += len(virtual.encode())
            _require(item_count <= MAX_ITEMS and paths_size <= MAX_PATH_BYTES and
                     len(virtual.encode()) <= 4096 and virtual.count("/") < 64, LIMIT)
            if item_count % 32 == 0:
                self._tick()
            _safe_leaf(name)
            before = os.fstat(parent)
            st = self.r.inspect(parent, name, before.st_dev)
            _require(st.st_uid == os.getuid() and _identity(st) not in self.r.identities
                     and not (getattr(st, "st_flags", 0) & FLAGS))
            if virtual == path:
                _require(R.version(st) == expected_version, CHANGED)
            is_directory = stat.S_ISDIR(st.st_mode)
            if is_directory:
                _require(_identity(st) not in seen)
                seen.add(_identity(st))
                count["directories"] += 1
                fd = os.open(name, R.DIR, dir_fd=parent)
                try:
                    _require(_record(os.fstat(fd)) == _record(st), CHANGED)
                    _directory(self.r, fd)
                    names = []
                    # Never consult the filtered list API for emptiness.
                    with os.scandir(fd) as entries:
                        for e in entries:
                            _require(pending + item_count < MAX_ITEMS, LIMIT)
                            _safe_leaf(e.name)
                            names.append(e.name)
                            pending += 1
                            if len(names) % 64 == 0:
                                self._tick()
                    for child in sorted(names):
                        pending -= 1
                        visit(fd, child, virtual + "/" + child)
                    _require(_record(os.fstat(fd)) == _record(st), CHANGED)
                finally:
                    os.close(fd)
            else:
                # Existing Reader policy checks ownership, special modes,
                # links, executable signatures and the current file version.
                self.r.existing(parent, name, R.version(st))
                count["files"] += 1
                count["bytes"] += st.st_size
                _require(count["bytes"] <= R.MAX_NUM, LIMIT)
            _require(_record(self.r.inspect(parent, name, before.st_dev)) == _record(st), CHANGED)
            _require(_record(os.fstat(parent)) == _record(before), CHANGED)
            entry = (virtual, _identity(before), _record(st), is_directory)
            digest.update(R.encode(entry).encode())
            order.append(entry)

        with self.r.parent(path) as (parent, name):
            visit(parent, name, path)
            self.r.check_parent(parent, path)
        self._tick()
        self._root(root)
        description = dict(label=parts[-1], paths=[actual], fingerprint=digest.hexdigest(),
                           kind="directory" if order[-1][3] else "file", **count)
        return description, order

    def preview(self, path, expected_version):
        try:
            return self._scan(path, expected_version)[0]
        except _Revoked as exc:
            raise exc.__cause__ from None
        except (R.Refused, OSError, UnicodeError) as exc:
            raise _translate(exc) from None

    def apply(self, path, expected_version, preview):
        count = dict(files=0, directories=0, bytes=0)
        try:
            current, order = self._scan(path, expected_version)
            _require(type(preview) is dict and current == preview, CHANGED)
            root = path.split("/", 1)[0]
            revisions = {v: marker for v, _, marker, directory in order if directory}
            for virtual, parent_id, initial, directory in order:
                self._tick()
                parent_name = virtual.rsplit("/", 1)[0]
                marker = revisions[virtual] if directory else initial
                with self.r.parent(virtual) as (fd, leaf):
                    _require(_identity(os.fstat(fd)) == parent_id, CHANGED)
                    _directory(self.r, fd)
                    # Includes the normal reader's own empty-directory check.
                    st = self.r.existing(fd, leaf, marker[1])
                    _require(_record(st) == marker, CHANGED)
                    self._tick()
                    self._root(root)
                    self.r.check_parent(fd, virtual)
                    _directory(self.r, fd)
                    parent_st = os.fstat(fd)
                    if parent_name in revisions:
                        _require(_record(parent_st) == revisions[parent_name], CHANGED)
                    last = self.r.inspect(fd, leaf, parent_st.st_dev)
                    _require(_record(last) == marker, CHANGED)
                    # No alternate path, overwrite, shell, or force fallback.
                    if directory:
                        os.rmdir(leaf, dir_fd=fd)
                        count["directories"] += 1
                    else:
                        os.unlink(leaf, dir_fd=fd)
                        count["files"] += 1
                        count["bytes"] += last.st_size
                    if parent_name in revisions:
                        revisions[parent_name] = _record(os.fstat(fd))
            return dict(ok=True, permanent=True, **count)
        except _Revoked as exc:
            raise exc.__cause__ from None
        except (PurgeError, R.Refused, OSError, UnicodeError) as exc:
            failure = _translate(exc)
            if count["files"] or count["directories"]:
                return dict(ok=False, code="PARTIAL", permanent=True,
                            error="仅部分项目已永久移除，操作已停止。请核对剩余项目。", **count)
            raise failure from None
