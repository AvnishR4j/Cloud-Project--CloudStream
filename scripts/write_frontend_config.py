"""Write frontend/public/config.json from the deployed stack, switching the app from demo mode to AWS.

Usage: python scripts/write_frontend_config.py --stack cloudstream [--mock]
"""
import argparse
import json
from pathlib import Path

from stack import outputs

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="cloudstream")
    ap.add_argument("--mock", action="store_true", help="Keep demo mode on (no backend calls)")
    args = ap.parse_args()

    out = outputs(args.stack)
    cfg = {
        "mock": args.mock,
        "apiUrl": out["ApiUrl"],
        "region": out["Region"],
        "userPoolId": out["UserPoolId"],
        "userPoolClientId": out["UserPoolClientId"],
    }
    target = ROOT / "frontend" / "public" / "config.json"
    target.write_text(json.dumps(cfg, indent=2) + "\n")
    print(f"Wrote {target}")
    print(f"Site will be served at {out['SiteUrl']}")


if __name__ == "__main__":
    main()
