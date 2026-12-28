// A small Markdown renderer for what the models write: paragraphs, lists, bold, italics, code, and a question's parts
// (a line starting "a)"). Text is escaped first, so nothing a model writes becomes HTML.
// Code gets a block of its own, coloured by highlight.min.js. Text without a fenced block is searched for lines that are code.
const LANGS = { hcl: "ini", terraform: "ini", tf: "ini", cmd: "dos", bat: "dos" };   // what highlight.js has no grammar for: the nearest
const GUESS = ["python", "bash", "javascript", "json", "sql", "yaml", "powershell", "java"];
const PYTHON = /^\s*(((async )?(def|for|with)|class|if|elif|else|while|try|except)\b.*:\s*$|from [\w.]+ import |import \w|print\()/m;   // short code is hard to guess

const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

function codeHtml(code, lang) {
  let lines = code.replace(/\s+$/, "").split("\n").map(l => l.replace(/^[ \t]+/, w => w.replace(/\t/g, "    ")));
  while (lines.length > 1 && !lines[0].trim()) lines.shift();
  const shift = Math.min(...lines.filter(l => l.trim()).map(l => l.search(/\S/)));
  if (Number.isFinite(shift)) lines = lines.map(l => l.slice(shift));
  const text = lines.join("\n");
  let html = esc(text);
  if (window.hljs) {
    lang = lang.toLowerCase();
    lang = LANGS[lang] || lang || (PYTHON.test(text) ? "python" : "");
    if (hljs.getLanguage(lang)) html = hljs.highlight(text, { language: lang, ignoreIllegals: true }).value;
    else if (!lang) {
      const guess = hljs.highlightAuto(text, GUESS);
      if (guess.relevance >= 3) html = guess.value;
    }
  }
  return `<pre tabindex="0"><code>${html}</code></pre>`;
}

// Lines that are code by themselves; lines that are when they're next to one; and openers, when what follows is indented.
// Strict on purpose: "geben = to give", "Verb(en)" and "for example:" are text.
const HARD = [
  /^(async )?def \w+\s*\(/, /^class \w+\s*(\(.*\))?\s*[:{]$/, /^import [\w.]+( as \w+)?(, ?[\w.]+)*;?$/, /^from [\w.]+ import \S/, /^#!\//,
  /^(const|let|var) (\w+|[{[].*[\]}]) ?=/, /^(export |async )*function\b.*[({]$/, /^(print|len|console\.log)\(.*\);?$/,
  /^[A-Za-z_][\w.]*(\[[^\]]*\])?(: ?[\w[\], ]+)? ?([-+*\/%|&]|\/\/|\*\*)?= ?([rfb]?["'].*["'][,;)]?|[[{].*|\((?!\w+\) \w).*|-?\d[\d._]*;?|(True|False|None|null|true|false);?|(await |not |new )?[A-Za-z_][\w.]*[([].*)( *(#|\/\/).*)?$/,
  /^[A-Za-z_][\w.]* ?[-+*\/]?= ?[\w.]+( ?(\*\*|\/\/|[-+*\/%]) ?[\w.()]+)+$/,
  /^[a-z_]\w*(\.\w+)+\(.*\);?$/, /^[a-z]\w*_\w*\(.*\);?$/, /^"[^"]+" ?: ?(["[{\d-]|true\b|false\b|null\b)/, /[=)].*;$/,
  /^(SELECT|INSERT INTO|DELETE FROM|CREATE TABLE|ALTER TABLE|DROP TABLE) \S/, /^UPDATE \w+ SET\b/, /^(\$|>>>) \S/,
  /^(sudo|curl|nmap|ssh|git|pip|npm|docker|kubectl|aws|openssl|chmod|grep|cat|ls|python3?|terraform) (.*\s)?(--?\w|\/\w|\|)/,
];
const SOFT = [
  /^#/, /^\/\//, /^[[\]{}()]+[,;]?$/, /^(return|raise|yield|assert|throw|del|global)\b/, /^(break|continue|pass);?$/, /^(else|try|finally) ?[:{]$/,
  /^}? ?(if|elif|else|for|while|except|catch|with|switch|case)\b.*[:{]$/, /^@\w/, /^[A-Za-z_][\w.]* ?= ?\S+$/, /^[A-Za-z_][\w.]*\(.*\);?$/, /^["'].*["'],?$/,
  /^(FROM|WHERE|(LEFT |RIGHT |INNER )?JOIN|GROUP BY|ORDER BY|HAVING|LIMIT|VALUES|SET|AND|OR|ON)\b/,
];
const OPENS = /^(if|for|while|with|try)\b.*[:{]$/;

function codeLines(lines) {   // for each line, whether it's code
  const is = lines.map(() => false), blank = i => !lines[i].trim(), indent = i => lines[i].search(/\S/);
  const next = i => { while (i < lines.length && blank(i)) i++; return i; };
  const any = (set, i) => set.some(r => r.test(lines[i].trim()));
  const hard = i => !blank(i) && (any(HARD, i) || OPENS.test(lines[i].trim()) && i + 1 < lines.length && !blank(i + 1) && indent(i + 1) > indent(i));
  for (let i = 0; i < lines.length; i++) {
    if (is[i] || !hard(i)) continue;
    let from = i, to = i;
    while (from && !is[from - 1] && !blank(from - 1) && any(SOFT, from - 1)) from--;
    const base = indent(from), goesOn = n => hard(n) || indent(n) > base;
    for (let n; (n = next(to + 1)) < lines.length && (goesOn(n) || n === to + 1 && any(SOFT, n));) to = n;
    is.fill(true, from, to + 1);
  }
  return is;
}

// The text in order, as {text} and {code, lang}.
function pieces(src) {
  const lines = src.replace(/\r/g, "").split("\n"), out = [];
  const add = (key, line) => { const last = out.at(-1); if (last && key in last && !last.shut) last[key] += "\n" + line; else out.push({ [key]: line, lang: "" }); };
  if (!lines.some(l => /^\s*(```|~~~)/.test(l))) {
    const is = codeLines(lines);
    lines.forEach((l, i) => add(is[i] ? "code" : "text", l));
    return out;
  }
  let open = null, mark = "";
  for (const line of lines) {
    const fence = line.match(/^\s*(`{3,}|~{3,})\s*(.*?)\s*$/);
    if (open) {
      if (fence && !fence[2] && fence[1].startsWith(mark)) { open.shut = true; open = null; }
      else open.code += (open.code ? "\n" : "") + line;
    } else if (fence && fence[2].endsWith("```")) {   // all on one line
      out.push({ code: fence[2].slice(0, -3), lang: "", shut: true });
    } else if (fence) {
      mark = fence[1];
      out.push(open = { code: "", lang: (fence[2].match(/^[\w+#-]+/) || [""])[0] });
    } else add("text", line);
  }
  return out;
}

function md(src) {
  const inline = s => {
    const codes = [];   // set aside, so that ** in code isn't bold
    return esc(s)
      .replace(/`([^`]+)`/g, (_, c) => `\u0001${codes.push(c) - 1}\u0001`)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*([^*\s](?:[^*]*[^*\s])?)\*(?!\w)/g, "$1<em>$2</em>")
      .replace(/\u0001(\d+)\u0001/g, (_, i) => `<code>${codes[i]}</code>`);
  };
  let html = "", para = [], letter = "", list = null;
  const flush = () => {
    const text = para.map(inline).join("<br>");
    if (letter) html += `<p class="lettered"><span>${letter}</span><span>${text}</span></p>`;
    else if (para.length) html += `<p>${text}</p>`;
    para = [];
    letter = "";
    if (list) html += `</${list}>`;
    list = null;
  };
  for (const { code, lang, text } of pieces(src)) {
    if (code !== undefined) { flush(); html += codeHtml(code, lang); continue; }
    for (const line of text.split("\n")) {
      const ul = line.match(/^\s*[-*•]\s+(.*)/), ol = line.match(/^\s*(\d+)[.)]\s+(.*)/), h = line.match(/^#{1,6}\s+(.*)/);
      const part = line.match(/^\s*(\*\*)?(\(?[a-h]\))\1\s+(.*)/);
      if (ul || ol) {
        const kind = ul ? "ul" : "ol";
        if (para.length || list !== kind) { flush(); html += ol ? `<ol start="${ol[1]}">` : "<ul>"; list = kind; }   // code between two items ends the list
        html += `<li>${inline(ul ? ul[1] : ol[2])}</li>`;
      } else if (h) {
        flush(); html += `<p><strong>${inline(h[1])}</strong></p>`;
      } else if (part) {
        flush(); letter = part[2]; para.push(part[3]);
      } else if (!line.trim()) {
        flush();
      } else {
        if (list) flush();
        para.push(line);
      }
    }
  }
  flush();
  return html;
}

// What the learner wrote: as they typed it, only with its code in blocks.
function typedHtml(src) {
  return pieces(src).map(p => p.code !== undefined ? codeHtml(p.code, p.lang) : esc(p.text.replace(/^\n+|\s+$/g, ""))).join("");
}

function renderMd(root) {
  for (const el of (root || document).querySelectorAll(".md, .typed")) {
    if (el.dataset.done) continue;
    el.innerHTML = (el.matches(".md") ? md : typedHtml)(el.textContent.replace(/^\s*\n|\s+$/g, ""));
    el.dataset.done = "1";
  }
}

document.addEventListener("DOMContentLoaded", () => renderMd());
