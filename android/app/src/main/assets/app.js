(function () {
  "use strict";

  var PDFDocument = PDFLib.PDFDocument;
  var state = {
    total: 0,
    oddCount: 0,
    evenCount: 0,
    name1: "",
    name2: "",
    oddBytes: null,
    evenBytes: null,
    method: "plugin",
    sourceName: ""
  };

  var $ = function (id) { return document.getElementById(id); };
  var toastTimer = null;

  function isNative() {
    return typeof window.AndroidBridge !== "undefined" && window.AndroidBridge !== null;
  }

  function showBanner(el, text, kind) {
    el.textContent = text;
    el.className = "banner show " + (kind || "info");
  }

  function toast(text) {
    var t = $("toast");
    t.textContent = text;
    t.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove("show"); }, 3800);
  }

  function setLoading(show, text) {
    $("loadingOverlay").classList.toggle("show", !!show);
    if (text) $("loadingText").textContent = text;
  }

  function baseName(name) {
    var clean = (name || "document").replace(/^.*[\\/]/, "");
    return clean.replace(/\.pdf$/i, "") || "document";
  }

  function bytesToBase64(bytes) {
    var binary = "";
    var chunk = 0x8000;
    for (var i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function downloadBrowser(bytes, filename) {
    var blob = new Blob([bytes], { type: "application/pdf" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }

  // Exact splitting logic from Duplex Helper.html:
  // Pass 1: odd pages (1,3,5...) in reverse order.
  // Pass 2: even pages (2,4,6...) in reverse order; leading blank page if odd total.
  async function splitPdf(bytes) {
    var src = await PDFDocument.load(bytes, { ignoreEncryption: true });
    var n = src.getPageCount();
    if (n === 0) throw new Error("That PDF has no pages.");

    var odd = await PDFDocument.create();
    for (var i = n - 1; i >= 0; i--) {
      if ((i + 1) % 2 === 1) {
        var op = await odd.copyPages(src, [i]);
        odd.addPage(op[0]);
      }
    }

    var even = await PDFDocument.create();
    if (n % 2 === 1) {
      var sz = src.getPage(n - 1).getSize();
      even.addPage([sz.width, sz.height]);
    }
    for (var j = n - 1; j >= 0; j--) {
      if ((j + 1) % 2 === 0) {
        var ep = await even.copyPages(src, [j]);
        even.addPage(ep[0]);
      }
    }

    return {
      n: n,
      odd: await odd.save(),
      even: await even.save(),
      oddCount: Math.ceil(n / 2),
      evenCount: Math.floor(n / 2),
      evenPdfPages: Math.floor(n / 2) + (n % 2)
    };
  }

  function renderReady(name, res) {
    state.total = res.n;
    state.oddCount = res.oddCount;
    state.evenCount = res.evenCount;
    state.oddBytes = res.odd;
    state.evenBytes = res.even;
    var base = baseName(name);
    state.name1 = base + "_1_odd.pdf";
    state.name2 = base + "_2_even.pdf";
    state.sourceName = name;

    $("docTitle").textContent = name;
    $("docMeta").textContent = res.n + " pages  •  File 1: " + res.oddCount + " page(s)  •  File 2: " + res.evenCount + " page(s)" + (res.n % 2 === 1 ? " (+1 blank)" : "");
    $("f1").textContent = state.name1;
    $("f2").textContent = state.name2;
    $("oddCount").textContent = res.oddCount;
    $("evenCount").textContent = res.evenCount + (res.n % 2 === 1 ? " (incl. blank)" : "");
    $("blankNote").style.display = (res.n % 2 === 1) ? "block" : "none";
    $("sent1").classList.remove("show");
    $("msgBanner").className = "banner";

    $("homeView").style.display = "none";
    $("readyView").style.display = "block";
    window.scrollTo(0, 0);
  }

  async function splitIncoming(fileName) {
    setLoading(true, "Splitting pages into File 1 and File 2...");
    try {
      var resp = await fetch("input.pdf?ts=" + Date.now(), { cache: "no-store" });
      if (!resp.ok) throw new Error("Could not read prepared file.");
      var buf = new Uint8Array(await resp.arrayBuffer());
      setLoading(true, "Building odd/even PDFs (" + fileName + ")...");
      var res = await splitPdf(buf);

      if (isNative()) {
        // Send to native side to store for direct PrintManager / IPP / sharing.
        window.AndroidBridge.onSplitComplete(JSON.stringify({
          name1: state.name1 || (baseName(fileName) + "_1_odd.pdf"),
          name2: state.name2 || (baseName(fileName) + "_2_even.pdf"),
          b64Odd: bytesToBase64(res.odd),
          b64Even: bytesToBase64(res.even),
          oddPages: res.oddCount,
          evenPdfPages: res.evenPdfPages
        }));
      }
      renderReady(fileName, res);
      setLoading(false);
    } catch (e) {
      setLoading(false);
      showBanner($("homeBanner"), "Could not split that PDF: " + (e && e.message ? e.message : e), "err");
      $("homeView").style.display = "block";
      $("readyView").style.display = "none";
    }
  }

  // Exposed for native Java callbacks
  window.App = {
    onNativeEvent: function (jsonStr) {
      var ev;
      try { ev = typeof jsonStr === "string" ? JSON.parse(jsonStr) : jsonStr; }
      catch (e) { return; }

      switch (ev.type) {
        case "progress":
          setLoading(true, ev.text || "Working...");
          break;
        case "readyToSplit":
          splitIncoming(ev.name || "document.pdf");
          break;
        case "error":
          setLoading(false);
          if ($("readyView").style.display === "block") {
            showBanner($("msgBanner"), ev.text || "Something went wrong.", "err");
          } else {
            showBanner($("homeBanner"), ev.text || "Something went wrong.", "err");
          }
          break;
        case "toast":
          toast(ev.text || "");
          break;
        case "partPrinted":
          if (ev.part === 1) $("sent1").classList.add("show");
          if (ev.ipp) {
            toast("Sent File " + ev.part + " to PC bridge (" + (ev.host || "") + "). Printing starts shortly.");
          }
          break;
        case "bridgeInfo":
          if (ev.ip) $("bridgeIp").value = ev.ip;
          break;
        case "discoverResult":
          if (ev.ok && ev.ips && ev.ips.length) {
            if (ev.ips.length === 1) {
              $("bridgeIp").value = ev.ips[0];
              showBanner($("msgBanner"), "Found Print Bridge at " + ev.ips[0] + ". Direct Wi-Fi printing is ready!", "ok");
            } else {
              $("bridgeIp").value = ev.ips[0];
              showBanner($("msgBanner"), "Found bridges at " + ev.ips.join(", ") + " — check the IP above.", "warn");
            }
          } else {
            showBanner($("msgBanner"), ev.message || "No bridge found on Wi-Fi. Check phone Wi-Fi and PC app.", "err");
          }
          break;
        default:
          break;
      }
    },

    setMethod: function (m) {
      state.method = m;
      $("segPlugin").classList.toggle("active", m === "plugin");
      $("segDirect").classList.toggle("active", m === "direct");
      $("pluginBox").style.display = m === "plugin" ? "block" : "none";
      $("directBox").style.display = m === "direct" ? "block" : "none";
      if (isNative()) {
        window.AndroidBridge.setBridgeIp($("bridgeIp").value.trim());
        window.AndroidBridge.setPrintMethod(m);
      }
    },

    discoverBridge: function () {
      if (!isNative()) { toast("Bridge discovery requires the Android app."); return; }
      showBanner($("msgBanner"), "Scanning Wi-Fi network for the Print Bridge... (takes a few seconds)", "info");
      window.AndroidBridge.discoverBridge();
    },

    printPart: function (part) {
      if (!isNative()) {
        downloadBrowser(part === 1 ? state.oddBytes : state.evenBytes, part === 1 ? state.name1 : state.name2);
        return;
      }
      if (state.method === "direct") {
        var ip = $("bridgeIp").value.trim();
        if (!ip) { showBanner($("msgBanner"), "Enter the PC's IP address first, or tap Find.", "warn"); return; }
        window.AndroidBridge.setBridgeIp(ip);
      }
      if (part === 1) {
        showBanner($("msgBanner"), "Sending File 1... After it prints, flip the whole stack over (Step 2) before tapping Print File 2.", "info");
      } else {
        showBanner($("msgBanner"), "Sending File 2... When it finishes, your pages should be in 1, 2, 3 order!", "ok");
      }
      var mono = $("monoCheck").checked;
      window.AndroidBridge.printPart(part, state.method, mono);
    },

    reset: function () {
      $("readyView").style.display = "none";
      $("homeView").style.display = "block";
      $("homeBanner").className = "banner";
      window.scrollTo(0, 0);
    },

    // Debug/test helper for automated verification via WebView evaluateJavascript
    getState: function () {
      return JSON.stringify({ total: state.total, oddCount: state.oddCount, evenCount: state.evenCount, method: state.method });
    }
  };

  $("pickBtn").addEventListener("click", function () {
    if (isNative()) {
      window.AndroidBridge.pickFile();
    } else {
      var inp = document.createElement("input");
      inp.type = "file";
      inp.accept = "application/pdf,.pdf";
      inp.onchange = function () {
        var f = inp.files && inp.files[0];
        if (f) f.arrayBuffer().then(function (b) {
          return splitPdf(new Uint8Array(b)).then(function (r) { renderReady(f.name, r); });
        }).catch(function (e) { showBanner($("homeBanner"), String(e), "err"); });
      };
      inp.click();
    }
  });

  var drop = $("drop");
  ["dragenter", "dragover"].forEach(function (ev) {
    drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.remove("over"); });
  });
  drop.addEventListener("drop", function (e) {
    var f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (!f) return;
    f.arrayBuffer().then(function (b) { return splitPdf(new Uint8Array(b)); })
      .then(function (r) { renderReady(f.name, r); })
      .catch(function (e) { showBanner($("homeBanner"), String(e), "err"); });
  });

  if (isNative()) {
    var savedIp = window.AndroidBridge.getBridgeIp();
    if (savedIp) $("bridgeIp").value = savedIp;
    var savedMethod = window.AndroidBridge.getPrintMethod();
    if (savedMethod === "direct") window.App.setMethod("direct");
  }
})();
