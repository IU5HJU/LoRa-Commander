"""Crea il PDF di una guida: python3 tools/guida_pdf.py docs/centrale.md docs/centrale.pdf  (serve Firefox)."""
import base64
import html
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STYLE = """body { font: 11pt/1.45 'DejaVu Sans', sans-serif; color: #1a1c1e; margin: 0 }
h1 { font-size: 21pt; line-height: 1.2; color: #00629c; margin: 0 0 10pt } h2 { font-size: 14pt; color: #00629c; border-bottom: 1.5pt solid #cde5ff; padding-bottom: 3pt; margin: 20pt 0 8pt }
h1, h2 { break-after: avoid } p { margin: 7pt 0; orphans: 3; widows: 3 } li { margin: 3pt 0 } ul, ol { padding-left: 20pt; margin: 6pt 0 }
code { font: 9.5pt 'DejaVu Sans Mono', monospace; background: #eef1f5; padding: 1pt 3pt; border-radius: 3pt; overflow-wrap: anywhere }
pre { background: #eef1f5; border-left: 3pt solid #00629c; padding: 7pt 9pt; margin: 7pt 0; white-space: pre-wrap; break-inside: avoid } pre code { background: none; padding: 0; font-size: 8.8pt }
table { border-collapse: collapse; width: 100%; margin: 8pt 0; font-size: 10pt } th, td { border: .75pt solid #c3c7cf; padding: 5pt 7pt; text-align: left; vertical-align: top } td:first-child { min-width: 95pt }
th { background: #cde5ff } tr { break-inside: avoid } blockquote { background: #fff1d6; border-left: 3pt solid #c77700; margin: 8pt 0; padding: 5pt 10pt; break-inside: avoid }"""


def line(text):
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for part in parts:
        if part.startswith("`") and part.endswith("`") and len(part) > 1:
            out.append("<code>" + html.escape(part[1:-1]) + "</code>")
        else:
            part = re.sub(r"&lt;(https?://\S+?)&gt;", r'<a href="\1">\1</a>', html.escape(part, quote=False))
            out.append(re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", part))
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", "".join(out))


def page(text):
    out = []
    for block in _blocks(text):
        rows = block.split("\n")
        if block.startswith("```"):
            out.append("<pre><code>" + html.escape("\n".join(rows[1:-1])) + "</code></pre>")
        elif m := re.match(r"(#+) (.*)", block):
            out.append(f"<h{len(m[1])}>{line(m[2])}</h{len(m[1])}>")
        elif block.startswith("|"):
            cells = [[line(c.strip()) for c in r.strip("|").split("|")] for r in rows if not re.fullmatch(r"[|\- ]+", r)]
            out.append("<table>" + "".join("<tr>" + "".join(f"<{t}>{c}</{t}>" for c in r) + "</tr>" for t, r in zip(["th"] + ["td"] * len(cells), cells)) + "</table>")
        elif block.startswith("> "):
            out.append("<blockquote>" + line(" ".join(r[2:] for r in rows)) + "</blockquote>")
        elif m := re.match(r"(- |\d+\. )", block):
            items = re.split(r"\n(?=- |\d+\. )", block)
            tag = "ul" if m[1] == "- " else "ol"
            out.append(f"<{tag}>" + "".join("<li>" + line(re.sub(r"^(- |\d+\. )", "", i).replace("\n", " ")) + "</li>" for i in items) + f"</{tag}>")
        else:
            out.append("<p>" + line(" ".join(rows)) + "</p>")
    return "<!DOCTYPE html><html lang='it'><meta charset='utf-8'><title>" + html.escape(text.split("\n")[0].lstrip("# ")) + "</title><style>" + STYLE + "</style>" + "\n".join(together(out))


def together(blocks):
    """Un titolo sta sempre nella stessa pagina di ciò che lo segue."""
    out = []
    for block in blocks:
        if out and out[-1].startswith("<h2>"):
            block = '<div style="break-inside: avoid">' + out.pop() + block + "</div>"
        out.append(block)
    return out


def _blocks(text):
    block, code = [], False
    for row in text.split("\n") + [""]:
        if row.startswith("```"):
            if not code and block:
                yield "\n".join(block)
                block = []
            block.append(row)
            code = not code
            if not code:
                yield "\n".join(block)
                block = []
        elif code or row:
            block.append(row)
        elif block:
            yield "\n".join(block)
            block = []


def pdf(source: Path) -> bytes:
    """Firefox senza finestra, comandato con il suo protocollo Marionette."""
    cache = Path.home() / ".cache"
    with tempfile.TemporaryDirectory(dir=cache) as profile:
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        Path(profile, "user.js").write_text(f'user_pref("marionette.port", {port});\n')
        fox = subprocess.Popen(["firefox", "--headless", "--marionette", "--no-remote", "--profile", profile], env={**os.environ, "TMPDIR": str(cache)},
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(60):
                try:
                    sock = socket.create_connection(("127.0.0.1", port), 60)
                    break
                except OSError:
                    time.sleep(.5)
            stream = sock.makefile("rb")

            def answer():
                size = b""
                while (c := stream.read(1)) != b":":
                    size += c
                return json.loads(stream.read(int(size)))

            def ask(name, **args):
                data = json.dumps([0, 1, name, args]).encode()
                sock.sendall(str(len(data)).encode() + b":" + data)
                _, _, error, result = answer()
                if error:
                    raise RuntimeError(error)
                return result
            answer()
            ask("WebDriver:NewSession")
            ask("WebDriver:Navigate", url=source.as_uri())
            cm = {"top": 1.8, "bottom": 1.8, "left": 1.8, "right": 1.8}
            return base64.b64decode(ask("WebDriver:Print", page={"width": 21.0, "height": 29.7}, margin=cm, background=True, shrinkToFit=False)["value"])
        finally:
            fox.terminate()
            fox.wait(20)


if __name__ == "__main__":
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", dir=Path.home() / ".cache") as f:
        f.write(page(Path(sys.argv[1]).read_text(encoding="utf-8")))
        f.flush()
        Path(sys.argv[2]).write_bytes(pdf(Path(f.name)))
