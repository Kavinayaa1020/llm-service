"""Provider diagnostic CLI. Talks to the providers directly (no server needed).

  python diagnose.py                  # test every configured provider + model with a tiny live request
  python diagnose.py groq             # test one provider
  python diagnose.py --list-models nvidia   # list model IDs your key can actually see
"""
import argparse
import asyncio
import sys
import time

from config import get_settings
from providers import ProviderError, build_providers, make_client


async def probe(p, model):
    t0 = time.perf_counter()
    ttft, parts = None, []
    try:
        async for piece in p.stream(model, "Reply with the single word: pong", [{"role": "user", "content": "ping"}], 64):
            if ttft is None:
                ttft = int((time.perf_counter() - t0) * 1000)
            parts.append(piece)
        total = int((time.perf_counter() - t0) * 1000)
        if not parts:
            return False, "empty response (model returned no visible text)"
        return True, f"ttft={ttft}ms total={total}ms reply={''.join(parts).strip()[:40]!r}"
    except ProviderError as exc:
        return False, str(exc)


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("provider", nargs="?", choices=["gemini", "groq", "nvidia"])
    ap.add_argument("--list-models", action="store_true", help="list model IDs visible to the provider key")
    args = ap.parse_args()
    s = get_settings()
    client = make_client(s)
    provs = build_providers(s, client)
    names = [args.provider] if args.provider else s.order
    failed = 0
    try:
        for n in names:
            p = provs[n]
            print(f"\n== {n} ==  base_url={p.base_url}")
            if not p.api_key:
                print(f"  SKIPPED: {n.upper()}_API_KEY is not set in backend/.env")
                continue
            if args.list_models:
                try:
                    models = await p.list_models()
                    print(f"  {len(models)} models visible to this key:")
                    for m in models:
                        mark = "  <- configured" if m in p.models else ""
                        print(f"    {m}{mark}")
                except ProviderError as exc:
                    failed += 1
                    print(f"  FAILED: {exc}")
                continue
            for m in p.models:
                ok, msg = await probe(p, m)
                failed += 0 if ok else 1
                print(f"  [{'OK' if ok else 'FAIL'}] {m}: {msg}")
                if not ok and "model" in msg.split(":")[0]:
                    print(f"        hint: model ID may be retired. Change {n.upper()}_MODEL in backend/.env (see --list-models).")
    finally:
        await client.aclose()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
