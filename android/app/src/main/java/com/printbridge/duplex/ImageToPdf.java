package com.printbridge.duplex;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.pdf.PdfDocument;
import android.net.Uri;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/**
 * Converts one or more phone photos into a clean A4 PDF (with EXIF orientation applied)
 * so photos of notes/handouts can go through the exact same duplex page splitter.
 */
public class ImageToPdf {
    private static final int PAGE_W = 595; // A4 at 72pt
    private static final int PAGE_H = 842;
    private static final int MAX_DIM = 2400;

    public static File convert(Context context, List<Uri> uris, File outFile) throws IOException {
        List<Uri> ordered = sortUrisNaturally(context, uris);
        PdfDocument doc = new PdfDocument();
        try {
            int pageNum = 1;
            for (Uri uri : ordered) {
                Bitmap bmp = decodeScaled(context, uri, MAX_DIM);
                if (bmp == null) throw new IOException("Could not decode an image.");
                int orientation = readExifOrientation(context, uri);
                bmp = applyOrientation(bmp, orientation);

                PdfDocument.PageInfo info = new PdfDocument.PageInfo.Builder(PAGE_W, PAGE_H, pageNum++).create();
                PdfDocument.Page page = doc.startPage(info);
                Canvas canvas = page.getCanvas();
                canvas.drawColor(Color.WHITE);

                float margin = 24f;
                float availW = PAGE_W - 2 * margin;
                float availH = PAGE_H - 2 * margin;
                float scale = Math.min(availW / bmp.getWidth(), availH / bmp.getHeight());
                float drawW = bmp.getWidth() * scale;
                float drawH = bmp.getHeight() * scale;
                float left = (PAGE_W - drawW) / 2f;
                float top = (PAGE_H - drawH) / 2f;

                Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
                canvas.drawBitmap(bmp, null, new RectF(left, top, left + drawW, top + drawH), paint);
                doc.finishPage(page);
                bmp.recycle();
            }
            File parent = outFile.getParentFile();
            if (parent != null) parent.mkdirs();
            FileOutputStream fos = new FileOutputStream(outFile);
            try {
                doc.writeTo(fos);
                fos.flush();
            } finally {
                fos.close();
            }
        } finally {
            doc.close();
        }
        return outFile;
    }

    private static Bitmap decodeScaled(Context context, Uri uri, int maxDim) throws IOException {
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        InputStream in1 = context.getContentResolver().openInputStream(uri);
        if (in1 == null) throw new IOException("Cannot open image");
        try { BitmapFactory.decodeStream(in1, null, bounds); } finally { in1.close(); }

        int w = bounds.outWidth, h = bounds.outHeight;
        if (w <= 0 || h <= 0) throw new IOException("Invalid image dimensions");
        int sample = 1;
        while ((w / sample) > maxDim || (h / sample) > maxDim) sample *= 2;

        BitmapFactory.Options opts = new BitmapFactory.Options();
        opts.inSampleSize = sample;
        InputStream in2 = context.getContentResolver().openInputStream(uri);
        if (in2 == null) throw new IOException("Cannot open image");
        try {
            Bitmap bmp = BitmapFactory.decodeStream(in2, null, opts);
            if (bmp == null) throw new IOException("Image decode failed");
            return bmp;
        } finally {
            in2.close();
        }
    }

    private static Bitmap applyOrientation(Bitmap bmp, int orientation) {
        Matrix m = new Matrix();
        switch (orientation) {
            case 3: m.postRotate(180); break;
            case 6: m.postRotate(90); break;
            case 8: m.postRotate(270); break;
            default: return bmp;
        }
        Bitmap rotated = Bitmap.createBitmap(bmp, 0, 0, bmp.getWidth(), bmp.getHeight(), m, true);
        if (rotated != bmp) bmp.recycle();
        return rotated;
    }

