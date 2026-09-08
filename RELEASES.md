# Releases (v0.4)

`packages/prodops/release.py` + `releases` table: semver versioning, changelog
from commits/issues, artifacts + SBOM + hashes + deploy + health + approval +
rollback state → published release with evidence package (commit, build, tests,
security, SBOM, artifact hashes, deployment, health, approval, rollback state).

API (`routers/prodops.py` + `routers/knowledge.py` builds/SBOM): create/publish
release, evidence fetch, builds attestations. Project export (ZIP + manifest +
docs bundle): `GET .../export?format=zip` (no Genesis dependency in the
artifact — generated app runs standalone). Lifecycle (`lifecycle.py`,
`projects.lifecycle`): development→review→staging→production→monitoring→
maintenance→upgrade→retirement with ordered, audited transitions. Tests:
`tests/test_prodops.py`, `tests/test_export.py`, golden v040 step 23.
