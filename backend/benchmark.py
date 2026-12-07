"""Latency benchmark against a RUNNING server. Produces a Markdown table + benchmark_results.json.

  python benchmark.py --url http://localhost:8000 --runs 5
Each provider is forced individually (no fallback) and the cache is bypassed, so numbers are real
per-provider measurements. TTFT/total are measured client-side from request start.
"""
import argparse
import json
import statistics
import time

import httpx

PROMPT = "Explain what an API gateway does in about 80 words."


def one_run(client: httpx.Client, url: str, provider: str):
    t0 = time.perf_counter()
    ttft, model, err = None, None, None
    with client.stream("POST", f"{url}/chat", json={"message": PROMPT, "provider": provider, "use_cache": False}) as r:
        if r.status_code != 200:
            return False, None, None, None, f"HTTP {r.status_code}"
        event = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:])
                if event == "token" and ttft is None:
                    ttft = time.perf_counter() - t0
                elif event == "meta":
                    model = data.get("model")
                elif event == "error":
                    err = data.get("message")
    total = time.perf_counter() - t0
    return (err is None and ttft is not None), ttft, total, model, err


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--providers", default="gemini,groq,nvidia")
    ap.add_argument("--out", default="benchmark_results.json")
    ap.add_argument("--update-readme", default="", help="path to a README containing BENCHMARK:START/END markers to fill in")
    a = ap.parse_args()
    url = a.url.rstrip("/")
    results = {}
    with httpx.Client(timeout=120) as c:
        health = c.get(f"{url}/health").json()
        for prov in a.providers.split(","):
            info = health["providers"].get(prov, {})
            if not info.get("configured"):
                results[prov] = {"skipped": "not configured"}
                continue
            runs = []
            for i in range(a.runs):
                ok, ttft, total, model, err = one_run(c, url, prov)
                runs.append({"ok": ok, "ttft_s": ttft, "total_s": total, "model": model, "error": err})
                print(f"{prov} run {i + 1}/{a.runs}: {'ok' if ok else 'FAIL ' + str(err)}"
                      + (f" ttft={ttft:.2f}s total={total:.2f}s" if ok else ""))
            results[prov] = {"runs": runs}
    rows = ["| Provider | Model | Runs | Success | Avg TTFT (s) | Avg total (s) | Min total (s) | Max total (s) |",
            "|---|---|---|---|---|---|---|---|"]
    for prov, r in results.items():
        if "skipped" in r:
            rows.append(f"| {prov} | - | 0 | not configured | - | - | - | - |")
            continue
        good = [x for x in r["runs"] if x["ok"]]
        model = next((x["model"] for x in good), "-")
        if good:
            tt = statistics.mean(x["ttft_s"] for x in good)
            tot = [x["total_s"] for x in good]
            rows.append(f"| {prov} | {model} | {len(r['runs'])} | {len(good)}/{len(r['runs'])} | {tt:.2f} | {statistics.mean(tot):.2f} | {min(tot):.2f} | {max(tot):.2f} |")
        else:
            rows.append(f"| {prov} | - | {len(r['runs'])} | 0/{len(r['runs'])} | - | - | - | - |")
    table = "\n".join(rows)
    print("\n" + table)
    json.dump({"measured_at": time.strftime("%Y-%m-%d %H:%M:%S"), "prompt": PROMPT, "results": results}, open(a.out, "w"), indent=2)
    print(f"\nRaw results saved to {a.out}")
    if a.update_readme:
        import re
        stamp = time.strftime("%Y-%m-%d %H:%M")
        block = f"<!-- BENCHMARK:START -->\nMeasured {stamp} from this machine, {a.runs} runs per provider, cache bypassed, prompt: \"{PROMPT}\"\n\n{table}\n<!-- BENCHMARK:END -->"
        text = open(a.update_readme, encoding="utf-8").read()
        new, n = re.subn(r"<!-- BENCHMARK:START -->.*?<!-- BENCHMARK:END -->", lambda m: block, text, flags=re.S)
        if n:
            open(a.update_readme, "w", encoding="utf-8").write(new)
            print(f"README table updated: {a.update_readme}")
        else:
            print("No BENCHMARK markers found in README; table not written.")


if __name__ == "__main__":
    main()