    /** Minimal JPEG EXIF orientation parser (pure JDK stream read). */
    private static int readExifOrientation(Context context, Uri uri) {
        try {
            InputStream in = context.getContentResolver().openInputStream(uri);
            if (in == null) return 1;
            try {
                byte[] data = readAll(in);
                if (data.length < 4 || (data[0] & 0xFF) != 0xFF || (data[1] & 0xFF) != 0xD8) return 1;
                int pos = 2;
                while (pos + 4 <= data.length) {
                    if ((data[pos] & 0xFF) != 0xFF) break;
                    int marker = data[pos + 1] & 0xFF;
                    int len = ((data[pos + 2] & 0xFF) << 8) | (data[pos + 3] & 0xFF);
                    if (len < 2) break;
                    if (marker == 0xE1 && pos + 10 + len <= data.length) {
                        // Check "Exif\0\0"
                        if (data[pos + 4] == 'E' && data[pos + 5] == 'x' && data[pos + 6] == 'i' && data[pos + 7] == 'f') {
                            int tiff = pos + 10;
                            int endian = (data[tiff] & 0xFF) | ((data[tiff + 1] & 0xFF) << 8);
                            boolean little = endian == 0x4949;
                            int ifdOffset = readInt(data, tiff + 4, little);
                            int ifd = tiff + ifdOffset;
                            if (ifd + 2 > data.length) return 1;
                            int entries = readShort(data, ifd, little);
                            for (int i = 0; i < entries; i++) {
                                int entry = ifd + 2 + i * 12;
                                if (entry + 12 > data.length) break;
                                if (readShort(data, entry, little) == 0x0112) {
                                    return readShort(data, entry + 8, little);
                                }
                            }
                        }
                    }
                    if (marker == 0xDA) break;
                    pos += 2 + len;
                }
            } finally {
                in.close();
            }
        } catch (Exception ignored) { }
        return 1;
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int r;
        while ((r = in.read(buf)) != -1) out.write(buf, 0, r);
        return out.toByteArray();
    }

    private static int readShort(byte[] b, int off, boolean little) {
        if (little) return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8);
        return ((b[off] & 0xFF) << 8) | (b[off + 1] & 0xFF);
    }

    private static int readInt(byte[] b, int off, boolean little) {
        if (little) return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8) | ((b[off + 2] & 0xFF) << 16) | ((b[off + 3] & 0xFF) << 24);
        return ((b[off] & 0xFF) << 24) | ((b[off + 1] & 0xFF) << 16) | ((b[off + 2] & 0xFF) << 8) | (b[off + 3] & 0xFF);
    }

    private static List<Uri> sortUrisNaturally(Context context, List<Uri> input) {
        List<Uri> list = new ArrayList<Uri>(input);
        if (list.size() < 2) return list;
        Collections.sort(list, new Comparator<Uri>() {
            @Override
            public int compare(Uri a, Uri b) {
                return naturalCompare(queryName(context, a), queryName(context, b));
            }
        });
        return list;
    }

    private static String queryName(Context context, Uri uri) {
        android.database.Cursor c = null;
        try {
            c = context.getContentResolver().query(uri, new String[]{android.provider.OpenableColumns.DISPLAY_NAME}, null, null, null);
            if (c != null && c.moveToFirst()) return c.getString(0);
        } catch (Exception ignored) {
        } finally {
            if (c != null) c.close();
        }
        return uri.getLastPathSegment() != null ? uri.getLastPathSegment() : "";
    }

    static int naturalCompare(String a, String b) {
        if (a == null || b == null) return 0;
        a = a.toLowerCase(); b = b.toLowerCase();
        int i = 0, j = 0;
        while (i < a.length() && j < b.length()) {
            char ca = a.charAt(i), cb = b.charAt(j);
            if (Character.isDigit(ca) && Character.isDigit(cb)) {
                int si = i, sj = j;
                while (i < a.length() && Character.isDigit(a.charAt(i))) i++;
                while (j < b.length() && Character.isDigit(b.charAt(j))) j++;
                Long na = Long.parseLong(a.substring(si, i));
                Long nb = Long.parseLong(b.substring(sj, j));
                int c = na.compareTo(nb);
                if (c != 0) return c;
            } else {
                if (ca != cb) return Character.compare(ca, cb);
                i++; j++;
            }
        }
        return Integer.compare(a.length() - i, b.length() - j);
    }
}
