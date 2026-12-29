"""Single-worker local dashboard. No mail credentials or send endpoint."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json, re, csv, io
from workflow import research, qualify, compose, review
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from threading import Thread
import os, secrets

WEBHOOK=os.getenv('N8N_WEBHOOK','http://127.0.0.1:5678/webhook/signal')
BIND=os.getenv('BIND','127.0.0.1')
callbacks={}
class Worker(BaseHTTPRequestHandler):
    """Only reachable on the container network or loopback. One PDF at a time."""
    def do_POST(self):
        try:
            task={'/research':research,'/qualify':qualify,'/draft':compose}[self.path]
            n=int(self.headers['Content-Length'])
            if not 0<n<2000000: raise ValueError('Payload too large')
            data=json.loads(self.rfile.read(n))
            token=data.pop('_run',None)
            emit=callbacks.get(token,lambda entry:None)
            result=task(data,emit)
            if token: result['_run']=token
            raw=json.dumps(result).encode()
            self.send_response(200)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except Exception as exc:
            self.send_error(400,str(exc)[:140])

def execute(data,emit):
    token=secrets.token_hex(16)
    callbacks[token]=emit
    try:
        req=Request(WEBHOOK,json.dumps(dict(data,_run=token)).encode(),{'Content-Type':'application/json'})
        with urlopen(req,timeout=220) as response:
            result=json.load(response)
        if result.pop('_run',None)!=token or result.get('status') not in ('Hold','Review'):
            raise ValueError('Unexpected n8n response. Verify the published workflow.')
        return result
    finally:
        callbacks.pop(token,None)

from research import ROOT, contacts
from pathlib import Path

HISTORY = Path(os.getenv("HISTORY",ROOT / "history"))
HISTORY.mkdir(exist_ok=True)


def file_for(key):
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Invalid run")
    return HISTORY / (key + ".json")


def save(run):
    path = file_for(run["id"])
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(run, ensure_ascii=False, indent=2))
    temp.replace(path)


class Handler(BaseHTTPRequestHandler):
    def send(self, obj, kind="application/json", code=200):
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            return self.send(
                (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8"
            )
        if self.path == "/contacts":
            return self.send(contacts())
        if self.path == "/history":
            rows = []
            for f in sorted(
                HISTORY.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
            ):
                run = json.loads(f.read_text())
                rows.append(
                    {k: run[k] for k in ["id", "created", "prospect", "status"]}
                )
            return self.send(rows)
        if re.fullmatch("/history/[a-f0-9]{32}", self.path):
            path = file_for(self.path.split("/")[-1])
            if path.is_file():
                return self.send(path.read_bytes())
        self.send_error(404)

    def do_POST(self):
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host")
        if (
            urlsplit(self.headers.get("Origin", "")).netloc != host
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n < 300000:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(n))
            if self.path == "/import":
                rows = list(csv.DictReader(io.StringIO(data["csv"].lstrip("\ufeff"))))
                if not rows or not set(contacts()[0]) <= set(rows[0]):
                    raise ValueError(
                        "Use the four column headers in examples.csv."
                    )
                return self.send(rows[:1000])
            if self.path == "/review":
                run = review(json.loads(file_for(data["id"]).read_text()), data)
                save(run)
                return self.send(run)
            if self.path != "/run":
                return self.send_error(404)
        except Exception as e:
            return self.send(dict(error=str(e)), code=400)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()

        def emit(obj):
            self.wfile.write((json.dumps(obj) + "\n").encode())
            self.wfile.flush()

        try:
            emit(dict(stage="n8n",text="Calling the published workflow"))
            run = execute(data, emit)
            save(run)
            emit({"run": run})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            emit(dict(error=str(e)))


if __name__ == "__main__":
    worker=HTTPServer((BIND,8771),Worker)
    Thread(target=worker.serve_forever,daemon=True).start()
    with HTTPServer((BIND,8780), Handler) as server:
        print("Signal · http://127.0.0.1:8780", flush=True)
        server.serve_forever()
