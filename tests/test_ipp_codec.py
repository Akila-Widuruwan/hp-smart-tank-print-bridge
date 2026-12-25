"""Unit tests for the IPP codec and printer-attribute response.

These run on any OS (no Windows-only imports at module import time).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import airprint  # noqa: E402


class DNSNameTests(unittest.TestCase):
    def test_name_roundtrip(self):
        name = "HP Smart Tank 520 (AKIZZZ)._ipp._tcp.local"
        encoded = airprint.enc_name(name)
        decoded, end = airprint.dec_name(encoded, 0)
        self.assertEqual(decoded, name)
        self.assertEqual(end, len(encoded))


class IPPEncodingTests(unittest.TestCase):
    def test_response_header_and_operation_group(self):
        resp = airprint.IPPResponse(42, airprint.OK, 2, 0)
        data = resp.finish()
        self.assertEqual(data[0:2], b"\x02\x00")
        self.assertEqual(int.from_bytes(data[2:4], "big"), airprint.OK)
        self.assertEqual(int.from_bytes(data[4:8], "big"), 42)
        parsed = airprint.parse_ipp(data)
        self.assertEqual(parsed["reqid"], 42)
        self.assertEqual(parsed["op"], 0)

    def test_1setof_repeat_values_omit_name(self):
        """RFC 8010: additional values of an attribute carry no name."""
        r = airprint.IPPResponse(1)
        r.group(airprint.TAG_PRINTER)
        r.attr(airprint.V_KEYWORD, "urf-supported", "CP1")
        r.attr(airprint.V_KEYWORD, "urf-supported", "IS1")
        data = r.finish()
        # locate the second occurrence: tag 0x44, name-length 0x0000, value-length 3, "IS1"
        needle = bytes([airprint.V_KEYWORD]) + b"\x00\x00\x00\x03IS1"
        self.assertIn(needle, data)
        parsed = airprint.parse_ipp(data)
        self.assertEqual(len(parsed["groups"][airprint.TAG_PRINTER]["urf-supported"]), 2)


class RequestedAttributesTests(unittest.TestCase):
    def test_filter_returns_only_requested_attributes(self):
        allow = {"printer-state", "media-default", "printer-uri-supported"}
        data = airprint.build_printer_attributes(1, "192.168.1.10:631", airprint.OK, 2, 0, allow=allow)
        parsed = airprint.parse_ipp(data)
        attrs = parsed["groups"][airprint.TAG_PRINTER]
        self.assertEqual(sorted(attrs), sorted(allow))
        # operation attributes are always present
        self.assertIn("attributes-charset", parsed["groups"][airprint.TAG_OPERATION])

    def test_unfiltered_response_has_full_set(self):
        data = airprint.build_printer_attributes(1, "192.168.1.10:631", airprint.OK, 2, 0)
        attrs = airprint.parse_ipp(data)["groups"][airprint.TAG_PRINTER]
        self.assertGreater(len(attrs), 80)


class PrinterAttributesTests(unittest.TestCase):
    def setUp(self):
        self.data = airprint.build_printer_attributes(7, "192.168.1.10:631", airprint.OK, 2, 0)
        self.msg = airprint.parse_ipp(self.data)
        self.attrs = self.msg["groups"][airprint.TAG_PRINTER]

    def test_status_and_identity(self):
        self.assertEqual(int.from_bytes(self.attrs["printer-state"][0][1], "big"), 3)
        self.assertEqual(self.attrs["printer-state-reasons"][0][1], b"none")
        self.assertEqual(self.attrs["printer-is-accepting-jobs"][0][1], b"\x01")

    def test_airprint_required_attributes_present(self):
        for name in (
            "printer-uri-supported",
            "printer-uuid",
            "printer-device-id",
            "printer-info",
            "printer-location",
            "printer-dns-sd-name",
            "document-format-details-supported",
            "ipp-versions-supported",
            "operations-supported",
            "document-format-supported",
            "document-format-default",
            "urf-supported",
            "media-supported",
            "media-default",
            "media-col-default",
            "media-col-ready",
            "sides-supported",
            "copies-supported",
            "printer-resolution-default",
            "printer-resolution-supported",
            "print-quality-supported",
            "orientation-requested-supported",
            "printer-more-info",
            "printer-current-time",
            "printer-mandatory-job-attributes",
            "printer-input-tray",
            "marker-names",
            "marker-levels",
            "print-color-mode-supported",
            "print-scaling-supported",
        ):
            self.assertIn(name, self.attrs, "missing attribute: %s" % name)

    def test_document_formats_include_pdf_and_urf(self):
        fmts = [v.decode() for _, v in self.attrs["document-format-supported"]]
        self.assertIn("application/pdf", fmts)
        self.assertIn("image/urf", fmts)

    def test_operations_supported(self):
        ops = [int.from_bytes(v, "big") for _, v in self.attrs["operations-supported"]]
        for op in (airprint.OP_PRINT_JOB, airprint.OP_VALIDATE_JOB, airprint.OP_CREATE_JOB,
                   airprint.OP_SEND_DOCUMENT, airprint.OP_GET_PRINTER_ATTRIBUTES,
                   airprint.OP_GET_JOB_ATTRIBUTES, airprint.OP_CANCEL_JOB):
            self.assertIn(op, ops)

    def test_printer_dns_sd_name_uses_name_tag(self):
        """Android's Default Print Service looks this up as IPP_TAG_NAME (0x42)."""
        tag, value = self.attrs["printer-dns-sd-name"][0]
        self.assertEqual(tag, airprint.V_NAME)
        self.assertEqual(value.decode(), airprint.SERVICE_NAME)

    def test_printer_icons_point_at_served_pngs(self):
        icons = self.attrs["printer-icons"]
        self.assertEqual(len(icons), 2)
        for tag, value in icons:
            self.assertEqual(tag, airprint.V_URI)
            self.assertTrue(value.decode().startswith("http://192.168.1.10:631/icon-"))
        self.assertEqual(airprint.ICON_PNG_48[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(airprint.ICON_PNG_128[:8], b"\x89PNG\r\n\x1a\n")

    def test_marker_sets_are_consistent(self):
        """bips only shows ink levels when every marker 1setOf has the same count
        and marker-colors carries IPP_TAG_NAME."""
        counts = set()
        for name in ("marker-names", "marker-types", "marker-colors",
                     "marker-levels", "marker-high-levels", "marker-low-levels"):
            counts.add(len(self.attrs[name]))
        self.assertEqual(counts, {4})
        for tag, _ in self.attrs["marker-colors"]:
            self.assertEqual(tag, airprint.V_NAME)

    def test_media_collection_is_well_formed(self):
        """Walk the raw bytes and make sure collections are balanced."""
        data = self.data
        pos = 8
        depth = 0
        while pos < len(data):
            tag = data[pos]
            pos += 1
            if tag == airprint.TAG_END:
                break
            if tag < 0x10:
                continue
            nlen = int.from_bytes(data[pos:pos + 2], "big")
            pos += 2 + nlen
            vlen = int.from_bytes(data[pos:pos + 2], "big")
            pos += 2
            if tag == 0x34:  # begCollection
                self.assertEqual(vlen, 0)
                depth += 1
            elif tag == 0x37:  # endCollection
                depth -= 1
            elif tag == 0x4A:  # memberAttrName
                pos += vlen
            else:
                pos += vlen
        self.assertEqual(depth, 0)
        self.assertEqual(pos, len(data))


class ClientFingerprintTests(unittest.TestCase):
    """The two Android print clients are told apart by requested-attributes."""

    # Exact list sent by Android's Default Print Service (bips), 34 names.
    BIPS_ATTRS = [
        "ipp-versions-supported", "printer-make-and-model", "printer-info",
        "printer-dns-sd-name", "printer-name", "printer-location", "printer-uuid",
        "printer-uri-supported", "uri-security-supported", "uri-authentication-supported",
        "color-supported", "copies-supported", "document-format-supported",
        "media-col-default", "media-default", "media-left-margin-supported",
        "media-right-margin-supported", "media-top-margin-supported",
        "media-bottom-margin-supported", "media-supported", "media-type-supported",
        "output-bin-supported", "print-color-mode-supported", "print-quality-supported",
        "printer-resolution-supported", "sides-supported", "printer-device-id",
        "epcl-version-supported", "pclm-raster-back-side", "pclm-strip-height-preferred",
        "pclm-compression-method-preferred", "pclm-source-resolution-supported",
        "pwg-raster-document-sheet-back", "document-format-details-supported",
    ]

    # HP Print Service Plugin (74 attributes in total; these are the tell-tale ones).
    HP_ATTRS = ["printer-state", "printer-strings-uri", "hp-color-working-spaces-supported",
                "marker-names"]

    def test_default_print_service_is_recognised(self):
        self.assertEqual(len(self.BIPS_ATTRS), 34)
        self.assertEqual(airprint.classify_client(self.BIPS_ATTRS),
                         "Android Default Print Service (bips)")

    def test_hp_print_service_plugin_is_recognised(self):
        self.assertEqual(airprint.classify_client(self.HP_ATTRS),
                         "HP Print Service Plugin")

    def test_unknown_client_is_not_guessed(self):
        self.assertIsNone(airprint.classify_client(["printer-name", "printer-state"]))
        self.assertIsNone(airprint.classify_client([]))


if __name__ == "__main__":
    unittest.main()
