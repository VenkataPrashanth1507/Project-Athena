# Athena Public Core (safe-export staging area)

This directory is an export staging area, not the production engine and not yet a published public repository.

The intended public project is deliberately narrow:
- Generic data-contract documentation.
- Synthetic-only fixtures.
- Deterministic contract/schema tests.
- Contributor and security guidance.

It must never receive production data, model implementations, feature weights, forecasts, candidate lists, Upstox-derived records, dashboard snapshots, logs or secrets.

## Important

Do not publish this repository by changing the visibility of the private Project-Athena repository. Create a new empty public repository and copy only reviewed, allowlisted files into it. The private repository's Git history contains data and outputs that are not suitable for public release.

The production prediction engines remain in the private repository and are not mirrored here. This folder intentionally does not import or reimplement their algorithms.

See [the hybrid architecture](../docs/HYBRID_ARCHITECTURE.md) for the boundary and migration sequence.
