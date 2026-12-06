# Dataset v1.0.0 — frozen archive (do not load)

Original GPT-era synthetic dataset, kept read-only as the **input** to the deterministic
v1.0.0 → v1.1.0 correction pass (`python -m insuregraph.dataset.corrections`).

It contains known rule violations (see `reports/` history and `data/CORRECTIONS_v1.1.0.csv`).
Loaders, RDF builders and RAG components must read `data/raw/`, never this folder.
