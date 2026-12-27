package com.printbridge.duplex;

import android.content.Context;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.print.PageRange;
import android.print.PrintAttributes;
import android.print.PrintDocumentAdapter;
import android.print.PrintDocumentInfo;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/**
 * Streams a prepared PDF straight to Android's PrintManager (Mopria, HP Print Service Plugin,
 * Samsung Default Print Service, etc.) without saving to Downloads first.
 */
public class PdfPrintAdapter extends PrintDocumentAdapter {
    private final Context context;
    private final File pdfFile;
    private final String jobTitle;
    private final int pageCount;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private PrintAttributes lastAttributes;
    private volatile boolean cancelled;

    public PdfPrintAdapter(Context context, File pdfFile, String jobTitle, int pageCount) {
        this.context = context;
        this.pdfFile = pdfFile;
        this.jobTitle = jobTitle;
        this.pageCount = Math.max(1, pageCount);
        this.lastAttributes = null;
    }

    @Override
    public void onLayout(PrintAttributes oldAttributes,
                         PrintAttributes newAttributes,
                         CancellationSignal cancellationSignal,
                         LayoutResultCallback callback,
                         Bundle extras) {
        if (cancellationSignal.isCanceled()) {
            callback.onLayoutCancelled();
            return;
        }
        boolean changed = !newAttributes.equals(lastAttributes);
        lastAttributes = newAttributes;
        PrintDocumentInfo info = new PrintDocumentInfo.Builder(jobTitle)
                .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT)
                .setPageCount(pageCount)
                .build();
        callback.onLayoutFinished(info, changed);
    }

    @Override
    public void onWrite(final PageRange[] pages,
                        final ParcelFileDescriptor destination,
                        final CancellationSignal cancellationSignal,
                        final WriteResultCallback callback) {
        cancelled = false;
        cancellationSignal.setOnCancelListener(new CancellationSignal.OnCancelListener() {
            @Override
            public void onCancel() {
                cancelled = true;
            }
        });

        Thread worker = new Thread(new Runnable() {
            @Override
            public void run() {
                boolean ok = false;
                try {
                    InputStream in = new FileInputStream(pdfFile);
                    ParcelFileDescriptor.AutoCloseOutputStream out =
                            new ParcelFileDescriptor.AutoCloseOutputStream(destination);
                    try {
                        byte[] buffer = new byte[64 * 1024];
                        int read;
                        while ((read = in.read(buffer)) > 0) {
                            if (cancelled || cancellationSignal.isCanceled()) {
                                callbackCancelled(callback);
                                return;
                            }
                            out.write(buffer, 0, read);
                        }
                        out.flush();
                        ok = true;
                    } finally {
                        try { in.close(); } catch (IOException ignored) { }
                        try { out.close(); } catch (IOException ignored) { }
                    }
                } catch (Exception e) {
                    ok = false;
                }
                if (ok) {
                    callbackSuccess(callback);
                } else {
                    callbackFailed(callback, "Write failed");
                }
            }
        }, "DuplexPdfWrite");
        worker.start();
    }

    private void callbackSuccess(final WriteResultCallback callback) {
        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                callback.onWriteFinished(new PageRange[]{PageRange.ALL_PAGES});
            }
        });
    }

    private void callbackCancelled(final WriteResultCallback callback) {
        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                callback.onWriteCancelled();
            }
        });
    }

    private void callbackFailed(final WriteResultCallback callback, final String message) {
        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                callback.onWriteFailed(message);
            }
        });
    }

    @Override
    public void onFinish() {
        super.onFinish();
    }
}
