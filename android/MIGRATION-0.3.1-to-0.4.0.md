# Athena Android 0.4.0 migration build

This build intentionally uses a new Android application ID (`com.athena.tablet`) so it can be installed alongside the existing `com.athena.android` 0.3.1 app. Do not uninstall 0.3.1 until the database has been exported and imported successfully.

## Preserve the 0.3.1 local corpus

The old build has `allowBackup=false` and no in-app export control. Its SQLite database is private to the app. The reliable non-root route is Android Debug Bridge's `run-as` because the old APK is a debuggable build.

1. Keep Athena 0.3.1 installed and do not clear its storage.
2. Enable Developer options and Wireless debugging on the tablet.
3. Pair an ADB shell app such as LADB with the tablet's Wireless debugging pairing code/port.
4. In the ADB shell, run:

```sh
run-as com.athena.android ls databases
```

Confirm `athena-local.db` is listed. Then export it to Downloads:

```sh
run-as com.athena.android cat databases/athena-local.db > /sdcard/Download/athena-local-backup.db
```

5. Check the file exists in Downloads and is non-empty. Keep the original Athena 0.3.1 app installed.
6. Install Athena 0.4.0 alongside it. Open the new app and choose **IMPORT OLD DATABASE**, then select `athena-local-backup.db`.
7. The importer checks the SQLite integrity and verifies instrument, candle and corporate-action tables before activating the imported database. Compare counts with 0.3.1.
8. Re-enter the Upstox access token in 0.4.0. Android Keystore credentials are intentionally not copied.
9. Only after all counts and data look correct may you remove the old app. Keep the exported backup file.

If `run-as` returns `package not debuggable`, stop. Do not uninstall. That means this APK cannot use this extraction path and another device-level export method is needed.

## New app capabilities

- Separate app identity to avoid signature conflict with 0.3.1.
- Validated local SQLite backup import and export using Android's file picker.
- Existing database is backed up before import; failed import restores the previous database.
- Existing 0.3.1 schema is upgraded by SQLiteOpenHelper after import.
- Upstox token must be re-entered because the old Android Keystore key belongs to the old app identity.

## Persistent future signing

The release workflow signs updates only when these GitHub Actions repository secrets are configured:
- `ATHENA_KEYSTORE_BASE64`
- `ATHENA_KEYSTORE_PASSWORD`
- `ATHENA_KEY_ALIAS`
- `ATHENA_KEY_PASSWORD`

Never commit the keystore or its passwords to this public repository. A debug APK is still produced for CI diagnostics, but it is not the durable update channel.
