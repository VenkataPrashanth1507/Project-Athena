# Athena Android

Initial offline-first Android application foundation for the Xiaomi Pad 7 (ARM64).

## Build
The GitHub Actions workflow `.github/workflows/android-apk.yml` builds a debug APK and uploads it as the `athena-android-debug-apk` artifact.

## Current scope
- Native Android Compose shell.
- Explicit connection and data-readiness states.
- No embedded Upstox credentials.
- No fabricated prices, candidates, or performance metrics.
- Prediction/training remains blocked until complete Upstox data and validation gates pass.
- Paper/research only; no order-placement capability.

## Next integration steps
1. Add authenticated snapshot download from the secured Athena backend.
2. Add Room persistence and signed snapshot verification.
3. Add instrument/ISIN and corporate-action reconciliation views.
4. Port only approved feature calculations and inference models.
5. Add offline import/export and backup tests.
