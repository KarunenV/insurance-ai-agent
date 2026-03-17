"""
PDF Q&A Agent - powered by Claude API
======================================
Features:
  - Load one or multiple PDF files
  - Multi-turn conversation with memory (ask follow-up questions)
  - Streaming responses (text appears as it's generated)
  - Form-filling assistant (detects form fields and helps populate them)
  - Prompt caching (saves tokens on repeated queries against the same PDF)

Usage:
  python agent.py                          # interactive mode
  python agent.py --pdf report.pdf         # pre-load a PDF
  python agent.py --pdf a.pdf --pdf b.pdf  # pre-load multiple PDFs
  python agent.py --mode form              # start in form-filling mode
"""

import os
import sys
import base64
import argparse
from pathlib import Path
from typing import Optional
import anthropic

# ── Configuration ─────────────────────────────────────────────────────────────

MODEL = "claude-sonnet-4-6"          # best balance of intelligence + speed
MAX_TOKENS = 4096
API_KEY = os.environ.get("ANTHROPIC_API_KEY")  # set this in your environment

# ── System prompts ─────────────────────────────────────────────────────────────

SYSTEM_QA = """You are a helpful document assistant. The user has shared one or \
more PDF documents with you. Your job is to:

1. Answer questions accurately based solely on the content in those documents.
2. Always cite which document (or page/section) the answer comes from.
3. If the answer cannot be found in the documents, say so clearly — do not guess.
4. Keep answers concise but complete. Use bullet points when listing multiple items.
"""

SYSTEM_FORM = """You are a form-filling assistant. The user has shared a PDF that \
contains a form (application, contract, questionnaire, etc.). Your job is to:

1. First, identify and list ALL fields in the form (field name + type + whether required).
2. Then, for each field, ask the user for the value if not already provided.
3. Once you have all values, present a clean summary of the completed form.
4. Flag any fields where the user's input seems incomplete or mismatched.
5. Be conversational and guide the user step by step — don't overwhelm them.
"""

# ── Helpers ────────────────────────────────────────────────────────────────────

def load_pdf_as_base64(path: str) -> str:
    """Read a local PDF and return its base64-encoded content."""
    data = Path(path).read_bytes()
    return base64.standard_b64encode(data).decode("utf-8")


def build_pdf_content_blocks(pdf_paths: list[str]) -> list[dict]:
    """
    Convert a list of PDF file paths into Claude message content blocks.
    Uses base64 encoding so no external upload is required.
    Each PDF gets cache_control so repeated questions don't re-bill full tokens.
    """
    blocks = []
    for path in pdf_paths:
        print(f"  📄 Loading: {path}")
        encoded = load_pdf_as_base64(path)
        blocks.append({
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": encoded,
            },
            "cache_control": {"type": "ephemeral"},   # prompt caching — saves tokens
        })
    return blocks


def stream_response(client: anthropic.Anthropic, messages: list[dict], system: str) -> str:
    """
    Send messages to Claude and stream the response to stdout.
    Returns the full assistant text when done.
    """
    full_text = ""
    print("\n🤖 Assistant: ", end="", flush=True)

    with client.messages.stream(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=system,
        messages=messages,
        betas=["pdfs-2024-09-25", "prompt-caching-2024-07-31"],
    ) as stream:
        for text in stream.text_stream:
            print(text, end="", flush=True)
            full_text += text

    print("\n")  # newline after response
    return full_text


def print_welcome():
    print("\n" + "="*60)
    print("  📚 PDF Q&A Agent  (powered by Claude)")
    print("="*60)
    print("Commands:")
    print("  /load <path>   — load a new PDF into the session")
    print("  /form          — switch to form-filling mode")
    print("  /qa            — switch to Q&A mode")
    print("  /clear         — start a new conversation")
    print("  /quit          — exit")
    print("="*60 + "\n")


# ── Main agent loop ─────────────────────────────────────────────────────────────

def run_agent(initial_pdfs: list[str] = None, initial_mode: str = "qa"):
    if not API_KEY:
        print("❌  ANTHROPIC_API_KEY environment variable is not set.")
        print("    Export it with:  export ANTHROPIC_API_KEY=sk-ant-...")
        sys.exit(1)

    client = anthropic.Anthropic(api_key=API_KEY)

    # State
    pdf_paths: list[str] = []
    pdf_blocks: list[dict] = []
    conversation: list[dict] = []   # rolling message history
    mode = initial_mode              # "qa" or "form"

    print_welcome()

    # Pre-load any PDFs passed via CLI
    if initial_pdfs:
        print("Loading PDFs...")
        for p in initial_pdfs:
            if Path(p).exists():
                pdf_paths.append(p)
            else:
                print(f"  ⚠️  File not found: {p}")
        if pdf_paths:
            pdf_blocks = build_pdf_content_blocks(pdf_paths)
            print(f"  ✅ {len(pdf_paths)} PDF(s) ready.\n")

    # ── REPL ──────────────────────────────────────────────────────────────────
    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye! 👋")
            break

        if not user_input:
            continue

        # ── Commands ──────────────────────────────────────────────────────────
        if user_input.startswith("/load "):
            path = user_input[6:].strip()
            if not Path(path).exists():
                print(f"  ⚠️  File not found: {path}\n")
                continue
            pdf_paths.append(path)
            print("Loading PDF...")
            pdf_blocks = build_pdf_content_blocks(pdf_paths)
            # Clear history so the new PDF is included from scratch
            conversation = []
            print(f"  ✅ Loaded. Total PDFs in session: {len(pdf_paths)}\n")
            continue

        if user_input == "/form":
            mode = "form"
            conversation = []
            print("  🔄 Switched to form-filling mode. Conversation reset.\n")
            continue

        if user_input == "/qa":
            mode = "qa"
            conversation = []
            print("  🔄 Switched to Q&A mode. Conversation reset.\n")
            continue

        if user_input == "/clear":
            conversation = []
            print("  🔄 Conversation cleared.\n")
            continue

        if user_input in ("/quit", "/exit", "exit", "quit"):
            print("Goodbye! 👋")
            break

        # ── Guard: require at least one PDF ───────────────────────────────────
        if not pdf_blocks:
            print("  ℹ️  No PDF loaded yet. Use /load <path> to add one.\n")
            continue

        # ── Build the user message ─────────────────────────────────────────────
        # On the very first turn, prepend the PDF blocks to the user message
        # so Claude can see the documents. On subsequent turns, history already
        # carries context — we send text only (cheaper).
        if not conversation:
            user_content = pdf_blocks + [{"type": "text", "text": user_input}]
        else:
            user_content = user_input   # plain string for follow-up turns

        conversation.append({"role": "user", "content": user_content})

        # ── Stream the response ────────────────────────────────────────────────
        system_prompt = SYSTEM_FORM if mode == "form" else SYSTEM_QA
        reply = stream_response(client, conversation, system_prompt)

        # Store assistant reply in history
        conversation.append({"role": "assistant", "content": reply})


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PDF Q&A Agent powered by Claude")
    parser.add_argument(
        "--pdf", action="append", dest="pdfs", metavar="PATH",
        help="Path to a PDF file (can be used multiple times)"
    )
    parser.add_argument(
        "--mode", choices=["qa", "form"], default="qa",
        help="Start in Q&A mode (default) or form-filling mode"
    )
    args = parser.parse_args()

    run_agent(initial_pdfs=args.pdfs or [], initial_mode=args.mode)