package com.printbridge.duplex;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Enumeration;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/**
 * Direct IPP 1.1 Print-Job client for printing straight to the PC Print Bridge (TCP 631)
 * over Wi-Fi without installing Mopria or any print plugin.
 */
public class IppClient {

    public static void printPdf(String host, int port, File pdf, String jobName, int copies, boolean monochrome) throws Exception {
        if (host == null || host.trim().isEmpty()) throw new IOException("Bridge IP address is empty");
        host = host.trim();
        if (pdf == null || !pdf.exists() || pdf.length() == 0) throw new IOException("Prepared PDF is missing");

        byte[] header = buildHeader(host, port, jobName, copies, monochrome);
        long total = header.length + pdf.length();

        URL url = new URL("http://" + host + ":" + port + "/ipp/print");
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setRequestMethod("POST");
        conn.setDoOutput(true);
        conn.setConnectTimeout(10000);
        conn.setReadTimeout(60000);
        conn.setRequestProperty("Content-Type", "application/ipp");
        // Bridge reads Content-Length (not chunked transfer encoding)
        conn.setFixedLengthStreamingMode(total);
        conn.setRequestProperty("User-Agent", "DuplexHelper-Android/1.0");

        try {
            OutputStream out = conn.getOutputStream();
            try {
                out.write(header);
                FileInputStream fis = new FileInputStream(pdf);
                try {
                    byte[] buf = new byte[65536];
                    int r;
                    while ((r = fis.read(buf)) > 0) out.write(buf, 0, r);
                } finally {
                    fis.close();
                }
                out.flush();
            } finally {
                out.close();
            }

            int httpCode = conn.getResponseCode();
            InputStream stream = httpCode >= 200 && httpCode < 400 ? conn.getInputStream() : conn.getErrorStream();
            byte[] resp = readSmall(stream);
            if (httpCode != 200) {
                throw new IOException("PC bridge returned HTTP " + httpCode);
            }
            if (resp.length < 4) throw new IOException("Invalid IPP response from bridge");
            int ippStatus = ((resp[2] & 0xFF) << 8) | (resp[3] & 0xFF);
            if (ippStatus >= 0x0400) {
                throw new IOException(String.format("Printer rejected job (IPP 0x%04X)", ippStatus));
            }
        } finally {
            conn.disconnect();
        }
    }

    private static byte[] buildHeader(String host, int port, String jobName, int copies, boolean monochrome) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        // IPP/1.1, Print-Job (0x0002), request-id 1
        b.write(new byte[]{0x02, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x01});
        // Operation attributes group
        b.write(0x01);
        attr(b, 0x47, "attributes-charset", "utf-8");
        attr(b, 0x48, "attributes-natural-language", "en");
        attr(b, 0x45, "printer-uri", "ipp://" + host + ":" + port + "/ipp/print");
        String safeJob = jobName != null ? jobName.replace("\n", " ") : "Duplex PDF";
        if (safeJob.length() > 127) safeJob = safeJob.substring(0, 127);
        attr(b, 0x42, "job-name", safeJob);
        attr(b, 0x49, "document-format", "application/pdf");

