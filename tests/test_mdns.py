"""Unit tests for the mDNS responder's wire format (RFC 6762 s6.7 legacy unicast,
QU-bit unicast + multicast, subtype PTR, additional records)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import airprint  # noqa: E402

MDNS_PORT = 5353
GROUP = ("224.0.0.251", 5353)


def build_query(qid, questions, qu=False):
    pkt = struct.pack("!HHHHHH", qid, 0, len(questions), 0, 0, 0)
    for name, qtype in questions:
        pkt += airprint.enc_name(name) + struct.pack("!HH", qtype, 0x8001 if qu else 0x0001)
    return pkt


def walk(pkt):
    """Return (header, questions, records) with records as dicts."""
    qid, flags, qd, an, ns, ar = struct.unpack("!HHHHHH", pkt[:12])
    pos = 12
    questions = []
    for _ in range(qd):
        name, pos = airprint.dec_name(pkt, pos)
        qtype, qclass = struct.unpack("!HH", pkt[pos:pos + 4])
        pos += 4
        questions.append((name, qtype, qclass))
    records = []
    for section, count in (("an", an), ("ns", ns), ("ar", ar)):
        for _ in range(count):
            name, pos = airprint.dec_name(pkt, pos)
            rtype, rclass, ttl, rdlen = struct.unpack("!HHIH", pkt[pos:pos + 10])
            rd_start = pos + 10
            pos = rd_start + rdlen
            records.append({"section": section, "name": name, "type": rtype,
                            "class": rclass, "ttl": ttl, "rd": pkt[rd_start:pos]})
    return {"id": qid, "flags": flags, "qd": qd, "an": an, "ar": ar}, questions, records


class FakeResponder(airprint.MDNSResponder):
    def __init__(self):
        super().__init__("192.168.1.50")
        self.sent = []

    def _send(self, packet, addr=None):
        self.sent.append((packet, addr))


class MDNSResponderTests(unittest.TestCase):
    def setUp(self):
        self.r = FakeResponder()
        self.instance = airprint.INSTANCE_NAME

    def test_legacy_unicast_ptr_reply(self):
        """Queries from a non-5353 port get a spec-compliant legacy unicast reply."""
        src = ("192.168.1.77", 51234)
        self.r._handle_packet(build_query(0x4242, [("_ipp._tcp.local", 12)]), src)
        self.assertEqual(len(self.r.sent), 1)
        pkt, addr = self.r.sent[0]
        self.assertEqual(addr, src)
        hdr, qs, recs = walk(pkt)
        self.assertEqual(hdr["id"], 0x4242)          # query ID copied
        self.assertEqual(hdr["flags"] & 0x8000, 0x8000)
        self.assertEqual(hdr["qd"], 1)               # question echoed
        self.assertEqual(qs[0][0].lower(), "_ipp._tcp.local")
        self.assertEqual(hdr["an"], 1)
        self.assertEqual(hdr["ar"], 3)               # SRV + TXT + A additionals
        ptr = recs[0]
        self.assertEqual(ptr["type"], 12)
        # Full TTL: a short legacy TTL makes Android's print service drop the
        # printer from its list before the next browse query (flickering entry).
        self.assertEqual(ptr["ttl"], airprint.DNS_TTL)
        self.assertEqual(ptr["class"] & 0x8000, 0)   # no cache-flush bit
        target, _ = airprint.dec_name(ptr["rd"], 0)
        self.assertEqual(target, self.instance)
        for rec in recs:
            self.assertEqual(rec["class"] & 0x8000, 0, "cache-flush bit in legacy reply")

    def test_qu_query_from_5353_gets_multicast_and_unicast(self):
        src = ("192.168.1.77", MDNS_PORT)
        q = build_query(0, [(self.instance, 33), (self.instance, 16)], qu=True)
        self.r._handle_packet(q, src)
        self.assertEqual(len(self.r.sent), 2)
        addrs = [a or GROUP for _, a in self.r.sent]  # addr=None means multicast
        self.assertIn(GROUP, addrs)
        self.assertIn(src, addrs)
        hdr, qs, recs = walk(self.r.sent[0][0])
        self.assertEqual(hdr["id"], 0)
        self.assertEqual(hdr["qd"], 0)               # multicast replies carry no question
        self.assertEqual(hdr["an"], 2)               # SRV + TXT
        types = sorted(r["type"] for r in recs if r["section"] == "an")
        self.assertEqual(types, [16, 33])
        self.assertTrue(all(r["ttl"] == airprint.DNS_TTL for r in recs))

    def test_unknown_service_type_gets_no_reply(self):
        self.r._handle_packet(build_query(1, [("_ipps._tcp.local", 12)]), ("192.168.1.77", 51234))
        self.assertEqual(self.r.sent, [])

    def test_subtype_ptr_points_at_standard_instance_name(self):
        self.r._handle_packet(build_query(2, [("_universal._sub._ipp._tcp.local", 12)]),
                              ("192.168.1.77", 51234))
        pkt, _ = self.r.sent[0]
        _, _, recs = walk(pkt)
        target, _ = airprint.dec_name(recs[0]["rd"], 0)
        self.assertTrue(target.endswith("._ipp._tcp.local"))
        self.assertNotIn("_sub", target)

    def test_txt_record_is_well_formed(self):
        self.r._handle_packet(build_query(3, [(self.instance, 16)]), ("192.168.1.77", 51234))
        pkt, _ = self.r.sent[0]
        _, _, recs = walk(pkt)
        txt = [r for r in recs if r["type"] == 16][0]
        pos, strings = 0, {}
        while pos < len(txt["rd"]):
            n = txt["rd"][pos]
            self.assertGreater(n, 0)
            s = txt["rd"][pos + 1:pos + 1 + n].decode("utf-8")
            k, _, v = s.partition("=")
            strings[k] = v
            pos += 1 + n
        self.assertEqual(pos, len(txt["rd"]))
        self.assertEqual(strings["rp"], "ipp/print")
        self.assertIn("application/pdf", strings["pdl"])
        self.assertEqual(strings["txtvers"], "1")


if __name__ == "__main__":
    unittest.main()
