const API = 'http://127.0.0.1:5001';
let detectedFields = [];

// ── Check desktop app is running ───────────────────────────────────────────
async function checkHealth() {
  try {
    const r = await fetch(`${API}/health`);
    const d = await r.json();
    document.getElementById('dot').className = 'dot ok';
    document.getElementById('status-text').textContent =
      d.pdfs > 0
        ? `Connected · ${d.pdfs} PDF${d.pdfs !== 1 ? 's' : ''} loaded`
        : 'Connected · No PDFs loaded yet';
  } catch {
    document.getElementById('dot').className = 'dot err';
    document.getElementById('status-text').textContent = 'Desktop app not running';
  }
}

// ── Ask content script to scan the active tab ──────────────────────────────
async function scanPage() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const results = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: () => {
      // Collect visible input / select / textarea fields
      const inputs = document.querySelectorAll(
        'input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=image]), select, textarea'
      );
      return Array.from(inputs).map((el, i) => {
        const label =
          el.labels?.[0]?.textContent?.trim() ||
          el.getAttribute('placeholder') ||
          el.getAttribute('name') ||
          el.getAttribute('aria-label') ||
          `field_${i}`;
        return {
          id: el.id || el.name || `field_${i}`,
          label,
          type: el.tagName === 'SELECT' ? 'select' : (el.type || 'text'),
        };
      });
    },
  });

  detectedFields = results[0]?.result || [];
  const preview = document.getElementById('fields-preview');

  if (!detectedFields.length) {
    preview.textContent = 'No form fields found on this page.';
    document.getElementById('fill-btn').disabled = true;
    return;
  }

  preview.innerHTML = detectedFields
    .map(f => `<span class="field-chip">${f.label}</span>`)
    .join('');
  document.getElementById('fill-btn').disabled = false;
}

// ── Send fields to desktop app → get filled values → inject into page ──────
async function fillForm() {
  if (!detectedFields.length) return;

  setResult('', false);
  document.getElementById('fill-btn').disabled = true;
  document.getElementById('fill-btn').textContent = '⏳ Filling…';

  try {
    const res = await fetch(`${API}/autofill`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fields: detectedFields }),
    });
    const data = await res.json();

    if (data.error) { setResult('⚠️ ' + data.error, true); return; }
    if (!data.filled?.length) { setResult('No fields could be filled.', true); return; }

    // Inject values into the page
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: (filled) => {
        for (const { id, value } of filled) {
          const el =
            document.getElementById(id) ||
            document.querySelector(`[name="${id}"]`) ||
            document.querySelector(`[placeholder="${id}"]`);
          if (el) {
            el.value = value;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
          }
        }
      },
      args: [data.filled],
    });

    setResult(`✅ Filled ${data.filled.length} field${data.filled.length !== 1 ? 's' : ''}!`, false);
  } catch (err) {
    setResult('❌ ' + err.message, true);
  }

  document.getElementById('fill-btn').disabled = false;
  document.getElementById('fill-btn').textContent = '✦ Auto-fill with PDFs';
}

function setResult(msg, isErr) {
  const el = document.getElementById('result');
  el.textContent = msg;
  el.className = isErr ? 'err' : '';
}

checkHealth();
