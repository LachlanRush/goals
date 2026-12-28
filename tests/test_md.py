"""md.js, run in Node: what's drawn as code, and what's left as text."""
import html as H
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).parent.parent / "goals" / "static"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")

RUN = """
const fs = require("fs"), vm = require("vm"), [dir, call, text] = process.argv.slice(1);
const box = { document: { addEventListener() {} }, console };
box.window = box;
vm.createContext(box);
for (const f of ["highlight.min.js", "md.js"]) vm.runInContext(fs.readFileSync(dir + "/" + f, "utf8"), box);
box.hljs = vm.runInContext("hljs", box);
box.text = text;
process.stdout.write(vm.runInContext(call + "(text)", box));
"""


def draw(text, call="md"):
    return subprocess.run(["node", "-e", RUN, str(STATIC), call, text], capture_output=True, text=True, check=True).stdout


def blocks(html):
    """The text of each code block, without its colours."""
    return [H.unescape(re.sub(r"<[^>]+>", "", b)) for b in re.findall(r"<pre.*?</pre>", html, re.S)]


LOOP = "total = 0\nfor n in nums:\n    if n:\n        total += n\n\nprint(total)"


def test_fenced():
    html = draw(f"Read this:\n```python\n{LOOP}\n```\nWhat does it print?")
    assert blocks(html) == [LOOP] and "hljs-keyword" in html
    assert html.startswith("<p>Read this:</p>") and html.endswith("<p>What does it print?</p>")
    assert blocks(draw("1. Run\n   ```bash\n   ls -l\n   ```\n2. Look")) == ["ls -l"]     # as deep as its list item
    assert '<ol start="2">' in draw("1. Run\n```bash\nls -l\n```\n2. Look")
    assert blocks(draw("```\nstill being writ")) == ["still being writ"]                      # streaming
    assert blocks(draw("```\n<b>&\n```")) == ["<b>&"]
    assert blocks(draw("```python\nif x:\n\ty()\n```")) == ["if x:\n    y()"]


@pytest.mark.parametrize("code", [
    LOOP, "def add(a, b):\n    # both\n    return a + b", '{\n  "Effect": "Allow",\n  "Action": ["s3:*"]\n}',
    "SELECT name\nFROM users\nWHERE id = 1", "import os\nfor f in os.listdir():\n    print(f)", "sudo nmap -sV 10.0.0.1",
    "for i in range(3):\n    print(i)", "const a = [1, 2];\nif (a.length) {\n  go(a);\n}", "x = 5\ny = x",
    "class Dog:\n    def __init__(self, name):\n        self.name = name\n\nd = Dog(\"Rex\")\nprint(d.name)",
])
def test_unfenced(code):
    html = draw(f"What does this do?\n\n{code}\n\na) Say what it prints.\nb) Why?")
    assert blocks(html) == [code]
    assert html.count('class="lettered"') == 2
    assert blocks(draw(f"Look:\n{code}\nWhy is that?")) == [code]
    assert blocks(draw(code, "typedHtml")) == [code]


@pytest.mark.parametrize("text", [
    "Ergänze: Ich ___ (gehen) nach Hause.\nVerb(en)\nFreund(in)", "geben = to give\nder Hund = the dog\nHund = dog\ngeben = (to) give",
    "for example:\n- one\n- two", "if you're unsure:\nask", "Note: this matters.\n\n# Heading\n\nWhile it runs, wait.",
    "Ich weiß, dass du kommst; das ist gut;", "import duties rose", "1. First\n2. Second (see a)\n\na) What?\nb) Why (briefly)?",
    "cat and dog are nouns", "from Monday, import the file", "select the right word\nfrom the list", "git is a tool - a common one",
    '"Phishing": a fake message', "let me know = sag Bescheid",
])
def test_text_stays_text(text):
    assert blocks(draw(text)) == [] and blocks(draw(text, "typedHtml")) == []


def test_inline():
    assert draw("Use `a ** b ** c` in **bold `x`**") == "<p>Use <code>a ** b ** c</code> in <strong>bold <code>x</code></strong></p>"
    assert draw("a <b>\n\n*c*", "typedHtml") == "a &lt;b&gt;\n\n*c*"      # the learner's own isn't Markdown
