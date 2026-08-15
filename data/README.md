# Store local energy data safely

The `data` directory holds local downloads, caches, unpublished baseline snapshots, and generated analytical outputs. Git tracks this guide and directory placeholders only; `.gitignore` excludes the actual data.

## Directory contract

Use the directories according to data lifecycle and platform component:

| Path | Contents | Created by |
| --- | --- | --- |
| `raw/batch` | Official ABS, CER NGER, and power station downloads | Batch acquisition Notebooks and modules |
| `interim/batch` | Normalized frames and persistent coordinate caches | Batch cleaning modules |
| `processed/batch` | Cleaned ABS tables and unpublished NGER/power station baseline snapshots | Batch Notebooks; baseline snapshots are supplied locally |
| `raw/streaming` | Successful bounded OpenElectricity API responses | OpenElectricity client after local `.env` configuration |
| `processed/streaming` | Deterministic 13-column MQTT publishing frame | Streaming Notebook and module |

## Baseline snapshots

Strict local reproduction requires these unpublished augmented files:

```text
data/processed/batch/NGER_FINAL.csv
data/processed/batch/PS_FINAL.csv
```

The original coordinate cache was not available. Fresh geocoding cannot prove equality with the dated reference coordinates, so the public repository does not claim that official pre-coordinate downloads reproduce the strict snapshots by themselves.

## Safety rules

Apply these rules to every local run:

- Never commit raw downloads, unpublished snapshots, API responses, generated CSV files, database dumps, or credentials
- Never write real secrets into `.env.example`, Notebooks, logs, or screenshots
- Cache only successful bounded API responses
- Keep partial API results visibly incomplete
- Do not delete shared data directories as part of a Notebook run
- Verify source and destination paths before moving local data between project directories
- Check current source terms before redistributing derived data

Run `git status --short` before every commit. Generated data must remain absent from the repository contents.
