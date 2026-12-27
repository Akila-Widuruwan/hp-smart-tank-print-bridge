package com.printbridge.duplex;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;

/**
 * Minimal read-only content provider (no AndroidX needed) so "Share / Open" can hand
 * part1.pdf / part2.pdf to Mopria, HP Smart, Drive, WhatsApp, PDF viewers, etc.
 */
public class PdfProvider extends ContentProvider {
    public static final String AUTHORITY = "com.printbridge.duplex.files";

    @Override
    public boolean onCreate() {
        return true;
    }

    private File resolve(Uri uri) {
        String last = uri.getLastPathSegment();
        if (last == null) return null;
        if (!last.equals("part1.pdf") && !last.equals("part2.pdf")) return null;
        Context ctx = getContext();
        if (ctx == null) return null;
        return new File(new File(ctx.getFilesDir(), "pdfs"), last);
    }

    @Override
    public String getType(Uri uri) {
        return "application/pdf";
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        File file = resolve(uri);
        if (file == null || !file.exists()) return null;
        Context ctx = getContext();
        SharedPreferences prefs = ctx != null ? ctx.getSharedPreferences("duplex_prefs", Context.MODE_PRIVATE) : null;
        boolean isOne = "part1.pdf".equals(uri.getLastPathSegment());
        String displayName = prefs != null ? prefs.getString(isOne ? "disp1" : "disp2", uri.getLastPathSegment()) : uri.getLastPathSegment();

        MatrixCursor cursor = new MatrixCursor(new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE});
        cursor.addRow(new Object[]{displayName, file.length()});
        return cursor;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws java.io.FileNotFoundException {
        File file = resolve(uri);
        if (file == null || !file.exists()) throw new java.io.FileNotFoundException("No such PDF");
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) { return null; }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) { return 0; }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) { return 0; }
}
