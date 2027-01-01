"""Transport for the Mac client's optional private management center.

Only the local GUI reads or updates the Keychain. Binding and forgetting use a
separate short-lived child with anonymous input and output pipes. No remote
code, shell commands, operating system actions, or app management are accepted.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import re
import ssl
import sys
import time
import urllib.parse

SECRET = re.compile(r"[0-9A-Za-z_-]{43}")
RID = re.compile(r"[a-f0-9]{32}")
READ_ONLY = ("list", "read")
ACTIONS = READ_ONLY + ("write", "mkdir", "move", "delete", "restore")
MAX_REPLY = 390_000
MAX_RESPONSE = 400_000


class Rejected(Exception):
    pass


class Invalid(Exception):
    pass


class Disconnected(Exception):
    pass


def check(ok):
    if not ok:
        raise Invalid()


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def origin(text):
    check(isinstance(text, str) and 1 <= len(text) <= 320 and re.fullmatch(
        r"https://(?:[a-zA-Z0-9][a-zA-Z0-9.-]*|\[[0-9a-fA-F:]+\])(?::[0-9]{1,5})?/?", text))
    try:
        base = urllib.parse.urlsplit(text)
        check(base.hostname and base.port != 0)
        return base
    except ValueError:
        raise Invalid() from None


class Channel:
    def __init__(self, address):
        self.site = origin(address)
        self.context = ssl.create_default_context()

    def __call__(self, data, token=None):
        # No redirects, proxies from the environment, cookies, or plaintext fallback.
        payload = encode(data)
        check(len(payload) <= MAX_REPLY)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token is not None:
            check(isinstance(token, str) and SECRET.fullmatch(token))
            headers["Authorization"] = "Bearer " + token
        conn = http.client.HTTPSConnection(self.site.hostname, self.site.port or 443,
                                           timeout=3 if data["op"] == "pause" else 9,
                                           context=self.context)
        try:
            conn.request("POST", "/device", payload, headers)
            response = conn.getresponse()
            if response.status == 401:
                raise Rejected()
            if 500 <= response.status <= 599:
                raise Disconnected()
            check(response.status == 200 and response.headers.get_content_type() == "application/json")
            raw = response.read(MAX_RESPONSE + 1)
            check(len(raw) <= MAX_RESPONSE)
            result = json.loads(raw.decode("utf-8"))
            check(isinstance(result, dict) and result.get("ok") is True)
            return result
        except ssl.SSLError:
            raise Invalid() from None
        except (OSError, http.client.HTTPException):
            raise Disconnected() from None
        finally:
            conn.close()


def details(result):
    label = result["label"]
    check(type(result["writable"]) is bool and RID.fullmatch(result["id"])
          and isinstance(label, str) and label.isprintable() and 1 <= len(label) <= 32)
    return {k: result[k] for k in ("id", "writable", "label")}


def pair(cmd):
    connect = Channel(cmd["origin"])
    if cmd["op"] == "bind":
        check(re.fullmatch("[A-F0-9]{24}", cmd["code"]))
        info = connect(dict(op="bind", platform="mac", code=cmd["code"]))
        check(SECRET.fullmatch(info["binding"]))
        return dict(ok=True, binding=info["binding"], **details(info))
    check(cmd["op"] == "forget")
    try:
        connect(dict(op="forget"), cmd["binding"])
    except Rejected:
        # An unauthorized request alone cannot confirm server-side removal.
        return dict(ok=False)
    return dict(ok=True)


def receive(job, can_write, reader, tick, started):
    """Dispatch exactly one operation against the current reader's file API."""
    check(type(job) is dict and RID.fullmatch(job["id"]))
    op = job.get("action")
    args = job.get("args")
    ttl = job.get("ttl")
    if (op not in ACTIONS or type(args) is not dict or type(ttl) is not int or
            not 0 < ttl <= 300 or (op not in READ_ONLY and not can_write)):
        return dict(ok=False, error="denied")
    tick()
    if time.monotonic() - started + 2 >= ttl:
        return dict(ok=False, error="expired")
    result = reader.home_file(op, args)
    check(isinstance(result, dict) and type(result.get("ok")) is bool)
    return result


def share(ctx, session, scope, reader, emit, channel=None):
    """Resume a bound session. Only heartbeat and sign-in are retried."""
    post = channel or Channel(ctx["origin"])
    binding = ctx["binding"]
    check(SECRET.fullmatch(binding))
    expected = details(ctx)
    recent = {}
    token = None
    failures = 0
    online = False
    warned = False
    try:
        while True:
            scope.tick()
            try:
                if token is None or time.monotonic() >= renew_at:
                    try:
                        resumed = post(dict(op="resume"), binding)
                    except Rejected:
                        emit("error", "绑定已失效。请核对管理中心，忘记本机绑定后重新配对。")
                        return
                    check(details(resumed) == expected and SECRET.fullmatch(resumed["token"]))
                    lifetime = resumed["expires_in"]
                    check(type(lifetime) is int and 60 <= lifetime <= 3600)
                    renew_at = time.monotonic() + min(720, lifetime * .8)
                    token = resumed["token"]
                scope.tick()
                started = time.monotonic()
                job = post(dict(op="poll"), token)["job"]
                if not online:
                    writable = expected["writable"] and any(row["writable"] for row in session.roots)
                    emit("connected", "晴山管理中心已连接 · " + ("读写" if writable else "只读")
                         + ("。上一条回执未确认，请核对文件。" if warned else ""))
                    online = True
                if job is not None:
                    check(type(job) is dict and RID.fullmatch(job["id"]))
                    recent = {k: t for k, t in recent.items() if t > started - 600}
                    # Never repeat a delivered mutation when its receipt is lost.
                    if job["id"] in recent:
                        result = dict(ok=False, error="unverified")
                    else:
                        recent[job["id"]] = started
                        warned = True
                        result = receive(job, expected["writable"], reader, scope.tick, started)
                    msg = dict(op="reply", id=job["id"], result=result)
                    if len(encode(msg)) > MAX_REPLY:
                        msg["result"] = dict(ok=False, error="result_too_large")
                    scope.tick()
                    post(msg, token)
                    warned = False
                failures = 0
                session.wait(4)
            except (Rejected, Disconnected) as exc:
                online = False
                token = None
                if not session.reconnect and not isinstance(exc, Rejected):
                    emit("error", "管理中心连接中断，已关闭自动重连。请核对未完成的操作。")
                    return
                delay = (2, 5, 10, 20, 40, 60)[min(failures, 5)]
                failures += 1
                emit("retry", "管理中心连接中断，%d 秒后尝试重连。%s" % (
                    delay, "上次操作结果未知，请核对文件。" if warned else ""))
                # Keep refreshing only the existing local lease while offline.
                for _ in range(delay):
                    session.wait(1)
                    scope.tick()
    finally:
        session.revoke()
        if token:
            with contextlib.suppress(Exception):
                post(dict(op="pause"), token)


if __name__ == "__main__":
    # This child is used only for an explicit Pair or Forget click in the app.
    try:
        check(sys.platform == "darwin" and not sys.stdin.isatty() and not sys.stdout.isatty())
        data = pair(json.loads(sys.stdin.buffer.read(4096).decode("utf-8")))
    except Exception:
        data = {"ok": False}
    sys.stdout.buffer.write(encode(data))
