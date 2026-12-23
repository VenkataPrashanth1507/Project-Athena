package com.athena.android

import android.content.Context
import android.net.Uri
import android.database.sqlite.SQLiteDatabase
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream

/** Validated SQLite transfer for Athena's private tablet corpus. */
class AthenaDatabaseTransfer(private val context: Context, private val store: AthenaLocalStore) {
    private val databaseFile: File = context.getDatabasePath("athena-local.db")

    fun exportTo(uri: Uri) {
        store.writableDatabase.rawQuery("PRAGMA wal_checkpoint(FULL)", null).use { }
        store.close()
        context.contentResolver.openOutputStream(uri, "w")?.use { output ->
            FileInputStream(databaseFile).use { input -> input.copyTo(output) }
        } ?: error("Could not open the selected export destination.")
    }

    fun importFrom(uri: Uri): String {
        val parent = databaseFile.parentFile ?: error("Athena database directory is unavailable.")
        val staged = File(parent, "athena-import-staged.db")
        val backup = File(parent, "athena-local-" + System.currentTimeMillis() + ".backup.db")
        staged.delete()
        var replaced = false
        context.contentResolver.openInputStream(uri)?.use { input ->
            FileOutputStream(staged).use { output -> input.copyTo(output) }
        } ?: error("Could not read the selected database file.")
        try {
            validate(staged)
            store.writableDatabase.rawQuery("PRAGMA wal_checkpoint(FULL)", null).use { }
            store.close()
            if (databaseFile.exists()) databaseFile.copyTo(backup, overwrite = false)
            File(databaseFile.path + "-wal").delete()
            File(databaseFile.path + "-shm").delete()
            if (databaseFile.exists() && !databaseFile.delete()) error("Could not replace the current database. The backup is preserved.")
            if (!staged.renameTo(databaseFile)) {
                if (backup.exists()) backup.copyTo(databaseFile, overwrite = true)
                error("Database replacement failed. The previous database was restored from backup.")
            }
            replaced = true
            store.readableDatabase
            return "Import successful. Previous database backup: " + backup.name
        } catch (e: Exception) {
            staged.delete()
            if (replaced) {
                store.close()
                File(databaseFile.path + "-wal").delete()
                File(databaseFile.path + "-shm").delete()
                databaseFile.delete()
                if (backup.exists()) backup.copyTo(databaseFile, overwrite = true)
            }
            throw e
        }
    }

    private fun validate(file: File) {
        require(file.length() > 0L) { "Selected file is empty." }
        val db = SQLiteDatabase.openDatabase(file.absolutePath, null, SQLiteDatabase.OPEN_READONLY)
        try {
            val integrity = db.rawQuery("PRAGMA integrity_check", null).use { if (it.moveToFirst()) it.getString(0) else "no result" }
            require(integrity.equals("ok", ignoreCase = true)) { "SQLite integrity check failed: " + integrity }
            require(db.version in 2..4) { "Unsupported Athena database version " + db.version + ". This app supports schema versions 2 through 4." }
            val required = setOf("instruments", "candles", "corporate_actions", "sync_state")
            val found = mutableSetOf<String>()
            db.rawQuery("SELECT name FROM sqlite_master WHERE type='table'", null).use { while (it.moveToNext()) found += it.getString(0) }
            require(found.containsAll(required)) { "This is not a complete Athena database. Required tables are missing." }
            val columns = mutableSetOf<String>()
            db.rawQuery("PRAGMA table_info(instruments)", null).use { while (it.moveToNext()) columns += it.getString(1) }
            require(columns.containsAll(setOf("instrument_key", "isin", "symbol", "history_status", "history_rows"))) { "Athena instruments table has an incompatible structure." }
        } finally { db.close() }
    }
}
