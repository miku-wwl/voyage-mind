# Final Delivery — VoyageMind v2.0.0

Stable product version: **v2.0.0**<br>
Source/main/tag commit: **78c1bb2f0093e4fb74411adb1cee2bfa43552d10**<br>
Exact main CI run: **48167811907 — success**<br>
PR #13 and PR #14: **merged**<br>
Repository Release: https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0

The current authoritative product entry point is docs/FINAL_DELIVERY.md. Historical snapshots under research/results/final-freeze-2026-12-08/ are preserved pre-publication evidence and may show an earlier not-published status.

## Deploy the stable published images

Download the v2.0.0 Compose file from the Release, not the repository-root compatibility example:

~~~~powershell
Invoke-WebRequest -Uri https://github.com/miku-wwl/voyage-mind/releases/download/v2.0.0/compose.release.yml -OutFile compose.v2.0.0.release.yml
docker compose -f compose.v2.0.0.release.yml up -d
~~~~

The release Compose pins backend minglai/voyagemind-backend to sha256:b82935648fa8742e1b9ac643fac0bce3d5cd6bffdd3bf2855abe4fe92e0f51d0 and frontend minglai/voyagemind-frontend to sha256:eac2c3675f769b60a96a01ced50108b7a929588540f3b525121a6683341a0be1.

## Build and run the checked-out source

~~~~powershell
git clone https://github.com/miku-wwl/voyage-mind.git
cd voyage-mind
docker compose up -d --build
~~~~

This path builds the selected source checkout. Use the stable tag for the released product:

~~~~powershell
git checkout v2.0.0
docker compose up -d --build
~~~~

The root compose.release.yml is a historical v1.0.0 digest-pinned compatibility example. It is not the v2.0.0 registry deployment file. The compose.release.yml attached to the v2.0.0 GitHub Release is authoritative for stable registry deployment.

## Learn the system

- Stable product and all original release files: https://github.com/miku-wwl/voyage-mind/releases/tag/v2.0.0
- Final delivery and research index: [docs/FINAL_DELIVERY.md](FINAL_DELIVERY.md)
- Engineering Masterclass: [docs/ai-agent-engineering-masterclass/README.md](README.md)
- Root README: [../../README.md](../../README.md)

This documentation publication does not alter the v2.0.0 source tag, its original assets, or the published OCI digests.