        // Job attributes group
        b.write(0x02);
        byte[] copyBytes = new byte[]{(byte) ((copies >> 24) & 0xFF), (byte) ((copies >> 16) & 0xFF), (byte) ((copies >> 8) & 0xFF), (byte) (copies & 0xFF)};
        rawAttr(b, 0x21, "copies", copyBytes);
        attr(b, 0x44, "print-color-mode", monochrome ? "monochrome" : "color");
        // orientation-requested: 3 = portrait, one-sided is bridge default (manual duplex!)
        byte[] orient = new byte[]{0x00, 0x00, 0x00, 0x03};
        rawAttr(b, 0x23, "orientation-requested", orient);
        // End of attributes delimiter, immediately followed by PDF document
        b.write(0x03);
        return b.toByteArray();
    }

    private static void attr(ByteArrayOutputStream b, int tag, String name, String value) throws IOException {
        rawAttr(b, tag, name, value.getBytes(StandardCharsets.UTF_8));
    }

    private static void rawAttr(ByteArrayOutputStream b, int tag, String name, byte[] value) throws IOException {
        byte[] nb = name.getBytes(StandardCharsets.UTF_8);
        b.write(tag);
        b.write((nb.length >> 8) & 0xFF);
        b.write(nb.length & 0xFF);
        b.write(nb, 0, nb.length);
        b.write((value.length >> 8) & 0xFF);
        b.write(value.length & 0xFF);
        b.write(value, 0, value.length);
    }

    /** Checks whether a given host is running our Print Bridge. */
    public static boolean isBridge(String host) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL("http://" + host + ":631/");
            conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(700);
            conn.setReadTimeout(1200);
            if (conn.getResponseCode() != 200) return false;
            byte[] data = readSmall(conn.getInputStream());
            String body = new String(data, StandardCharsets.UTF_8);
            return body.contains("IPP URI") || body.contains("Print") || body.contains("AirPrint");
        } catch (Exception e) {
            return false;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    /** Finds PC bridges on the phone's Wi-Fi /24 subnet(s). */
    public static List<String> discoverBridges(String preferredIp) {
        Set<String> foundOrdered = new LinkedHashSet<String>();
        if (preferredIp != null && !preferredIp.trim().isEmpty()) {
            String p = preferredIp.trim();
            if (isBridge(p)) foundOrdered.add(p);
        }

        Set<String> subnets = new LinkedHashSet<String>();
        try {
            Enumeration<NetworkInterface> nis = NetworkInterface.getNetworkInterfaces();
            while (nis != null && nis.hasMoreElements()) {
                NetworkInterface ni = nis.nextElement();
                try {
                    if (!ni.isUp() || ni.isLoopback()) continue;
                } catch (Exception ignored) { continue; }
                for (InterfaceAddress ia : ni.getInterfaceAddresses()) {
                    InetAddress addr = ia.getAddress();
                    if (!(addr instanceof Inet4Address)) continue;
                    String ip = addr.getHostAddress();
                    if (ip == null || ip.startsWith("127.") || ip.startsWith("169.254.")) continue;
                    short prefix = ia.getNetworkPrefixLength();
                    String base;
                    if (prefix >= 24) {
                        String[] parts = ip.split("\\.");
                        if (parts.length == 4) base = parts[0] + "." + parts[1] + "." + parts[2] + ".";
                        else continue;
                    } else {
                        String[] parts = ip.split("\\.");
                        if (parts.length == 4) base = parts[0] + "." + parts[1] + ".";
                        else continue;
                    }
                    if (base.startsWith("10.4.")) continue; // ignore VPN-style tunnels by default
                    subnets.add(base);
                }
            }
        } catch (Exception ignored) { }

        for (final String base : subnets) {
            final ConcurrentLinkedQueue<String> hits = new ConcurrentLinkedQueue<String>();
            ExecutorService pool = Executors.newFixedThreadPool(48);
            final CountDownLatch latch = new CountDownLatch(254);
            for (int i = 1; i <= 254; i++) {
                final String ip = base + i;
                pool.execute(new Runnable() {
                    @Override
                    public void run() {
                        try {
                            Socket s = new Socket();
                            try {
                                s.connect(new InetSocketAddress(ip, 631), 450);
                                s.close();
                            } catch (Exception e) {
                                try { s.close(); } catch (Exception ignored) { }
                                return;
                            }
                            if (isBridge(ip)) hits.add(ip);
                        } finally {
                            latch.countDown();
                        }
                    }
                });
            }
            try {
                latch.await(7, TimeUnit.SECONDS);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
            pool.shutdownNow();
            List<String> sorted = new ArrayList<String>(hits);
            Collections.sort(sorted);
            for (String ip : sorted) foundOrdered.add(ip);
            if (!foundOrdered.isEmpty()) break; // first subnet with a bridge is enough
        }

        return new ArrayList<String>(foundOrdered);
    }

    private static byte[] readSmall(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        if (in == null) return new byte[0];
        try {
            byte[] buf = new byte[8192];
            int r, total = 0;
            while ((r = in.read(buf)) != -1 && total < 65536) {
                out.write(buf, 0, r);
                total += r;
            }
        } finally {
            in.close();
        }
        return out.toByteArray();
    }
}
