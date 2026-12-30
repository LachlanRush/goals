// The learner's Python, run here in their browser and nowhere else (python.js talks to it). Pyodide 314.0.8, in static/pyodide.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const RUNNER = `
import ast, io, sys, traceback
from contextlib import redirect_stdout, redirect_stderr

LIMIT = 8000

class Out(io.StringIO):
    def write(self, s):
        if self.tell() < LIMIT:
            super().write(s[:LIMIT - self.tell()])
        return len(s)

def no_input(*_):
    raise RuntimeError("input() isn't available here")

def said(e):
    """An error as the learner needs it: what it is, and which line of theirs."""
    if isinstance(e, SyntaxError) and e.filename == "code":
        return f"Line {e.lineno}: {type(e).__name__}: {e.msg}"
    lines = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "code"]
    if isinstance(e, RecursionError):
        return f"Line {lines[-1]}: RecursionError: it called itself too many times, so it never stopped" if lines else "RecursionError"
    return (f"Line {lines[-1]}: " if lines else "") + f"{type(e).__name__}: {e}"

def same(a, b):
    return a == b and isinstance(a, bool) == isinstance(b, bool) and (type(a) is type(b) or isinstance(a, (int, float)) and isinstance(b, (int, float)))

def run(code, tests):
    out, error, results = Out(), "", []
    space = {"__name__": "__main__", "input": no_input}
    with redirect_stdout(out), redirect_stderr(out):
        try:
            exec(compile(code, "code", "exec"), space)
        except BaseException as e:
            error = said(e)
        for call, expected in ([] if error else tests):
            want = eval(expected, {})
            try:
                got = eval(compile(call, "test", "eval"), space)
                results.append((call, repr(want), repr(got)[:600], bool(same(got, want))))
            except BaseException as e:
                results.append((call, repr(want), said(e), False))
    return out.getvalue(), error, results
`;

let py;
const ready = (async () => {
  py = await loadPyodide({ indexURL: new URL("./pyodide/", import.meta.url).href });
  py.runPython(RUNNER);
  // from here on there's nothing it can fetch or send, whatever the code does
  for (const name of ["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "WebTransport", "Worker", "importScripts", "indexedDB", "caches", "BroadcastChannel"])
    try { Object.defineProperty(self, name, { value: undefined, configurable: false, writable: false }); } catch { /* not in this browser */ }
})();
ready.then(() => postMessage({ ready: true }), e => postMessage({ failed: String(e?.message || e).slice(0, 300) }));

onmessage = async ({ data }) => {
  await ready;
  const tests = py.toPy((data.tests || []).map(t => [t.call, t.expected])), run = py.globals.get("run");
  try {
    const result = run(data.code, tests), [out, error, results] = result.toJs({ create_proxies: false });
    result.destroy();
    postMessage({ id: data.id, out, error, results: results.map(([call, want, got, ok]) => ({ call, want, got, ok })) });
  } catch (e) {   // a test of Claude's that isn't Python
    postMessage({ id: data.id, out: "", error: String(e.message || e).trim().split("\n").at(-1), results: [], broken: true });
  } finally {
    tests.destroy(); run.destroy();
  }
};
