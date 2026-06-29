document.addEventListener('DOMContentLoaded', () => {
  const backendEl = document.getElementById('backend');
  const inputEl = document.getElementById('input');
  const runBtn = document.getElementById('run');
  const out = document.getElementById('out');

  function setOutput(text, isError = false) {
    out.textContent = text;
    out.className = isError ? 'output error' : 'output';
  }

  runBtn.addEventListener('click', async () => {
    const backend = (backendEl.value || '').trim().replace(/\/+$/, '');
    const text = (inputEl.value || '').trim();
    if (!text) { setOutput('Please enter text to analyze.', true); return; }
    setOutput('Running analysis...');

    try {
      const resp = await fetch(backend + '/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text }),
      });
      if (!resp.ok) {
        const detail = await resp.text();
        setOutput(`Backend error: ${resp.status} ${detail}`, true);
        return;
      }
      const data = await resp.json();
      // Try content_analysis.improved_text
      const improved = data?.content_analysis?.improved_text;
      if (improved && improved.trim()) {
        setOutput(improved);
        return;
      }
      // Fallback to explanation representative support
      const rep = data?.explanation?.representative_support_statement;
      if (rep && rep.trim()) {
        setOutput(rep);
        return;
      }
      setOutput('No improved_text returned. See console for full response.');
      console.log('Full response:', data);
    } catch (err) {
      setOutput('Request failed: ' + String(err), true);
      console.error(err);
    }
  });
});
