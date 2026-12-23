"""Browser-test server: real audio read-only, disposable correction history."""
import hashlib
import json
from pathlib import Path
import signal
import tempfile

import khoji.server as app


def main():
    repo = Path(__file__).resolve().parents[1]
    source = repo / "data/phase1/label_repairs/cached_pilot_20261012"
    windows = [json.loads(line) for line in (source / "repair_windows.jsonl").read_text().splitlines()]
    sample = next(w for w in windows if w["window_id"] == "7wlNZ3VCSWQ:5580.000-5610.000")
    windows = [sample, next(w for w in windows if not w["segments"]),
               next(w for w in windows if w["window_id"] == "7wlNZ3VCSWQ:3600.000-3630.000")]
    needed = {"SGGS:DSB", *(sid for w in windows for sid in w["full_shabads"])}
    with tempfile.TemporaryDirectory(prefix="khoji-editor-test-") as directory:
        base = Path(directory)
        app.DEFAULT_REPAIR_ROOT = base / "repairs"
        run = app.DEFAULT_REPAIR_ROOT / "browser_fixture"
        run.mkdir(parents=True)
        manifest = run / "repair_windows.jsonl"
        manifest.write_text("".join(json.dumps(w) + "\n" for w in windows))
        (run / "repair_summary.json").write_text(json.dumps({
            "repair_windows_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            "proposed_segments": sum(len(w["segments"]) for w in windows), "test_fixture": True,
        }))
        corpus = base / "corpus.jsonl"
        with (repo / "data/shabados/sggs.jsonl").open() as source_corpus, corpus.open("w") as target:
            for line in source_corpus:
                if json.loads(line)["shabad_id"] in needed:
                    target.write(line)
        server = app.create_server(corpus_path=corpus, manifest_path=None, port=0)
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit(0)))
        print(json.dumps({"origin": f"http://127.0.0.1:{server.server_port}", "run_id": run.name,
                          "window_id": sample["window_id"], "fixture_root": str(run)}), flush=True)
        try:
            server.serve_forever()
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
