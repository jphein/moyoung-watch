# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

The **single home** of the MoYoung-v2 / Da Fit smartwatch work (cheap Realtek RTL8762-class
rectangles, e.g. the TG38 / MOY-ERJ3): a standalone BLE client, a Home Assistant custom
integration, injectable custom watch faces, and the GitHub Pages face-builder. Public repo,
HACS-installable. Extracted from the private `starmax-gtx2-client` repo on 2026-07-27 —
pre-split history lives there; do not cross-sync anymore.

## Layout

- `custom_components/moyoung/` — the HA integration (HACS core). Protocol is vendored under
  `proto/` (stdlib-only copies from `client/`) so HACS installs with no extra dependency —
  **edit `client/moyoung_client/` first, then mirror to `proto/`**.
- `client/` — standalone `moyoung` CLI (bleak); own test suite.
- `packages/`, `dashboards/` — HA YAML packages + the Lovelace dashboard (deploy via
  `tools/ws_deploy_dash.py`, needs `HA_WS_URL` env).
- `watchfaces/solar-soc/` — custom face sources + builders (dawft-based; `watchfaces/dawft/`
  has the fetch script). Regenerated `build*/`, probe bins, `debug-glyphs/` are gitignored.
- `docs/` — the GitHub Pages site (index, face-builder, PROTOCOL.md) + `docs/specs/`.
- `scratch/` — gitignored working state (probe dumps, the erj3 reference face dump that seeds
  every custom face build).

## Rules

- **PUBLIC repo**: no LAN IPs, hostnames, vault item names, or MACs in tracked files. Deploy
  config lives in the gitignored `.deploy.env` (`MOYOUNG_VM`, `MOYOUNG_HA_URL`,
  `MOYOUNG_HA_TOKEN_CMD`); MACs only in `scratch/`. Mechanism: `tests/test_public_repo_hygiene.py`
  (RFC 1918 IPs and MACs in tracked files). Hostnames and vault item names: none yet (2026-12-15).
  The same test reads a gitignored `.public-denylist` (one term per line) and skips without it.
  No gate host has one yet. gitleaks: none yet (2026-12-15).
- Conventional commits, **no AI co-author trailer**.
- Tests before shipping: `pytest` (root, integration-level offline) **and** `cd client && pytest`.
- Deploy to the HA VM with `./deploy-moyoung-cc.sh` (validate → snapshot → atomic deploy →
  config-check; `--restart` gated, `--rollback` available). Integration activates only after an
  HA restart (~5 min to RUNNING — batch changes, restart once).
- HACS release: bump `custom_components/moyoung/manifest.json` version + tag; Pages deploys
  from `docs/` on main.
- Face flashing has sharp operational edges (charging refusal, busy-lock vs periodic pushes,
  uniform-compression render recipe) — recorded in project memory, check before flashing.
