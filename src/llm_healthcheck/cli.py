"""Command line: llm-healthcheck {snapshot,check} -c config.json [--level LEVEL] [--json]

Exit codes follow the usual monitoring convention: 0 OK, 2 CRITICAL (at least one failure), 3 UNKNOWN (bad config).
"""
import argparse, json, sys
from . import checks, __version__


def main(argv=None):
    p = argparse.ArgumentParser(prog="llm-healthcheck", description="Health checks that read the answer, for self-hosted LLM services.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot", help="record references (embedding, fingerprints) from a HEALTHY system")
    s.add_argument("-c", "--config", required=True)
    c = sub.add_parser("check", help="run the checks")
    c.add_argument("-c", "--config", required=True)
    c.add_argument("--level", choices=checks.LEVELS, default="verified")
    c.add_argument("--json", action="store_true", help="machine-readable output")
    a = p.parse_args(argv)
    try:
        cfg = checks.load_config(a.config)
    except (OSError, ValueError) as e:
        print(f"UNKNOWN: cannot read config: {e}", file=sys.stderr)
        return 3
    if a.cmd == "snapshot":
        refs = checks.snapshot(cfg)
        print(f"Saved references to {cfg['references']} ({len(refs['fingerprints'])} fingerprint(s), "
              f"embedding: {'yes' if refs['embedding'] else 'no'})")
        return 0
    res = checks.run(cfg, a.level)
    if a.json:
        print(json.dumps({"ok": res.ok, "level": a.level, "failures": [vars(f) for f in res.failures], "info": res.info}))
    else:
        print(("OK" if res.ok else "CRITICAL") + f" ({a.level})")
        for f in res.failures:
            print("  " + str(f))
    return 0 if res.ok else 2


if __name__ == "__main__":
    sys.exit(main())
