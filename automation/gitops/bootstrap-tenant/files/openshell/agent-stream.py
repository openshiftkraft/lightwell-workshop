#!/usr/bin/env python3
"""Follow an OpenCode server's event stream and print what the agent does, one JSON line each,
prefixed for the run's log: the prompts, the agent's text and thinking, each tool call (started,
then done or failed, with a short excerpt of its output), and when the session goes idle.

Runs next to the agent inside the sandbox, on loopback only: it ends when its parent (the agent's
script) ends. Usage: agent-stream.py [base-url] [prefix]

The stream only carries what happens after it connects, and the server may answer it late (the first
prompt is often sent before): each time it connects, the messages of the sessions so far are read
first (GET /session, /session/{id}/message), those from before this script started skipped (a resumed
session's history), each line timed by its message.
"""
import base64
import json
import os
import sys
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("OPENCODE_BASE_URL", "http://127.0.0.1:4096")
PREFIX = sys.argv[2] if len(sys.argv) > 2 else "AGENT "
MAX_TEXT, MAX_OUT = 2000, 600
PARENT = os.getppid()
START_MS = int(time.time() * 1000) - 5000  # older messages belong to a resumed session's history
AT = None  # the time to print instead of now (a message read after the fact)


def emit(kind, text, **extra):
    line = {"at": AT or time.strftime("%H:%M:%S", time.gmtime()), "kind": kind, "text": text}
    line.update({k: v for k, v in extra.items() if v not in (None, "")})
    sys.stdout.write(PREFIX + json.dumps(line, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def cut(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[:n] + " …"


def summary(tool, inp):
    """A tool call in one line: its command, file or pattern."""
    if not isinstance(inp, dict):
        return ""
    for k in ("command", "filePath", "path", "pattern", "url", "query", "description", "name"):
        if inp.get(k):
            return str(inp[k])
    return json.dumps(inp, ensure_ascii=False)[:200]


roles = {}     # message id -> role
said = set()   # parts already printed (text, reasoning), by id
tools = {}     # tool part id -> last status printed
waiting = {}   # message id -> text parts seen before their message said whose it is


def handle(e):
    t, p = e.get("type"), e.get("properties") or {}
    if t == "message.updated":
        info = p.get("info") or {}
        roles[info.get("id")] = info.get("role")
        for part in waiting.pop(info.get("id"), []):
            handle({"type": "message.part.updated", "properties": {"part": part}})
    elif t == "message.part.updated":
        part = p.get("part") or {}
        pid, kind = part.get("id"), part.get("type")
        if kind == "text" and part.get("messageID") not in roles:
            waiting.setdefault(part.get("messageID"), []).append(part)  # whose: the prompt, or the agent's
            return
        if kind in ("text", "reasoning") and (part.get("time") or {}).get("end") and pid not in said:
            said.add(pid)
            if part.get("synthetic"):
                return
            role = roles.get(part.get("messageID"))
            emit("prompt" if role == "user" else "thinking" if kind == "reasoning" else "agent",
                 cut(part.get("text"), MAX_TEXT))
        elif kind == "text" and roles.get(part.get("messageID")) == "user" and pid not in said:
            said.add(pid)  # a prompt carries no end time
            emit("prompt", cut(part.get("text"), MAX_TEXT))
        elif kind == "tool":
            st = part.get("state") or {}
            status = st.get("status")
            if status in ("pending", None) or tools.get(pid) == status:
                return
            tools[pid] = status
            name, what = part.get("tool"), summary(part.get("tool"), st.get("input"))
            tm = st.get("time") or {}
            secs = round((tm["end"] - tm["start"]) / 1000, 1) if tm.get("end") and tm.get("start") else None
            if status == "running":
                emit("tool", what, tool=name, state="running")
            elif status == "completed":
                meta = st.get("metadata") or {}
                emit("tool", what, tool=name, state="done", exit=meta.get("exit"), seconds=secs,
                     output=cut(st.get("output"), MAX_OUT))
            elif status == "error":
                emit("tool", what, tool=name, state="failed", seconds=secs, output=cut(st.get("error"), MAX_OUT))
        elif kind == "step-finish":
            tk = part.get("tokens") or {}
            if tk.get("total"):
                emit("step", f"{tk.get('input', 0)} tokens in, {tk.get('output', 0)} out")
    elif t == "session.idle":
        emit("idle", "the agent is idle")
    elif t == "session.error":
        err = (p.get("error") or {})
        emit("error", cut(str((err.get("data") or {}).get("message") or err.get("name") or err), MAX_OUT))


def get(path, headers):
    h = {k: v for k, v in headers.items() if k != "Accept"}
    with urllib.request.urlopen(urllib.request.Request(BASE + path, headers=h), timeout=10) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def backfill(headers):
    """Print what the sessions said before the stream connected (each part once: said/tools)."""
    global AT
    try:
        sessions = get("/session", headers)
    except Exception:
        return
    for s in sessions if isinstance(sessions, list) else []:
        if ((s.get("time") or {}).get("updated") or 0) < START_MS:
            continue
        try:
            msgs = get("/session/%s/message" % s.get("id"), headers)
        except Exception:
            continue
        for m in msgs if isinstance(msgs, list) else []:
            info, parts = m.get("info") or {}, m.get("parts") or []
            created = (info.get("time") or {}).get("created") or 0
            if created < START_MS:  # history: never print it, nor its later updates
                said.update(p.get("id") for p in parts)
                tools.update({p.get("id"): (p.get("state") or {}).get("status") for p in parts if p.get("type") == "tool"})
                continue
            AT = time.strftime("%H:%M:%S", time.gmtime(created / 1000))
            try:
                handle({"type": "message.updated", "properties": {"info": info}})
                for part in parts:
                    handle({"type": "message.part.updated", "properties": {"part": part}})
            finally:
                AT = None


def alive():
    return os.getppid() == PARENT


def main():
    headers = {"Accept": "text/event-stream"}
    user, pw = os.environ.get("OPENCODE_SERVER_USERNAME"), os.environ.get("OPENCODE_SERVER_PASSWORD")
    if user and pw:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
    while alive():
        try:
            with urllib.request.urlopen(urllib.request.Request(BASE + "/event", headers=headers), timeout=60) as r:
                backfill(headers)  # what was said before this connection
                for raw in r:
                    if not alive():
                        return
                    line = raw.decode("utf-8", "replace").strip()
                    if line.startswith("data:"):
                        try:
                            handle(json.loads(line[5:].strip()))
                        except (ValueError, KeyError, TypeError):
                            pass
        except Exception:
            time.sleep(1)  # not serving yet, or the stream ended: retry while the agent runs


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
