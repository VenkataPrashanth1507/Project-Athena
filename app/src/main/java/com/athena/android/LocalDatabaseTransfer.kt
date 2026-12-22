package com.athena.android

import android.content.Context
import android.net.Uri
import android.database.sqlite.SQLiteDatabase
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream

object LocalDatabaseTransfer {
    fun export(context: Context, destination: Uri) {
        val source = context.getDatabasePath("athena-local.db")
        require(source.exists() && source.length() > 0) { "Local Athena database was not found." }
        context.contentResolver.openOutputStream(destination, "w").use { output ->
            requireNotNull(output) { "Could not open the selected backup destination." }
            FileInputStream(source).use { input -> input.copyTo(output) }
            output.flush()
        }
    }

    fun restore(context: Context, source: Uri) {
        val dbFile = context.getDatabasePath("athena-local.db")
        val temp = File(dbFile.parentFile, "athena-local.import.tmp")
        val backup = File(dbFile.parentFile, "athena-local.pre-import.db")
        temp.delete()
        context.contentResolver.openInputStream(source).use { input ->
            requireNotNull(input) { "Could not open the selected Athena backup." }
            FileOutputStream(temp).use { output -> input.copyTo(output); output.fd.sync() }
        }
        require(temp.length() > 0) { "The selected backup is empty." }
        val check = SQLiteDatabase.openDatabase(temp.absolutePath, null, SQLiteDatabase.OPEN_READONLY)
        try {
            val tables = mutableSetOf<String>()
            check.rawQuery("SELECT name FROM sqlite_master WHERE type='table'", null).use { c ->
                while (c.moveToNext()) tables += c.getString(0)
            }
            require("instruments" in tables && "candles" in tables && "corporate_actions" in tables) {
                "This file is not an Athena local database."
            }
            val instruments = check.rawQuery("SELECT COUNT(*) FROM instruments", null).use { c -> c.moveToFirst(); c.getLong(0) }
            val candles = check.rawQuery("SELECT COUNT(*) FROM candles", null).use { c -> c.moveToFirst(); c.getLong(0) }
            require(instruments > 0 && candles > 0) { "The selected backup contains no usable instrument/candle corpus." }
            check.rawQuery("PRAGMA quick_check", null).use { c ->
                require(c.moveToFirst() && c.getString(0) == "ok") { "The SQLite backup did not pass its integrity check." }
            }
        } finally { check.close() }

        if (backup.exists()) backup.delete()
        if (dbFile.exists()) require(dbFile.renameTo(backup)) { "Could not preserve the current database before import." }
        if (!temp.renameTo(dbFile)) {
            if (backup.exists()) backup.renameTo(dbFile)
            throw IllegalStateException("Could not activate the imported database. The previous database was restored.")
        }
        File(dbFile.parentFile, "athena-local.db-wal").delete()
        File(dbFile.parentFile, "athena-local.db-shm").delete()
    }
}
