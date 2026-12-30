import unittest

from orcus.energy_shadow import ChannelEnvelope, TelemetrySample, validate_samples


class EnergyShadowTests(unittest.TestCase):
    def test_valid_sample_has_no_findings(self):
        rows = [TelemetrySample("2026-12-30T10:00:00Z", {"torque": 12.5})]
        self.assertEqual(validate_samples(
            rows, {"torque": ChannelEnvelope(0, 20)}, required_channels=("torque",)
        ), [])

    def test_missing_and_out_of_envelope_are_reported(self):
        rows = [TelemetrySample("2026-12-30T10:00:00Z", {"torque": 25})]
        findings = validate_samples(
            rows, {"torque": ChannelEnvelope(0, 20), "rpm": ChannelEnvelope(0, 300)},
            required_channels=("torque", "rpm"),
        )
        self.assertEqual([item.code for item in findings],
                         ["MISSING_VALUE", "OUTSIDE_CONFIGURED_ENVELOPE"])

    def test_bad_timestamp_and_non_finite_value_are_reported(self):
        rows = [TelemetrySample("not-a-time", {"pressure": float("nan")})]
        findings = validate_samples(rows, {})
        self.assertEqual([item.code for item in findings],
                         ["INVALID_TIMESTAMP", "NON_FINITE"])

    def test_out_of_order_timestamps_are_reported(self):
        rows = [
            TelemetrySample("2026-12-30T10:01:00Z", {}),
            TelemetrySample("2026-12-30T10:00:00Z", {}),
        ]
        findings = validate_samples(rows, {})
        self.assertEqual(findings[0].code, "OUT_OF_ORDER")

    def test_invalid_envelope_is_rejected(self):
        with self.assertRaises(ValueError):
            ChannelEnvelope(10, 1)


if __name__ == "__main__":
    unittest.main()
