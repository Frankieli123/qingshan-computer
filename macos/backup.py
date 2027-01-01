"""Explicit, foreground-only user-configured backup for Qingshan 3.1.0.

The owner must select this transport locally and then approve the matching
request through their own authenticated SSH-WEB connection. No key, ticket,
file path or file contents are printed or saved by this module.
"""
import http.client
import json
import re
import ssl
import time
import socket
import threading

_HOST = None  # Provided by the local owner, only in the read-only backup mode.
_ROUTES = ("request", "wait", "cancel", "poll", "result", "close")
_INVALID = "自有备用返回的信息不完整，请重新申请。"


_pending=None
_cancel=threading.Event()

def interrupt():
    _cancel.set()
    active=_pending
    if active is not None:
        try:
            if active.sock:
                active.sock.shutdown(socket.SHUT_RDWR)
        except (AttributeError,OSError):
            pass


class _Stopped(Exception):
    pass


def _matches(value, regex):
    return isinstance(value, str) and re.fullmatch(regex, value) is not None


def _post(route, token=None, body=None):
    global _pending
    if route not in _ROUTES:
        raise _Stopped(_INVALID)
    headers = {"Origin": "https://" + _HOST, "Content-Type": "application/json"}
    if route != "request":
        size = 43 if route in ("wait", "cancel") else 32
        if not _matches(token, r"[A-Za-z0-9_-]{%d}" % size):
            raise _Stopped(_INVALID)
        headers["Authorization"] = "Bearer " + token
    payload = json.dumps(body or {}, ensure_ascii=False, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    if len(payload) > 1048576:
        raise _Stopped("返回内容过大，已停止备用连接。")
    # Direct TLS with system trust. No redirection, proxy or TLS key log.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_default_certs()
    timeout = 35 if route == "poll" else 4 if route in ("close", "cancel") else 12
    conn = http.client.HTTPSConnection(_HOST, timeout=timeout, context=ctx)
    try:
        if route not in ("cancel","close"):
            _pending=conn
            if _cancel.is_set():
                raise _Stopped("已取消备用连接。")
        conn.request("POST", "/device/" + route, body=payload, headers=headers)
        res = conn.getresponse()
        if res.status in (401, 403, 410):
            raise _Stopped("自有备用连接已过期，请重新申请。")
        if res.status == 409:
            raise _Stopped("备用连接已存在或任务已结束，请断开原连接后重新申请。")
        if res.status == 429:
            raise _Stopped("自有备用请求较多，请稍后再试。")
        if res.status != 200:
            raise _Stopped("自有网关没有接受请求，请稍后再试。")
        raw = res.read(65537)
        if len(raw) > 65536:
            raise _Stopped(_INVALID)
        reply = json.loads(raw.decode("utf-8"))
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            raise _Stopped(_INVALID)
        return reply
    finally:
        _pending=None
        conn.close()


def _dispatch(job, call):
    # This channel never handles a browser viewer, a peer or a write.
    op = job.get("op")
    if op == "fs-list":
        name, keys = "mac_list", {"path", "start"}
    elif op == "fs-read":
        name, keys = "mac_read", {"path", "offset", "version", "format"}
    else:
        name, keys = None, set()
    if not name or set(job) - (keys | {"id", "op"}) or not isinstance(job.get("path"), str):
        return {"ok": False, "code": "DENIED", "error": "仅支持本人只读文件请求"}
    return call(name, {k: job[k] for k in keys if k in job})


def run(count, call, active, say):
    """Block until revoked, interrupted or disconnected. Never retry a file job."""
    if type(count) is not int or not 1 <= count <= 8 or not active():
        return
    token = ticket = None
    try:
        req = _post("request", body={"target_id": "mac", "writable": False,
                                     "folders": count, "client": "native"})
        ticket, ref = req.get("ticket"), req.get("reference")
        if not _matches(ticket, r"[A-Za-z0-9_-]{43}") or not _matches(ref, r"[A-F0-9]{10}"):
            raise _Stopped(_INVALID)
        if not active():
            return
        say("未授权。若同意通过自有传输文件，请在 10 分钟内将下行发到你自己的晴山 SSH-WEB 对话。")
        say(f"请确认接入我的 Mac 本地版，申请编号 {ref}，{count} 个文件夹，只读。")
        deadline = time.monotonic() + 600
        while active() and time.monotonic() < deadline:
            if _cancel.wait(3):
                return
            if not active() or time.monotonic() >= deadline:
                break
            reply = _post("wait", ticket)
            if reply.get("pending") is True:
                continue
            if not _matches(reply.get("token"), r"[A-Za-z0-9_-]{32}"):
                raise _Stopped(_INVALID)
            token = reply["token"]
            break
        if not active():
            return
        if token is None or time.monotonic() >= deadline:
            raise _Stopped("备用申请已超时，请重新申请。")
        say("自有备用已连接 · 只读。点按「停止共享」可撤销。")
        while active():
            started = time.monotonic()
            job = _post("poll", token).get("job")
            if not active():
                return
            if job is None:
                continue
            if (not isinstance(job, dict) or not _matches(job.get("id"), r"[A-Za-z0-9_-]{32}")
                    or time.monotonic() - started > 45):
                raise _Stopped(_INVALID)
            result = _dispatch(job, call)
            if not active():
                return
            if time.monotonic() - started > 45:
                raise _Stopped("请求已超时，未发送文件。")
            _post("result", token, {"id": job["id"], "result": result})
            say("自有备用 · 已响应只读请求" if result.get("ok") is True else "自有备用 · 请求未完成")
            del result
    except _Stopped as exc:
        say(str(exc))
    except ssl.SSLError:
        say("无法验证自有网关的 HTTPS 连接，已停止。")
    except (OSError, http.client.HTTPException):
        say("自有备用网络连接中断，请检查网络后重新申请。")
    except (TypeError, ValueError, RecursionError):
        say(_INVALID)
    finally:
        try:
            if token:
                _post("close", token)
            elif ticket:
                _post("cancel", ticket)
        except Exception:
            # The local loop is over even if the gateway cannot be reached.
            pass
