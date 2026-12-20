// A small Markdown renderer for what the models write: paragraphs, lists, bold, italics, code. Text is escaped
// first, so nothing a model writes becomes HTML.
function md(src) {
  const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const inline = s => esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\s](?:[^*]*[^*\s])?)\*(?!\w)/g, "$1<em>$2</em>");
  let html = "", para = [], list = null, code = null;
  const flush = () => {
    if (para.length) html += "<p>" + para.map(inline).join("<br>") + "</p>";
    para = [];
    if (list) html += `</${list}>`;
    list = null;
  };
  for (const line of src.replace(/\r/g, "").split("\n")) {
    if (code !== null) {
      if (/^\s*```/.test(line)) { html += `<pre><code>${esc(code)}</code></pre>`; code = null; }
      else code += (code ? "\n" : "") + line;
      continue;
    }
    if (/^\s*```/.test(line)) { flush(); code = ""; continue; }
    const ul = line.match(/^\s*[-*•]\s+(.*)/), ol = line.match(/^\s*\d+[.)]\s+(.*)/), h = line.match(/^#{1,6}\s+(.*)/);
    if (ul || ol) {
      const kind = ul ? "ul" : "ol";
      if (para.length || list !== kind) { flush(); html += `<${kind}>`; list = kind; }
      html += `<li>${inline((ul || ol)[1])}</li>`;
    } else if (h) {
      flush(); html += `<p><strong>${inline(h[1])}</strong></p>`;
    } else if (!line.trim()) {
      flush();
    } else {
      if (list) flush();
      para.push(line);
    }
  }
  if (code !== null) html += `<pre><code>${esc(code)}</code></pre>`;
  flush();
  return html;
}

function renderMd(root) {
  for (const el of (root || document).querySelectorAll(".md")) {
    if (!el.dataset.done) { el.innerHTML = md(el.textContent.trim()); el.dataset.done = "1"; }
  }
}

document.addEventListener("DOMContentLoaded", () => renderMd());
