# PDF Agent — Desktop App + Browser Extension

A desktop application + browser extension combo that lets clients:
1. Load PDFs and chat with an AI about them
2. Auto-fill web forms using data from those PDFs

---

## Project Structure

```
pdf_agent_desktop/
├── main.py          ← Launch the desktop app (PyWebview window)
├── server.py        ← Flask local API (Claude integration)
├── requirements.txt
├── ui/
│   └── index.html   ← Desktop UI (HTML/CSS/JS)
└── extension/       ← Chrome / Edge browser extension
    ├── manifest.json
    ├── popup.html
    ├── popup.js
    ├── content.js
    └── background.js
```

---

## Setup

### 1. Install Python dependencies
```bash
pip install -r requirements.txt
```

### 2. Set your Anthropic API key
```bash
export ANTHROPIC_API_KEY=sk-ant-your-key-here
```

### 3. Run the desktop app
```bash
python main.py
```
A native window will open with the chat UI.

---

## Using the Desktop App

| Action | How |
|---|---|
| Load PDFs | Drag & drop onto the left panel, or click to browse |
| Ask questions | Type in the chat bar and press Enter |
| Form fill mode | Click the **Form Fill** toggle in the top bar |
| Clear session | Click **⟳ Clear** |

---

## Installing the Browser Extension

1. Open Chrome or Edge and go to `chrome://extensions`
2. Enable **Developer mode** (top-right toggle)
3. Click **Load unpacked**
4. Select the `extension/` folder from this project

The extension icon will appear in your toolbar.

---

## Using the Browser Extension

1. **Start the desktop app first** — it runs the local API the extension talks to
2. **Load your PDFs** in the desktop app
3. Navigate to any web page with a form
4. Click the **PDF Agent** extension icon
5. Click **🔍 Scan page for fields** — it will list all detected form fields
6. Click **✦ Auto-fill with PDFs** — Claude reads your PDFs and fills the fields

---

## How It Works

```
Desktop App (PyWebview)
    └── ui/index.html  ←──── Chat UI in browser engine
    └── server.py      ←──── Flask API on localhost:5001
            │
            ├── POST /upload     (receive PDFs)
            ├── POST /chat       (streaming Q&A)
            ├── GET  /health     (extension check)
            └── POST /autofill   (field values from PDFs)
                    │
                    └── Anthropic Claude API (claude-sonnet-4-6)

Browser Extension
    └── popup.js  ──────────► POST /autofill (sends field list)
    └── scripting  ─────────► Injects filled values into page DOM
```

PDFs are base64-encoded and sent directly to Claude — **no data stored externally**.
Prompt caching keeps repeat queries cheap (up to 90% token savings).

---

## Limitations

- Max PDF: 32 MB / 100 pages per file
- Desktop app must be running for the extension to work
- Extension requires Chrome or Edge (Manifest V3)
- ANTHROPIC_API_KEY must be set before launching
