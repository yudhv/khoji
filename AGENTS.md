# Khoji agent notes

## Data storage

Large data lives on the external SSD at `/Volumes/Yuvi/khoji` (see
`/Volumes/Yuvi/README.md`). Each subdirectory of `data/phase1/` (recordings,
eval, benchmark, teacher outputs, and so on) is a symlink to
`/Volumes/Yuvi/khoji/data/phase1/<name>`; `data/phase1/.gitkeep` stays local.
Hugging Face datasets, the uv cache, and YouTube downloads are under
`/Volumes/Yuvi/khoji/` directly.

- Check that `/Volumes/Yuvi` is mounted before running ingestion, labeling, or
  eval scripts; a dangling link means the drive is unplugged.
- New large outputs (audio, parquet, model files) go under `/Volumes/Yuvi/khoji/`.
  A new `data/phase1/<name>` should be created there and symlinked back.
- The drive is exFAT: keep `.venv`, credentials, and Git data on the internal SSD.
