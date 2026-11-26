#!/usr/bin/env python3
"""Assemble the Azure Functions deployment package: build/azure_app/ and build/azure_app.zip.

Layout in the zip:  function_app.py, host.json, requirements.txt, azure_http.py, pipeline_runner.py,
                    cloudstream/ (shared layer), handlers/<name>.py (one per backend/functions/<name>/app.py)
"""
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
OUT = ROOT / "build" / "azure_app"
AWS_ONLY_FUNCTIONS = {"users/cognito.py"}


def main() -> Path:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    for f in ("function_app.py", "azure_http.py", "pipeline_runner.py", "host.json", "requirements.txt"):
        shutil.copy2(BACKEND / "azure" / f, OUT / f)

    shutil.copytree(BACKEND / "layer" / "python" / "cloudstream", OUT / "cloudstream",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "aws_impl.py", "db_dynamo.py"))

    handlers = OUT / "handlers"
    handlers.mkdir()
    (handlers / "__init__.py").write_text("")
    for app_py in sorted((BACKEND / "functions").glob("*/app.py")):
        shutil.copy2(app_py, handlers / f"{app_py.parent.name}.py")

    zip_path = OUT.parent / "azure_app.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(OUT.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(OUT).as_posix())
    print(f"Built {zip_path} ({zip_path.stat().st_size // 1024} KiB)")
    return zip_path


if __name__ == "__main__":
    main()
