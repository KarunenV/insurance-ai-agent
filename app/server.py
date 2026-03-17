"""
Flask local API server for the PDF Agent desktop app.
Endpoints:
  POST /upload       — receive PDF files, store in session
  POST /chat         — stream a response from Claude (SSE)
  GET  /session      — return current session state
  POST /clear        — clear conversation + PDFs
  GET  /health       — extension connectivity check
  POST /autofill     — given form fields JSON, return filled values
"""

from dotenv import load_dotenv
load_dotenv()
import os
import base64
import json
from pathlib import Path
from flask import Flask, request, jsonify, Response, send_from_directory
from flask_cors import CORS
import anthropic

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 4096

SYSTEM_QA = """You are a helpful document assistant. The user has shared one or more PDF documents.
Answer questions accurately based on the document content. Always cite which document or section
your answer comes from. If information is not in the documents, say so clearly."""

SYSTEM_FORM = """You are a form-filling assistant. The user wants help filling in an online form.
You have context from their PDF documents (e.g. CV, passport, contracts).
For each form field provided, return the best value from the documents.
Be concise — return only the value, no explanation, unless asked."""

# In-memory session (single user — desktop app)
session = {
    "pdfs": [],        # list of {name, b64}
    "history": [],     # Claude message history
}


def encode_pdf(file_storage) -> dict:
    data = file_storage.read()
    return {
        "name": file_storage.filename,
        "b64": base64.standard_b64encode(data).decode("utf-8"),
    }


def build_pdf_blocks(pdfs: list) -> list:
    blocks = []
    for pdf in pdfs:
        blocks.append({
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": pdf["b64"],
            },
            "cache_control": {"type": "ephemeral"},
        })
    return blocks


def create_app():
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, ".."))
    UI_DIR = os.path.join(PROJECT_ROOT, "ui")

    app = Flask(__name__, static_folder=UI_DIR, static_url_path="")
    CORS(app, origins=["http://127.0.0.1:5001", "chrome-extension://*", "moz-extension://*"])

    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

    # ── Serve UI ──────────────────────────────────────────────────────────────
    @app.route("/")
    def index():
        return app.send_static_file("index.html")

    # ── Health check (used by extension) ─────────────────────────────────────
    @app.route("/health")
    def health():
        return jsonify({"status": "ok", "pdfs": len(session["pdfs"])})

    # ── Upload PDFs ───────────────────────────────────────────────────────────
    @app.route("/upload", methods=["POST"])
    def upload():
        files = request.files.getlist("pdfs")
        if not files:
            return jsonify({"error": "No files received"}), 400
        added = []
        for f in files:
            if f.filename.lower().endswith(".pdf"):
                session["pdfs"].append(encode_pdf(f))
                session["history"] = []   # reset conversation on new PDF
                added.append(f.filename)
        return jsonify({"added": added, "total": len(session["pdfs"])})

    # ── Clear session ─────────────────────────────────────────────────────────
    @app.route("/clear", methods=["POST"])
    def clear():
        session["pdfs"] = []
        session["history"] = []
        return jsonify({"ok": True})

    # ── Session state ─────────────────────────────────────────────────────────
    @app.route("/session")
    def get_session():
        return jsonify({
            "pdfs": [p["name"] for p in session["pdfs"]],
            "messages": len(session["history"]),
        })

    # ── Chat (SSE streaming) ──────────────────────────────────────────────────
    @app.route("/chat", methods=["POST"])
    def chat():
        body = request.get_json()
        user_text = body.get("message", "").strip()
        mode = body.get("mode", "qa")   # "qa" or "form"

        if not user_text:
            return jsonify({"error": "Empty message"}), 400
        if not session["pdfs"]:
            return jsonify({"error": "No PDFs loaded"}), 400

        system = SYSTEM_QA if mode == "qa" else SYSTEM_FORM

        # First turn: attach PDF blocks; subsequent turns: text only
        if not session["history"]:
            user_content = build_pdf_blocks(session["pdfs"]) + [
                {"type": "text", "text": user_text}
            ]
        else:
            user_content = user_text

        session["history"].append({"role": "user", "content": user_content})

        def generate():
            full_reply = ""
            with client.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=session["history"],
                betas=["pdfs-2024-09-25", "prompt-caching-2024-07-31"],
            ) as stream:
                for chunk in stream.text_stream:
                    full_reply += chunk
                    # Server-Sent Event format
                    yield f"data: {json.dumps({'token': chunk})}\n\n"

            session["history"].append({"role": "assistant", "content": full_reply})
            yield f"data: {json.dumps({'done': True})}\n\n"

        return Response(generate(), mimetype="text/event-stream",
                        headers={"X-Accel-Buffering": "no"})

    # ── Autofill (called by browser extension) ────────────────────────────────
    @app.route("/autofill", methods=["POST"])
    def autofill():
        """
        Receives: { fields: [{id, label, type, currentValue}] }
        Returns:  { filled: [{id, value}] }
        """
        body = request.get_json()
        fields = body.get("fields", [])
        if not fields:
            return jsonify({"error": "No fields provided"}), 400
        if not session["pdfs"]:
            return jsonify({"error": "No PDFs loaded in desktop app"}), 400

        fields_text = "\n".join(
            f"- id={f['id']} | label=\"{f['label']}\" | type={f['type']}"
            for f in fields
        )
        prompt = (
            "Below are form fields from a web page the user wants to fill in.\n"
            "Using the loaded PDF documents as the source of truth, return a JSON array "
            "like: [{\"id\": \"...\", \"value\": \"...\"}]\n"
            "Only include fields you can confidently fill. Return ONLY the JSON array, no other text.\n\n"
            f"Fields:\n{fields_text}"
        )

        user_content = build_pdf_blocks(session["pdfs"]) + [{"type": "text", "text": prompt}]

        response = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=SYSTEM_FORM,
            messages=[{"role": "user", "content": user_content}],
            betas=["pdfs-2024-09-25"],
        )

        raw = response.content[0].text.strip()
        # Strip markdown fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        try:
            filled = json.loads(raw)
        except json.JSONDecodeError:
            filled = []

        return jsonify({"filled": filled})

    return app
