# Duplex Helper for Android (APK)

Native Android companion to **Duplex Helper.html** and **HP Smart Tank Print Bridge**.
Pick a PDF or photos, print **File 1**, flip the whole stack once, print **File 2** — and the
finished stack is in normal `1, 2, 3` reading order.

<p>
  <img src="docs/home.png" width="260" alt="Home screen" />
  <img src="docs/ready.png" width="260" alt="Ready to print" />
  <img src="docs/print-dialog.png" width="260" alt="System print dialog" />
</p>

## Features

- **Exact Duplex Helper page order** — uses `pdf-lib` (embedded locally from the original HTML):
  - `name_1_odd.pdf`: odd pages in reverse order (`5, 3, 1`).
  - `name_2_even.pdf`: even pages in reverse order (`6, 4, 2`); when total pages are odd, a
    leading blank page (sized like the last page) keeps the last sheet's back empty.
- **Works with Mopria / HP Print Service Plugin / Samsung Default Print Service**
  (`Print method → Mopria / Plugin`): tapping **Print File 1 Now** or **Print File 2 Now**
  calls Android's native `PrintManager.print(...)` with a custom `PrintDocumentAdapter`
  that streams the PDF directly to the print spooler — no downloading files and hunting
  for them in a file manager.
- **Built-in Direct Wi-Fi IPP mode** (`Print method → Direct Wi-Fi (No plugin)`):
  sends IPP 1.1 `Print-Job` (`application/pdf`) straight to the PC bridge on TCP 631, with
  **Find** auto-discovery of bridges on the phone's Wi-Fi `/24` subnet, and optional
  **monochrome (black & white)** printing.
- **Flexible input**: `ACTION_OPEN_DOCUMENT` multi-picker (one PDF or multiple photos),
  Share / Open with from WhatsApp, Files or Gallery (`ACTION_SEND`, `ACTION_SEND_MULTIPLE`,
  `ACTION_VIEW`). Photos are converted to a clean A4 PDF with EXIF orientation corrected
  and natural filename ordering (`IMG_1`, `IMG_2`, `IMG_10`).
- **Save to Downloads** (`Downloads/Duplex Helper/`) and **Share / Open** generated PDFs
  via a zero-dependency `ContentProvider`.
- **Offline & private**: PDFs are split locally on the phone; nothing is uploaded to any cloud.

## Requirements on the phone

- Android 10 (API 29) or newer.
- For **Mopria / Plugin** method: **Mopria Print Service** (`org.mopria.printplugin`) enabled
  in Android Print Settings (and Default Print Service disabled to avoid duplicate printers),
  phone on the same Wi-Fi as the PC bridge. Keep **Two-sided = OFF** in the print dialog.
- For **Direct Wi-Fi** method: only the **HP Smart Tank Print Bridge** PC app running on the
  PC and phone connected to the same Wi-Fi. No print plugin needed.

## Building (no Gradle, no Android Studio required)

Requires only a **JDK (17/21+)**, **Python 3**, and the **Android SDK**
(`platforms;android-35` and `build-tools;35.0.0`). Uses `aapt2`, `javac`, `d8`, `zipalign`
and `apksigner` directly so the build has zero Gradle/Maven dependencies and finishes in seconds.

```bash
python android/build_apk.py
```

- On first run a local release keystore is generated at `android/keystore/duplex-release.jks`
  with its password stored in `android/keystore/keystore.properties` (**both gitignored**).
  **Back up that folder** — you need the same key to install future updates over an
  existing installation.
- Output APK: `android/dist/Duplex-Helper-Android-v1.0.0.apk`.

## Continuous integration

`.github/workflows/android.yml` builds and verifies the signed APK on every push/PR touching
`android/` and can attach it to a release (`workflow_dispatch` with a `release_tag`, or pushing
an `android-v*` tag). CI signs with the same key when these GitHub repository secrets are set:

- `ANDROID_KEYSTORE_BASE64` (base64 of `duplex-release.jks`)
- `ANDROID_KEYSTORE_PASSWORD`
- `ANDROID_KEY_ALIAS` (`duplex`)
- `ANDROID_KEY_PASSWORD`

## Architecture notes

| File | Responsibility |
|---|---|
| `MainActivity.java` | Full-screen WebView served via local `shouldInterceptRequest` (`https://duplex.local/`), `PrintManager` jobs, SAF picker, Share intents, MediaStore saving, bridge discovery/IPP threading |
| `PdfPrintAdapter.java` | Streams `part1.pdf` / `part2.pdf` to the Android print spooler on a worker thread with cancellation support |
| `ImageToPdf.java` | Downscales photos to ≤2400 px, applies EXIF rotation, centres on white A4 pages |
| `IppClient.java` | Hand-built IPP 1.1 `Print-Job` (charset, natural-language, printer-uri, job-name, document-format, copies, color-mode, orientation) with fixed-length HTTP POST; parallel `/24` bridge discovery |
| `PdfProvider.java` | Minimal read-only `ContentProvider` exposing `part1.pdf`/`part2.pdf` with friendly display names |
| `assets/app.js` + `assets/pdf-lib.min.js` | Exact Duplex Helper splitting algorithm and mobile UI; bridges to Java via `window.AndroidBridge` |
