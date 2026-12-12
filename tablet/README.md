# Project Athena · Tablet Prediction Console

Private Android/Termux console for one-screen Athena stock research rankings. This certification branch is based on the full main repository and preserves its historical data.

## What runs
- **V2**: existing six-agent discovery ensemble.
- **V3**: existing prediction-first feature-percentile ranker.
- **Precision-first**: existing evidence-family ranker.
- **RRF focus**: existing corroboration and entry-opportunity gate, up to five candidates.
- **Mean-rank consensus**: existing equal-weight ordinal-rank aggregator.

The one-screen HTML report also displays the latest **Ridge, Extra Trees, Random Forest and Histogram Gradient Boosting** walk-forward report and any historical fitted ML candidates. Those fitted challengers are **not retrained or promoted** on the tablet. The complete Upstox history is intentionally absent.

## Android setup (once)

Install Termux from a trusted Termux distribution. Open Termux and run:

    pkg update -y
    pkg install -y git gh python termux-tools
    gh auth login
    gh repo clone VenkataPrashanth1507/Project-Athena "$HOME/athena-tablet" -- --depth 1 --branch athena-tablet-certification
    cd "$HOME/athena-tablet"
    pkg install -y python-numpy python-pandas
    termux-setup-storage

The repository is private, so gh auth login is necessary. The script reads the locally authenticated GitHub CLI token, but does not print or store it.

If Termux cannot find the scientific packages, try:

    pkg install -y tur-repo
    pkg install -y python-numpy python-pandas

Package availability can vary across Termux builds. Prefer Termux native packages over compiling Pandas/NumPy via pip.

## One command for every run

    cd "$HOME/athena-tablet" && bash RUN_ATHENA.sh

The responsive one-window result opens in your browser and is also saved to Download/Athena/athena_predictions.html, with athena_predictions.json beside it.

## Optional one-tap Android home-screen launcher

After the first setup, run:

    bash INSTALL_SHORTCUT.sh

Install the compatible Termux:Widget companion app and add its widget to your home screen. Tap ATHENA to run the same script and open the single-window result. Without Termux:Widget, the one-command launcher above still works.

Every launch runs the local freshness and safety regression tests before attempting the prediction stack. CircleCI runs the full repository Python regression suite, JavaScript regression suite, and the tablet end-to-end certification harness in `.circleci/config.yml`. The certification harness executes V2, V3, Precision-first, RRF and mean-rank consensus twice, validates the single-screen HTML/JSON output and fail-closed safety controls, and checks that immutable daily archives are unchanged. The tablet integration job and both repository regression jobs have passed on this branch. GitHub Actions runner allocation is separately blocked before steps start, so CircleCI is the successful certification runner for this release branch.

## Weekend historical test

    bash RUN_ATHENA.sh --allow-stale

This is labelled HISTORICAL QA, not a live prediction. The normal command blocks a market snapshot older than three calendar days or dated in the future.

## Data refresh

At each run, if GitHub CLI is authenticated, the runner tries to refresh these private main-branch inputs:

- dashboard/dashboard_data.json
- data/model_challenger/current.json
- data/upstox/manifest.json

If a refresh fails, the bundled snapshot is retained with a warning. A stale snapshot fails the default freshness gate.

## Safety boundaries

- No source model formula is modified.
- The app reruns cross-sectional ranking code from the compact verified Radar snapshot. It does not load the full historical candle archive into the tablet runtime; the repository data remains preserved as the source of truth.
- The fitted ML challengers are reported from their latest validation report, not refitted.
- Ranking scores are not calibrated probabilities or expected returns.
- No entry price, stop-loss, target or executable trade signal is generated.
- All candidates are research-only, paperTradeEligible=false; the live Trade Filter is not bypassed.
- No order placement is implemented.

The repository branch retains the full private historical-data tree. The tablet runtime refreshes only the compact dashboard snapshot, model-challenger report and Upstox readiness manifest needed for its console.
