# Project Athena on an Android tablet

## Design goal

The tablet is a thin controller, not the compute runner. It does not install or execute Athena's full historical research stack during the daily refresh. A single Termux:Widget tap dispatches the existing main-branch EOD research workflow to GitHub Actions. The cloud runner performs the established collection, validation and dashboard build, then persists its outputs using the repository's existing safe commit process.

The prediction/scoring implementation is not changed by tablet mode. No local model training is started. Existing data-quality, paper-trading and probability gates remain in force.

## One-time setup

1. Keep the repository at ~/Project-Athena in Termux and keep the Debian proot-distro installation.
2. Install the Termux:Widget add-on from the same app source as Termux. Install the proot helper if needed with: pkg install proot-distro
3. Enter Debian and install/authenticate GitHub CLI:
   
       proot-distro login debian
       cd /data/data/com.termux/files/home/Project-Athena
       python3 scripts/athena_tablet.py setup

   The setup command configures GitHub's official signed APT repository, verifies its published keyring SHA-256, and installs or updates the official gh package. It then starts GitHub's one-time device-code sign-in. Authorize the displayed code in your browser. The account needs access to the private repository and permission to run GitHub Actions workflows. Existing logins have their repo/workflow OAuth scopes refreshed interactively. The token is stored by GitHub CLI inside Debian; it is never written to the repository or printed by Athena.

4. Exit Debian to the normal Termux prompt and install the home-screen shortcut:

       cd ~/Project-Athena
       bash scripts/install_termux_widget.sh

5. Add the Termux:Widget to the Android home screen and select Athena-Refresh. Refresh the widget's shortcut list once if Athena-Refresh does not appear immediately.

## Daily use

Tap Athena-Refresh once. It:
- avoids queuing a duplicate if the main EOD pipeline is already running;
- dispatches .github/workflows/athena_dashboard.yml on main in incremental mode;
- watches the cloud run and reports its URL and result;
- opens the hosted private dashboard when the run finishes.

The tablet can be closed after the workflow is dispatched; the GitHub cloud runner is independent. Keeping the widget session open lets it show live run progress. The controller waits for the main NSE dashboard pipeline and then the dependent Upstox incremental refresh before reporting the combined result. The Render dashboard may take a short additional time to redeploy after the repository commit.

After a successful EOD pipeline, the Upstox incremental refresh is chained through workflow_run and runs only after the refreshed NSE session manifest is committed. The existing 21:00 Asia/Kolkata weekday schedule remains as a safety net. A second queued refresh is harmless because the workflow checks whether the corpus is already current.

## Credentials and data boundary

- The Upstox Analytics Token remains a GitHub Actions secret. It is not copied to Android, stored in the clone, or displayed by the tablet controller.
- GitHub CLI authentication is a separate GitHub account authorization stored in Debian's user configuration.
- The EOD dashboard continues to use its existing source and validation rules. A failed or unavailable NSE refresh must not be represented as fresh data.
- Upstox history remains private-use data. Do not share the Upstox-connected dashboard or its credentials.
- The command does not place, modify or cancel broker orders.

## Commands

From Debian at the repository root:

- python3 scripts/athena_tablet.py setup — one-time GitHub CLI setup.
- python3 scripts/athena_tablet.py status — local data ages and remote workflow status.
- python3 scripts/athena_tablet.py refresh — dispatch the EOD refresh and return its run link.
- python3 scripts/athena_tablet.py refresh --watch — dispatch or attach to the EOD run and wait for completion.

## Data freshness caveat

A successful refresh produces the latest verified exchange session, not a prediction for a future non-trading day. If the exchange is closed, the dashboard should show the last verified session and its date. A research discovery list is not a calibrated forecast or executable paper-trade list.
