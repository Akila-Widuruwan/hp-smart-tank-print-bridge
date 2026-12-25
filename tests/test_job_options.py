import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import airprint as A  # noqa: E402


def _job_groups(copies=None, color_mode=None, orientation=None):
    g = {}
    if copies is not None:
        g["copies"] = [(A.V_INTEGER, copies.to_bytes(4, "big"))]
    if color_mode is not None:
        g["print-color-mode"] = [(A.V_KEYWORD, color_mode.encode())]
    if orientation is not None:
        g["orientation-requested"] = [(A.V_ENUM, orientation.to_bytes(4, "big"))]
    return {A.TAG_JOB: g} if g else {}


class JobOptionsTests(unittest.TestCase):
    def test_defaults(self):
        opts = A.job_options_from_groups({})
        self.assertEqual(opts, {"copies": 1, "color_mode": "color", "orientation": 3})

    def test_explicit_values(self):
        opts = A.job_options_from_groups(_job_groups(3, "monochrome", 4))
        self.assertEqual(opts, {"copies": 3, "color_mode": "monochrome", "orientation": 4})

    def test_clamping_and_invalid_values(self):
        self.assertEqual(A.normalize_job_options(0)["copies"], 1)
        self.assertEqual(A.normalize_job_options(500)["copies"], 99)
        self.assertEqual(A.normalize_job_options("bad")["copies"], 1)
        self.assertEqual(A.normalize_job_options(1, "sepia")["color_mode"], "color")
        self.assertEqual(A.normalize_job_options(1, "color", 99)["orientation"], 3)

    def test_store_and_ipp_reporting(self):
        store = A.JobStore()
        job = store.create("report.pdf", "application/pdf", "test",
                           A.job_options_from_groups(_job_groups(4, "monochrome", 4)))
        self.assertEqual(job["copies"], 4)
        self.assertEqual(job["color_mode"], "monochrome")
        self.assertEqual(job["orientation"], 4)

        r = A.IPPResponse(1)
        r.group(A.TAG_JOB)
        A.job_attributes_into(r, job, "192.0.2.10:631")
        data = r.finish()
        # Find the attribute names in the encoded response
        for name in (b"copies", b"print-color-mode", b"orientation-requested"):
            self.assertIn(name, data)

    def test_classify_client(self):
        self.assertEqual(
            A.classify_client(["uri-authentication-supported", "media-supported"]),
            "Windows IPP Class Driver (Microsoft)",
        )
        self.assertEqual(
            A.classify_client(["printer-dns-sd-name", "document-format-details-supported"]),
            "Android Default Print Service (bips)",
        )
        self.assertEqual(
            A.classify_client(["printer-strings-uri", "uri-authentication-supported"]),
            "HP Print Service Plugin",
        )


class LocalIpSelectionTests(unittest.TestCase):
    def test_prefers_192_168_over_vpn_10_range(self):
        self.assertEqual(A._pick_local_ip(["10.4.2.2", "192.168.8.160"]), "192.168.8.160")

    def test_sticky_preference_keeps_wlan_when_vpn_connects(self):
        self.assertEqual(
            A._pick_local_ip(["192.168.8.160", "10.4.2.2"], preferred="192.168.8.160"),
            "192.168.8.160",
        )

    def test_falls_back_when_preferred_ip_removed(self):
        self.assertEqual(A._pick_local_ip(["10.0.0.50"], preferred="192.168.8.160"), "10.0.0.50")
        self.assertIsNone(A._pick_local_ip([]))


class LoopbackSafetyTests(unittest.TestCase):
    def test_local_ip_returns_none_not_loopback_when_no_nic_ready(self):
        old = A._local_ipv4_addrs
        A._local_ipv4_addrs = lambda: []
        A._LAST_LAN_IP[0] = None
        try:
            # hostname resolution may fail or return real NIC; force socket fallback to loopback only
            import socket
            old_gh = socket.gethostbyname_ex
            socket.gethostbyname_ex = lambda h: (h, [], ["127.0.0.1"])
            try:
                ip = A.local_ip()
            finally:
                socket.gethostbyname_ex = old_gh
            self.assertIsNone(ip)
        finally:
            A._local_ipv4_addrs = old

    def test_usable_lan_ip_rejects_loopback_and_apipa(self):
        self.assertFalse(A._usable_lan_ip("127.0.0.1"))
        self.assertFalse(A._usable_lan_ip("169.254.1.5"))
        self.assertFalse(A._usable_lan_ip(None))
        self.assertTrue(A._usable_lan_ip("192.168.8.160"))

    def test_goodbye_packets_have_ttl_zero(self):
        import struct
        r = A.MDNSResponder("192.168.8.160")
        sent = []
        class FakeSock:
            def sendto(self, pkt, addr):
                sent.append((pkt, addr))
        r.sock = FakeSock()
        r.send_goodbye()
        self.assertEqual(len(sent), 3)
        for pkt, addr in sent:
            self.assertEqual(addr[0], "224.0.0.251")
            _, flags, _, an, _, ar = struct.unpack("!HHHHHH", pkt[:12])
            self.assertEqual(an + ar, 6)
            # walk answers and check TTLs are all zero
            pos = 12
            for _ in range(6):
                _, pos = A.dec_name(pkt, pos)
                rtype, rclass, ttl, rdlen = struct.unpack("!HHIH", pkt[pos:pos + 10])
                self.assertEqual(ttl, 0)
                pos += 10 + rdlen



if __name__ == "__main__":
    unittest.main()
