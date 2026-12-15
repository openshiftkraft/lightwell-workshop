"""An OpenCode session (opencode export JSON) as Markdown: what the agent was told, what it thought,
what it ran and what came back. Runs in the agent's sandbox (adapt-plan); stdout is the document.

  python3 transcript.py session.json [run] [mode]

Long tool outputs are cut (the full session stays in the sandbox, /sandbox/.local/share/opencode);
the whole document stays under ConfigMap size.
"""
import json
import re
import sys
from datetime import datetime, timezone

MAX_TOTAL = 900_000
MAX_TEXT = 12_000
MAX_TOOL = 4_000


def cut(s, n):
    s = s if isinstance(s, str) else json.dumps(s, indent=1, ensure_ascii=False)
    s = s.rstrip()
    return s if len(s) <= n else s[:n] + f"\n… ({len(s) - n} more characters)"


def when(ms):
    try:
        return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError, OSError):
        return ""


def fence(s, lang=""):
    tick = "````" if "```" in s else "```"
    return f"{tick}{lang}\n{s}\n{tick}"


def main():
    data = json.load(open(sys.argv[1]))
    run = sys.argv[2] if len(sys.argv) > 2 else ""
    mode = sys.argv[3] if len(sys.argv) > 3 else ""
    info = data.get("info") or {}
    messages = data.get("messages") or []
    out = []
    title = info.get("title") or "Agent session"
    out.append(f"# {title}")
    created = when((info.get("time") or {}).get("created"))
    models = sorted({(m.get("info") or {}).get("modelID", "") for m in messages} - {""})
    tokens_in = tokens_out = 0
    tools = 0
    for m in messages:
        t = (m.get("info") or {}).get("tokens") or {}
        tokens_in += t.get("input") or 0
        tokens_out += t.get("output") or 0
        tools += sum(1 for p in m.get("parts") or [] if p.get("type") == "tool")
    out.append("")
    out.append("| | |\n|---|---|")
    for k, v in [("Run", run), ("Mode", mode), ("Started", created), ("Model", ", ".join(models)),
                 ("Messages", str(len(messages))), ("Tool calls", str(tools)),
                 ("Tokens", f"{tokens_in} in, {tokens_out} out" if tokens_in or tokens_out else "")]:
        if v:
            out.append(f"| {k} | {v} |")
    for m in messages:
        mi = m.get("info") or {}
        role = mi.get("role", "")
        head = "Prompt" if role == "user" else "Agent"
        stamp = when((mi.get("time") or {}).get("created"))
        out.append(f"\n## {head}" + (f" · {stamp}" if stamp else ""))
        for p in m.get("parts") or []:
            kind = p.get("type")
            if kind == "text" and (p.get("text") or "").strip() and not p.get("synthetic"):
                out.append("")
                out.append(cut(p["text"], MAX_TEXT))
            elif kind == "reasoning" and (p.get("text") or "").strip():
                out.append("\n**Thinking**\n")
                out.append("> " + cut(p["text"], MAX_TEXT).replace("\n", "\n> "))
            elif kind == "tool":
                st = p.get("state") or {}
                status = st.get("status", "")
                label = st.get("title") or ""
                out.append(f"\n**Tool `{p.get('tool', '')}`** {status}" + (f": {label}" if label else ""))
                if st.get("input"):
                    out.append(fence(cut(st["input"], MAX_TOOL), "json"))
                result = st.get("output") if status == "completed" else st.get("error")
                if result:
                    out.append(fence(cut(result, MAX_TOOL)))
            elif kind == "patch" and p.get("files"):
                out.append("\n**Changed files:** " + ", ".join(f"`{f}`" for f in p["files"]))
        if role == "assistant" and mi.get("error"):
            out.append(f"\n**Error:** {cut(mi['error'], 2000)}")
    doc = "\n".join(out) + "\n"
    if len(doc) > MAX_TOTAL:
        doc = doc[:MAX_TOTAL] + "\n\n… (cut: the full session is in the sandbox)\n"
    # a tool's output may be binary (a downloaded jar): only text goes in the document
    doc = re.sub(r"[^\x09\x0a\x0d\x20-\x7e\xa0-\ud7ff\ue000-\ufffc\U00010000-\U0010ffff]", "", doc)
    sys.stdout.write(doc)


if __name__ == "__main__":
    main()
