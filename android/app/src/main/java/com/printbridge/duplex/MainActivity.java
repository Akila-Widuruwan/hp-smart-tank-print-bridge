package com.printbridge.duplex;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.print.PrintAttributes;
import android.print.PrintManager;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.util.Base64;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URLEncoder;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final int PICK_REQUEST = 1001;
    private static final String BASE_URL = "https://duplex.local/";
    private static final String PREFS = "duplex_prefs";

    private WebView webView;
    private boolean pageReady = false;
    private List<Uri> pendingSharedUris = null;
    private final ExecutorService ioPool = Executors.newCachedThreadPool();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private File currentPart1;
    private File currentPart2;
    private String displayName1 = "part1_odd.pdf";
    private String displayName2 = "part2_even.pdf";
    private int oddPages = 1;
    private int evenPdfPages = 1;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);

        final FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF1D4ED8);
        if (Build.VERSION.SDK_INT >= 35) {
            root.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
                @Override
                public WindowInsets onApplyWindowInsets(View v, WindowInsets insets) {
                    Insets bars = insets.getInsets(WindowInsets.Type.systemBars());
                    v.setPadding(0, bars.top, 0, bars.bottom);
                    return insets;
                }
            });
        }
        webView = new WebView(this);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
        root.addView(webView, lp);
        setContentView(root);

        WebView.setWebContentsDebuggingEnabled(true);
        setupWebView();
        webView.loadUrl(BASE_URL + "index.html");

        handleIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void setupWebView() {
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setBuiltInZoomControls(false);

        webView.setWebChromeClient(new WebChromeClient());
        webView.addJavascriptInterface(new Bridge(), "AndroidBridge");
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (url.startsWith(BASE_URL)) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                } catch (Exception e) {
                    toast("No app can open that link");
                }
                return true;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                String path = request.getUrl().getPath();
                if (path == null) return null;
                if (path.equals("/") || path.equals("/index.html")) {
                    return assetResponse("index.html", "text/html", "utf-8");
                }
                if (path.equals("/app.js")) {
                    return assetResponse("app.js", "application/javascript", "utf-8");
                }
                if (path.equals("/pdf-lib.min.js")) {
                    return assetResponse("pdf-lib.min.js", "application/javascript", "utf-8");
                }
                if (path.equals("/input.pdf")) {
                    File f = new File(new File(getCacheDir(), "inbox"), "input.pdf");
                    if (!f.exists()) return null;
                    try {
                        Map<String, String> headers = new HashMap<String, String>();
                        headers.put("Access-Control-Allow-Origin", "*");
                        headers.put("Cache-Control", "no-store");
                        headers.put("Content-Length", String.valueOf(f.length()));
                        return new WebResourceResponse("application/pdf", "binary", 200, "OK", headers, new FileInputStream(f));
                    } catch (IOException e) {
                        return null;
                    }
                }
                return null;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                pageReady = true;
                sendBridgeInfo();
                if (pendingSharedUris != null && !pendingSharedUris.isEmpty()) {
                    List<Uri> u = pendingSharedUris;
                    pendingSharedUris = null;
                    ingestUris(u);
                }
            }
        });
    }

    private WebResourceResponse assetResponse(String assetName, String mime, String encoding) {
        try {
            Map<String, String> headers = new HashMap<String, String>();
            headers.put("Access-Control-Allow-Origin", "*");
            return new WebResourceResponse(mime, encoding, 200, "OK", headers, getAssets().open(assetName));
        } catch (IOException e) {
            return null;
        }
    }

    private void sendBridgeInfo() {
        String ip = getSharedPreferences(PREFS, MODE_PRIVATE).getString("bridge_ip", "");
        JSONObject o = new JSONObject();
        try {
            o.put("type", "bridgeInfo");
            o.put("ip", ip);
        } catch (Exception ignored) { }
        sendEvent(o);
    }

    private void sendEvent(final JSONObject obj) {
        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                if (!pageReady || webView == null) return;
                String js = "window.App && App.onNativeEvent(" + JSONObject.quote(obj.toString()) + ")";
                webView.evaluateJavascript(js, null);
            }
        });
    }

    private void sendProgress(final String text) {
        JSONObject o = new JSONObject();
        try { o.put("type", "progress"); o.put("text", text); } catch (Exception ignored) { }
        sendEvent(o);
    }

    private void sendError(final String text) {
        JSONObject o = new JSONObject();
        try { o.put("type", "error"); o.put("text", text); } catch (Exception ignored) { }
        sendEvent(o);
    }

    private void sendToast(final String text) {
        JSONObject o = new JSONObject();
        try { o.put("type", "toast"); o.put("text", text); } catch (Exception ignored) { }
        sendEvent(o);
    }

    private void toast(String msg) {
        Toast.makeText(this, msg, Toast.LENGTH_LONG).show();
    }

    private void handleIntent(Intent intent) {
        if (intent == null) return;
        String action = intent.getAction();
        List<Uri> uris = new ArrayList<Uri>();
        try {
            if (Intent.ACTION_SEND.equals(action)) {
                Uri u = intent.getParcelableExtra(Intent.EXTRA_STREAM);
                if (u == null) u = intent.getData();
                if (u != null) uris.add(u);
            } else if (Intent.ACTION_SEND_MULTIPLE.equals(action)) {
                ArrayList<Uri> list = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                if (list != null) uris.addAll(list);
            } else if (Intent.ACTION_VIEW.equals(action)) {
                Uri u = intent.getData();
                if (u != null) uris.add(u);
            }
        } catch (Exception ignored) { }

        if (!uris.isEmpty()) {
            if (pageReady) ingestUris(uris);
            else pendingSharedUris = uris;
        }
    }

    private void openPicker() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/pdf", "image/*"});
        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        try {
            startActivityForResult(intent, PICK_REQUEST);
        } catch (ActivityNotFoundException e) {
            Intent fallback = new Intent(Intent.ACTION_GET_CONTENT);
            fallback.setType("*/*");
            fallback.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/pdf", "image/*"});
            fallback.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
            startActivityForResult(Intent.createChooser(fallback, "Choose PDF or photos"), PICK_REQUEST);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == PICK_REQUEST && resultCode == RESULT_OK && data != null) {
            List<Uri> uris = new ArrayList<Uri>();
            ClipData clip = data.getClipData();
            if (clip != null) {
                for (int i = 0; i < clip.getItemCount(); i++) {
                    Uri u = clip.getItemAt(i).getUri();
                    if (u != null) uris.add(u);
                }
            } else if (data.getData() != null) {
                uris.add(data.getData());
            }
            if (!uris.isEmpty()) ingestUris(uris);
        }
    }

    private void ingestUris(final List<Uri> uris) {
        ioPool.execute(new Runnable() {
            @Override
            public void run() {
                try {
                    sendProgress(uris.size() > 1 ? "Converting " + uris.size() + " photos to PDF..." : "Reading file...");
                    ContentResolver cr = getContentResolver();
                    File inboxDir = new File(getCacheDir(), "inbox");
                    inboxDir.mkdirs();
                    File outPdf = new File(inboxDir, "input.pdf");

                    if (uris.size() == 1) {
                        Uri uri = uris.get(0);
                        String name = queryDisplayName(cr, uri);
                        String mime = cr.getType(uri);
                        boolean looksPdf = isPdfFile(cr, uri) || (mime != null && mime.equals("application/pdf"))
                                || (name != null && name.toLowerCase(Locale.ROOT).endsWith(".pdf"));
                        if (looksPdf) {
                            copyUriToFile(cr, uri, outPdf);
                            if (name == null || name.trim().isEmpty()) name = "Shared document.pdf";
                            final String fname = name;
                            runOnUiThread(new Runnable() { @Override public void run() { sendReadyToSplit(fname); } });
                        } else {
                            sendProgress("Converting photo to printable PDF...");
                            ImageToPdf.convert(getApplicationContext(), uris, outPdf);
                            final String fname = stripExt(name != null ? name : "Photo") + ".pdf";
                            runOnUiThread(new Runnable() { @Override public void run() { sendReadyToSplit(fname); } });
                        }
                    } else {
                        // Multiple selected: photos combined into one PDF in natural filename order
                        ImageToPdf.convert(getApplicationContext(), uris, outPdf);
                        String stamp = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
                        final String fname = "Photos_" + stamp + ".pdf";
                        runOnUiThread(new Runnable() { @Override public void run() { sendReadyToSplit(fname); } });
                    }
                } catch (Exception e) {
                    sendError("Could not open that file: " + e.getMessage() + ". Please pick a PDF or photos.");
                }
            }
        });
    }

    private void sendReadyToSplit(String fileName) {
        JSONObject o = new JSONObject();
        try {
            o.put("type", "readyToSplit");
            o.put("name", fileName);
        } catch (Exception ignored) { }
        sendEvent(o);
    }

    private void copyUriToFile(ContentResolver cr, Uri uri, File dest) throws IOException {
        InputStream in = cr.openInputStream(uri);
        if (in == null) throw new IOException("Cannot read selected file");
        FileOutputStream out = new FileOutputStream(dest);
        try {
            byte[] buf = new byte[65536];
            int r;
            while ((r = in.read(buf)) > 0) out.write(buf, 0, r);
            out.flush();
        } finally {
            try { in.close(); } catch (IOException ignored) { }
            out.close();
        }
    }

    private String queryDisplayName(ContentResolver cr, Uri uri) {
        Cursor c = null;
        try {
            c = cr.query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null);
            if (c != null && c.moveToFirst()) {
                String n = c.getString(0);
                if (n != null && !n.trim().isEmpty()) return n;
            }
        } catch (Exception ignored) {
        } finally {
            if (c != null) c.close();
        }
        return uri.getLastPathSegment();
    }

    private boolean isPdfFile(ContentResolver cr, Uri uri) {
        InputStream in = null;
        try {
            in = cr.openInputStream(uri);
            if (in == null) return false;
            byte[] head = new byte[5];
            int n = in.read(head);
            return n == 5 && head[0] == '%' && head[1] == 'P' && head[2] == 'D' && head[3] == 'F';
        } catch (Exception e) {
            return false;
        } finally {
            if (in != null) try { in.close(); } catch (IOException ignored) { }
        }
    }

    private static String stripExt(String s) {
        int dot = s.lastIndexOf('.');
        return dot > 0 ? s.substring(0, dot) : s;
    }

    private File partFile(int part) {
        File dir = new File(getFilesDir(), "pdfs");
        return new File(dir, part == 1 ? "part1.pdf" : "part2.pdf");
    }

    private void printViaPlugin(final int part) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                File f = partFile(part);
                if (!f.exists()) {
                    sendError("File not ready yet. Please pick the PDF again.");
                    return;
                }
                PrintManager pm = (PrintManager) getSystemService(Context.PRINT_SERVICE);
                String label = part == 1 ? displayName1 : displayName2;
                int count = part == 1 ? oddPages : evenPdfPages;
                PrintAttributes attrs = new PrintAttributes.Builder()
                        .setMediaSize(PrintAttributes.MediaSize.ISO_A4)
                        .build();
                pm.print("Duplex File " + part + " - " + label, new PdfPrintAdapter(MainActivity.this, f, label, count), attrs);
                JSONObject ev = new JSONObject();
                try { ev.put("type", "partPrinted"); ev.put("part", part); ev.put("ipp", false); } catch (Exception ignored) { }
                sendEvent(ev);
            }
        });
    }

    private void savePdfToDownloads(int part) {
        final File src = partFile(part);
        final String name = part == 1 ? displayName1 : displayName2;
        ioPool.execute(new Runnable() {
            @Override
            public void run() {
                try {
                    ContentResolver cr = getContentResolver();
                    android.content.ContentValues values = new android.content.ContentValues();
                    values.put(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, name);
                    values.put(android.provider.MediaStore.MediaColumns.MIME_TYPE, "application/pdf");
                    values.put(android.provider.MediaStore.MediaColumns.RELATIVE_PATH,
                            android.os.Environment.DIRECTORY_DOWNLOADS + "/Duplex Helper");
                    Uri collection = android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI;
                    Uri item = cr.insert(collection, values);
                    if (item == null) throw new IOException("Could not create file in Downloads");
                    OutputStream out = cr.openOutputStream(item);
                    FileInputStream in = new FileInputStream(src);
                    try {
                        byte[] buf = new byte[65536];
                        int r;
                        while ((r = in.read(buf)) > 0) out.write(buf, 0, r);
                        out.flush();
                    } finally {
                        in.close();
                        if (out != null) out.close();
                    }
                    sendToast("Saved to Downloads/Duplex Helper/" + name);
                } catch (Exception e) {
                    sendToast("Save failed: " + e.getMessage());
                }
            }
        });
    }

    private void sharePdf(int part) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                File f = partFile(part);
                if (!f.exists()) { toast("PDF not ready yet"); return; }
                String name = part == 1 ? displayName1 : displayName2;
                Uri uri = new Uri.Builder()
                        .scheme("content")
                        .authority(PdfProvider.AUTHORITY)
                        .appendPath(part == 1 ? "part1.pdf" : "part2.pdf")
                        .build();
                Intent intent = new Intent(Intent.ACTION_SEND);
                intent.setType("application/pdf");
                intent.putExtra(Intent.EXTRA_STREAM, uri);
                intent.putExtra(Intent.EXTRA_SUBJECT, name);
                intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                try {
                    startActivity(Intent.createChooser(intent, "Share / Open with"));
                } catch (ActivityNotFoundException e) {
                    toast("No app available to open PDF");
                }
            }
        });
    }

    public class Bridge {
        @JavascriptInterface
        public void pickFile() {
            runOnUiThread(new Runnable() { @Override public void run() { openPicker(); } });
        }

        @JavascriptInterface
        public void openPrintSettings() {
            runOnUiThread(new Runnable() {
                @Override public void run() {
                    try {
                        startActivity(new Intent(Settings.ACTION_PRINT_SETTINGS));
                    } catch (Exception e) {
                        startActivity(new Intent(Settings.ACTION_SETTINGS));
                    }
                }
            });
        }

        @JavascriptInterface
        public void openUrl(final String url) {
            runOnUiThread(new Runnable() {
                @Override public void run() {
                    try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); }
                    catch (Exception e) { toast("Could not open link"); }
                }
            });
        }

        @JavascriptInterface
        public void onSplitComplete(String json) {
            try {
                JSONObject o = new JSONObject(json);
                byte[] odd = Base64.decode(o.getString("b64Odd"), Base64.DEFAULT);
                byte[] even = Base64.decode(o.getString("b64Even"), Base64.DEFAULT);
                File dir = new File(getFilesDir(), "pdfs");
                dir.mkdirs();
                File f1 = new File(dir, "part1.pdf");
                File f2 = new File(dir, "part2.pdf");
                writeBytes(f1, odd);
                writeBytes(f2, even);
                displayName1 = o.optString("name1", "part1_odd.pdf");
                displayName2 = o.optString("name2", "part2_even.pdf");
                oddPages = o.optInt("oddPages", 1);
                evenPdfPages = o.optInt("evenPdfPages", 1);
                getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                        .putString("disp1", displayName1).putString("disp2", displayName2).apply();
            } catch (Exception e) {
                sendError("Could not store split PDFs: " + e.getMessage());
            }
        }

        private void writeBytes(File f, byte[] bytes) throws IOException {
            FileOutputStream fos = new FileOutputStream(f);
            try {
                fos.write(bytes);
                fos.flush();
            } finally {
                fos.close();
            }
        }

        @JavascriptInterface
        public void printPart(final int part, final String method, final boolean monochrome) {
            if ("direct".equals(method)) {
                ioPool.execute(new Runnable() {
                    @Override public void run() {
                        try {
                            String host = getSharedPreferences(PREFS, MODE_PRIVATE).getString("bridge_ip", "");
                            IppClient.printPdf(host, 631, partFile(part),
                                    (part == 1 ? displayName1 : displayName2), 1, monochrome);
                            JSONObject ev = new JSONObject();
                            ev.put("type", "partPrinted");
                            ev.put("part", part);
                            ev.put("ipp", true);
                            ev.put("host", host);
                            sendEvent(ev);
                        } catch (Exception e) {
                            sendError("Direct Wi-Fi print failed: " + e.getMessage()
                                    + ". Check Wi-Fi / bridge IP, or switch Print method to Mopria / Plugin.");
                        }
                    }
                });
            } else {
                printViaPlugin(part);
            }
        }

        @JavascriptInterface
        public void savePdf(int part) { savePdfToDownloads(part); }

        @JavascriptInterface
        public void sharePdf(int part) { sharePdf(part); }

        @JavascriptInterface
        public void setBridgeIp(String ip) {
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("bridge_ip", ip).apply();
        }

        @JavascriptInterface
        public String getBridgeIp() {
            return getSharedPreferences(PREFS, MODE_PRIVATE).getString("bridge_ip", "");
        }

        @JavascriptInterface
        public void setPrintMethod(String m) {
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("method", m).apply();
        }

        @JavascriptInterface
        public String getPrintMethod() {
            return getSharedPreferences(PREFS, MODE_PRIVATE).getString("method", "plugin");
        }

        @JavascriptInterface
        public void discoverBridge() {
            ioPool.execute(new Runnable() {
                @Override public void run() {
                    try {
                        String pref = getSharedPreferences(PREFS, MODE_PRIVATE).getString("bridge_ip", "");
                        List<String> found = IppClient.discoverBridges(pref);
                        JSONObject ev = new JSONObject();
                        ev.put("type", "discoverResult");
                        ev.put("ok", !found.isEmpty());
                        JSONArray arr = new JSONArray();
                        for (String ip : found) arr.put(ip);
                        ev.put("ips", arr);
                        if (found.isEmpty()) ev.put("message", "No PC bridge found on Wi-Fi (port 631). Check phone Wi-Fi and make sure Print Bridge is running on the PC.");
                        else {
                            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("bridge_ip", found.get(0)).apply();
                            ev.put("message", "Found bridge at " + found.get(0));
                        }
                        sendEvent(ev);
                    } catch (Exception e) {
                        JSONObject ev = new JSONObject();
                        try { ev.put("type", "discoverResult"); ev.put("ok", false); ev.put("message", "Discovery failed: " + e.getMessage()); } catch (Exception ignored) { }
                        sendEvent(ev);
                    }
                }
            });
        }
    }
}
