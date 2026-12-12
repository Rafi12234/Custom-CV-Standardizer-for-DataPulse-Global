"""Local-first web interface. One worker shares the existing Gemini key pool."""
import base64
import binascii
import io
import os
import json
import re
import secrets
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import RLock
from urllib.parse import quote

import fitz
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles

from app import config
from app.gemini_parser import parse_cv
from app.pdf_generator import generate_individual_pdf

WEB = Path(__file__).resolve().parent.parent / "web"
RENDER_HOST = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
CLOUD = bool(RENDER_HOST or os.getenv("RENDER") == "true")
WEB_USERNAME = os.getenv("CV_WEB_USERNAME", "datapulse")
WEB_PASSWORD = os.getenv("CV_WEB_PASSWORD", "")
if CLOUD and (not RENDER_HOST or len(WEB_PASSWORD) < 16):
    raise RuntimeError("Set CV_WEB_PASSWORD (at least 16 characters) and use Render's external hostname.")
MAX_FILES = 20
MAX_FILE_BYTES = (5 if CLOUD else 10) * 1024 * 1024
MAX_BATCH_BYTES = (20 if CLOUD else 60) * 1024 * 1024
MAX_OUTPUT_BYTES = (20 if CLOUD else 80) * 1024 * 1024
MAX_JOBS = 2 if CLOUD else 6
TTL = 1800 if CLOUD else 3600
COOKIE = "cv_workspace"
LOCK = RLock()
JOBS = {}
EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cv-web")
app = FastAPI(title="DataPulse CV Studio", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[RENDER_HOST] if CLOUD else ["127.0.0.1", "localhost", "testserver"])
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.middleware("http")
async def security_headers(request, call_next):
    if WEB_PASSWORD and request.url.path != "/health":
        authorization = request.headers.get("authorization", "")
        try:
            scheme, encoded = authorization.split(" ", 1)
            if scheme.lower() != "basic":
                raise ValueError("Unsupported authorization scheme")
            username, password = base64.b64decode(encoded, validate=True).decode("utf-8").split(":", 1)
            valid = secrets.compare_digest(username.encode(), WEB_USERNAME.encode()) & secrets.compare_digest(password.encode(), WEB_PASSWORD.encode())
        except (ValueError, UnicodeError, binascii.Error):
            valid = False
        if not valid:
            return Response("Authentication required.", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="DataPulse CV Studio", charset="UTF-8"', "Cache-Control": "no-store"})
    if request.method == "POST" and request.url.path == "/api/jobs":
        length = request.headers.get("content-length")
        if length is None or not length.isdecimal():
            return Response("Upload length required.", status_code=411)
        if int(length) > MAX_BATCH_BYTES + 1024 * 1024:
            return Response("Upload too large.", status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-src 'self' blob:; "
        "frame-ancestors 'self'; object-src 'none'; base-uri 'none'; form-action 'self'"
    )
    if CLOUD:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.get("/health")
def health():
    return {"status": "ok"}


def prune():
    now = time.monotonic()
    for job_id, job in list(JOBS.items()):
        if job["state"] == "done" and now - job["finished"] >= TTL:
            del JOBS[job_id]


def owner(request):
    value = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise HTTPException(403, "Open the application home page first.")
    return value


def lookup(request, job_id):
    token = owner(request)
    with LOCK:
        prune()
        job = JOBS.get(job_id)
        if job is None or job["owner"] != token:
            raise HTTPException(404, "Batch not found or expired.")
        return job


def safe_name(name):
    name = (name or "document.pdf").replace("\\", "/").split("/")[-1]
    stem = re.sub(r"[^\w .-]", "_", Path(name).stem).strip(" .")[:80] or "document"
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", stem):
        stem = "_" + stem
    return stem + ".pdf"


def log_event(job, message):
    # Parser log messages contain only retry state, key numbers and source filenames.
    text = str(message)
    for key in config.GEMINI_API_KEYS:
        text = text.replace(key, "[redacted]")
    with LOCK:
        job["logs"].append(text[:500])
        job["logs"] = job["logs"][-120:]


def friendly_error(exc):
    text = str(exc).lower()
    if "no usable gemini credentials" in text:
        return "No usable AI credentials remain. Check the server configuration."
    if "quota is 0" in text or "quota_limit_value" in text and "'0'" in text:
        return "Gemini project has zero quota. Check the assigned API project."
    if any(word in text for word in ("429", "resource_exhausted", "rate limit", "quota")):
        return "Gemini quota or rate limit reached. Retry when quota is available."
    if any(word in text for word in ("401", "403", "api_key_invalid", "api key")):
        return "Gemini credential or permission error. Check your API configuration."
    if any(word in text for word in ("503", "504", "timeout", "unavailable")):
        return "Gemini service temporarily unavailable. Try again later."
    return "Could not process this CV. Check its PDF format and server configuration."


def process_job(job, sources):
    with LOCK:
        job["state"] = "processing"
    log_event(job, "Batch started. Documents are processed sequentially.")
    try:
        with tempfile.TemporaryDirectory(prefix="cv-studio-") as tmp:
            root = Path(tmp)
            for index, (name, data) in enumerate(sources):
                item = job["items"][index]
                with LOCK:
                    item["state"] = "processing"
                log_event(job, f"Analyzing {name}")
                try:
                    folder = root / str(index)
                    folder.mkdir()
                    source = folder / name
                    source.write_bytes(data)
                    cv = parse_cv(source, log=lambda message: log_event(job, message))
                    log_event(job, "Generating branded PDF...")
                    result = generate_individual_pdf(cv, output_folder=folder / "output")
                    if result.stat().st_size + job["output_size"] > MAX_OUTPUT_BYTES:
                        raise ValueError("Batch output is too large.")
                    pdf = result.read_bytes()
                    with LOCK:
                        item.update(state="done", candidate=cv.get("candidate_name", "Unknown"),
                                    output=result.name, pdf=pdf, cv=cv)
                        job["output_size"] += len(pdf)
                    log_event(job, f"Completed {name}")
                except Exception as exc:
                    with LOCK:
                        item.update(state="failed", error=friendly_error(exc))
                    log_event(job, f"Failed: {name} — {item['error']}")
    except Exception:
        with LOCK:
            for item in job["items"]:
                if item["state"] not in ("done", "failed"):
                    item.update(state="failed", error="Batch processing interrupted.")
    finally:
        with LOCK:
            job["state"] = "done"
            job["finished"] = time.monotonic()
        log_event(job, "Batch finished. Downloads are ready.")


@app.get("/")
def index(request: Request):
    response = FileResponse(WEB / "index.html")
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        response.set_cookie(COOKIE, secrets.token_urlsafe(32), httponly=True,
                            samesite="strict", secure=CLOUD or request.url.scheme == "https")
    return response


@app.get("/api/config")
def settings(request: Request):
    owner(request)
    return {"model": config.GEMINI_MODEL, "key_count": len(config.GEMINI_API_KEYS),
            "max_files": MAX_FILES, "max_file_mb": MAX_FILE_BYTES // (1024 * 1024),
            "max_batch_mb": MAX_BATCH_BYTES // (1024 * 1024)}


@app.post("/api/jobs", status_code=202)
async def start(request: Request, files: list[UploadFile] = File(...), consent: bool = Form(False)):
    token = owner(request)
    if request.headers.get("X-CV-Workspace") != "1":
        raise HTTPException(403, "Invalid upload request.")
    if not consent:
        raise HTTPException(400, "Confirm the document processing notice first.")
    if not config.GEMINI_API_KEYS:
        raise HTTPException(503, "Configure GEMINI_API_KEY in .env and restart the server.")
    if not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(400, f"Choose between 1 and {MAX_FILES} PDFs.")
    sources = []
    total = 0
    try:
        for upload in files:
            if not (upload.filename or "").lower().endswith(".pdf"):
                raise HTTPException(400, "Only PDF files are accepted.")
            data = await upload.read(MAX_FILE_BYTES + 1)
            total += len(data)
            if len(data) > MAX_FILE_BYTES or total > MAX_BATCH_BYTES:
                raise HTTPException(413, "Upload exceeds the per-file or batch size limit.")
            name = safe_name(upload.filename)
            try:
                with fitz.open(stream=data, filetype="pdf") as doc:
                    if not doc.is_pdf or doc.needs_pass or not 1 <= doc.page_count <= 50:
                        raise ValueError("Unsupported PDF")
            except Exception:
                raise HTTPException(400, f"{name} is invalid, password-protected or over 50 pages.")
            sources.append((name, data))
    finally:
        for upload in files:
            await upload.close()
    with LOCK:
        prune()
        if any(j["owner"] == token and j["state"] != "done" for j in JOBS.values()):
            raise HTTPException(409, "A batch is already running in this workspace.")
        # Keep at most one completed batch per browser workspace.
        for old_id, old in list(JOBS.items()):
            if old["owner"] == token and old["state"] == "done":
                del JOBS[old_id]
        if len(JOBS) >= MAX_JOBS:
            raise HTTPException(429, "Server is busy. Try again after a batch expires.")
        job_id = secrets.token_urlsafe(24)
        job = {"owner": token, "state": "queued", "logs": ["Batch queued."],
               "items": [{"name": name, "state": "pending"} for name, _ in sources],
               "output_size": 0, "finished": None}
        JOBS[job_id] = job
        EXECUTOR.submit(process_job, job, sources)
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def status(request: Request, job_id: str):
    job = lookup(request, job_id)
    with LOCK:
        items = [{k: v for k, v in item.items() if k not in ("pdf", "cv")}
                 for item in job["items"]]
        return {"state": job["state"], "items": items, "logs": list(job["logs"])}


def attachment(data, filename, media, inline=False):
    disposition = "inline" if inline else "attachment"
    return Response(data, media_type=media, headers={
        "Content-Disposition": disposition + "; filename*=UTF-8''" + quote(filename, safe="")
    })


@app.get("/api/jobs/{job_id}/pdf/{index}")
def pdf(request: Request, job_id: str, index: int, preview: bool = False):
    job = lookup(request, job_id)
    with LOCK:
        if index < 0 or index >= len(job["items"]):
            raise HTTPException(404, "Document not found.")
        item = job["items"][index]
        if item["state"] != "done":
            raise HTTPException(404, "Document not ready.")
        return attachment(item["pdf"], item["output"], "application/pdf", preview)


@app.get("/api/jobs/{job_id}/json")
def json_download(request: Request, job_id: str):
    job = lookup(request, job_id)
    with LOCK:
        if job["state"] != "done":
            raise HTTPException(409, "Batch is not finished.")
        data = [item["cv"] for item in job["items"] if item["state"] == "done"]
    return attachment(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"),
                      "all_cvs.json", "application/json")


@app.get("/api/jobs/{job_id}/zip")
def zip_download(request: Request, job_id: str):
    job = lookup(request, job_id)
    with LOCK:
        if job["state"] != "done":
            raise HTTPException(409, "Batch is not finished.")
        items = [item for item in job["items"] if item["state"] == "done"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, item in enumerate(items, 1):
            archive.writestr(f"{index:02d}_{item['output']}", item["pdf"])
        archive.writestr("all_cvs.json", json.dumps([i["cv"] for i in items],
                                                  ensure_ascii=False, indent=2))
    return attachment(buffer.getvalue(), "standardized_cvs.zip", "application/zip")


@app.delete("/api/jobs/{job_id}", status_code=204)
def remove(request: Request, job_id: str):
    if request.headers.get("X-CV-Workspace") != "1":
        raise HTTPException(403, "Invalid request.")
    job = lookup(request, job_id)
    with LOCK:
        if job["state"] != "done":
            raise HTTPException(409, "Wait for the running batch to finish.")
        JOBS.pop(job_id, None)
    return Response(status_code=204)
