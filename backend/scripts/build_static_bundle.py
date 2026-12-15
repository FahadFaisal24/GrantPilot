"""Package the backend for the static (in-browser) build.

Writes, under web/public/py/ (gitignored, generated):
  grantpilot.zip                  backend/app/**/*.py + catalogue/programmes/*.json + demo/*.json
  sqlmodel-<v>-py3-none-any.whl   the one pure-Python dependency not shipped by Pyodide
  manifest.json                   file list, versions, SHA-256 of the zip

The browser loads Pyodide (CPython compiled to WebAssembly) from the jsDelivr CDN, unpacks the zip and
runs app.static_api. No secret is included: there is no API key in the static build.

Usage (from backend/): python scripts/build_static_bundle.py
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
OUT = BACKEND.parent / "web" / "public" / "py"
SQLMODEL = "0.0.50"   # keep in step with requirements.txt
INCLUDE = [("app", "*.py"), ("catalogue/programmes", "*.json"), ("demo", "*.json")]
FORBIDDEN = (".env", "data/", "llm_calls", ".sqlite", ".db")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    files = sorted(p for d, pattern in INCLUDE for p in (BACKEND / d).rglob(pattern) if "__pycache__" not in p.parts)
    rels = [p.relative_to(BACKEND).as_posix() for p in files]
    bad = [r for r in rels if any(f in r for f in FORBIDDEN)]
    if bad:
        print(f"refusing to bundle: {bad}")
        return 1
    zip_path = OUT / "grantpilot.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p, rel in zip(files, rels):
            info = zipfile.ZipInfo(f"backend/{rel}", date_time=(2026, 1, 1, 0, 0, 0))  # reproducible
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())
    wheel = f"sqlmodel-{SQLMODEL}-py3-none-any.whl"
    if not (OUT / wheel).exists():
        subprocess.run([sys.executable, "-m", "pip", "download", f"sqlmodel=={SQLMODEL}", "--no-deps",
                        "--only-binary=:all:", "--dest", str(OUT), "--quiet"], check=True)
    manifest = {"files": len(rels), "zip_sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
                "sqlmodel_wheel": wheel, "pyodide": "314.0.8"}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"bundled {len(rels)} files into {zip_path.relative_to(BACKEND.parent)} "
          f"({zip_path.stat().st_size // 1024} KB) + {wheel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
