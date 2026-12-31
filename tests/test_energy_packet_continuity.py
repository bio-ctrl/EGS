import unittest
from orcus.energy_shadow import (
    ChannelAnomalyPolicy, ChannelEnvelope, PacketContinuityPolicy,
    TelemetrySample, validate_samples,
)
from orcus.energy_stress import run_regime_suite
import json
import tempfile
from pathlib import Path
from orcus.energy_benchmark import run_benchmark
from orcus.energy_cli import build_reports

class PacketContinuityTests(unittest.TestCase):
    def setUp(self):
        self.policy = PacketContinuityPolicy(
            expected_interval_seconds=1.0, interval_tolerance_seconds=0.01,
            max_missing_packets=0, require_sequence=True,
        )

    def test_sequence_gap_and_timestamp_gap_are_reported(self):
        samples = [
            TelemetrySample("2026-12-30T00:00:00Z", {"rpm": 100, "packet_sequence": 1}),
            TelemetrySample("2026-12-30T00:00:01Z", {"rpm": 101, "packet_sequence": 2}),
            TelemetrySample("2026-12-30T00:00:04Z", {"rpm": 104, "packet_sequence": 5}),
        ]
        findings = validate_samples(samples, {}, packet_policy=self.policy)
        codes = {item.code for item in findings}
        self.assertIn("DROPPED_PACKETS", codes)
        self.assertIn("PACKET_TIME_GAP", codes)
        dropped = next(item for item in findings if item.code == "DROPPED_PACKETS")
        self.assertIn("2 packet sequence", dropped.detail)

    def test_duplicate_and_out_of_order_sequence_are_reported(self):
        samples = [
            TelemetrySample("2026-12-30T00:00:00Z", {"packet_sequence": 1}),
            TelemetrySample("2026-12-30T00:00:01Z", {"packet_sequence": 2}),
            TelemetrySample("2026-12-30T00:00:02Z", {"packet_sequence": 2}),
            TelemetrySample("2026-12-30T00:00:03Z", {"packet_sequence": 1}),
        ]
        findings = validate_samples(samples, {}, packet_policy=self.policy)
        codes = {item.code for item in findings}
        self.assertIn("DUPLICATE_PACKET_SEQUENCE", codes)
        self.assertIn("OUT_OF_ORDER_PACKET_SEQUENCE", codes)

    def test_required_sequence_and_invalid_fraction_are_reported(self):
        samples = [
            TelemetrySample("2026-12-30T00:00:00Z", {}),
            TelemetrySample("2026-12-30T00:00:01Z", {"packet_sequence": 2.5}),
        ]
        findings = validate_samples(samples, {}, packet_policy=self.policy)
        codes = [item.code for item in findings]
        self.assertIn("PACKET_SEQUENCE_MISSING", codes)
        self.assertIn("PACKET_SEQUENCE_INVALID", codes)

    def test_missing_channel_is_reported_and_resets_freeze_window(self):
        samples = [
            TelemetrySample(f"2026-12-30T00:00:0{i}Z", {"rpm": value})
            for i, value in enumerate((50, 50, 50))
        ]
        samples.append(TelemetrySample("2026-12-30T00:00:03Z", {"rpm": None}))
        samples.extend([
            TelemetrySample(f"2026-12-30T00:00:0{i}Z", {"rpm": 50})
            for i in range(4, 7)
        ])
        findings = validate_samples(
            samples, {"rpm": ChannelEnvelope(0, 100)},
            anomaly_policies={"rpm": ChannelAnomalyPolicy(freeze_min_samples=4)},
        )
        codes = {item.code for item in findings}
        self.assertIn("MISSING_VALUE", codes)
        self.assertNotIn("SENSOR_FREEZE", codes)

    def test_missing_channel_resets_jitter_history(self):
        samples = [
            TelemetrySample(f"2026-12-30T00:00:0{i}Z", {"rpm": value})
            for i, value in enumerate((100, 103, None, 100, 103))
        ]
        findings = validate_samples(
            samples, {"rpm": ChannelEnvelope(0, 110)},
            anomaly_policies={"rpm": ChannelAnomalyPolicy(
                jitter_window=4, jitter_min_peak_to_peak=2.0,
                jitter_min_direction_changes=2, jitter_min_step=0.5,
            )},
        )
        codes = {item.code for item in findings}
        self.assertIn("MISSING_VALUE", codes)
        self.assertNotIn("IN_ENVELOPE_JITTER", codes)

    def test_dropped_packet_gap_resets_jitter_history(self):
        samples = [
            TelemetrySample(f"2026-12-30T00:00:0{i}Z", {"rpm": value, "packet_sequence": sequence})
            for i, (value, sequence) in enumerate(((100, 1), (103, 2), (100, 5), (103, 6)))
        ]
        samples[2] = TelemetrySample("2026-12-30T00:00:04Z", samples[2].values)
        samples[3] = TelemetrySample("2026-12-30T00:00:05Z", samples[3].values)
        findings = validate_samples(
            samples, {"rpm": ChannelEnvelope(0, 110)},
            anomaly_policies={"rpm": ChannelAnomalyPolicy(
                jitter_window=4, jitter_min_peak_to_peak=2.0,
                jitter_min_direction_changes=2, jitter_min_step=0.5,
            )},
            packet_policy=PacketContinuityPolicy(
                expected_interval_seconds=1.0, require_sequence=True,
            ),
        )
        codes = {item.code for item in findings}
        self.assertIn("DROPPED_PACKETS", codes)
        self.assertNotIn("IN_ENVELOPE_JITTER", codes)

    def test_dropped_packet_resets_rate_of_change_baseline(self):
        samples = [
            TelemetrySample("2026-12-30T00:00:00Z", {"rpm": 100, "packet_sequence": 1}),
            TelemetrySample("2026-12-30T00:00:01Z", {"rpm": 101, "packet_sequence": 2}),
            TelemetrySample("2026-12-30T00:00:05Z", {"rpm": 300, "packet_sequence": 6}),
        ]
        findings = validate_samples(
            samples, {},
            anomaly_policies={"rpm": ChannelAnomalyPolicy(max_rate_per_second=10)},
            packet_policy=self.policy,
        )
        codes = {item.code for item in findings}
        self.assertIn("DROPPED_PACKETS", codes)
        self.assertNotIn("RATE_OF_CHANGE_EXCEEDED", codes)

    def test_packet_policy_requires_at_least_one_detection_mode(self):
        with self.assertRaises(ValueError):
            PacketContinuityPolicy()

    def test_allowance_suppresses_findings_but_still_resets_history(self):
        policy = PacketContinuityPolicy(
            expected_interval_seconds=1.0, max_missing_packets=1,
            require_sequence=True,
        )
        samples = [
            TelemetrySample("2026-12-30T00:00:00Z", {"rpm": 1, "packet_sequence": 1}),
            TelemetrySample("2026-12-30T00:00:01Z", {"rpm": 1, "packet_sequence": 2}),
            TelemetrySample("2026-12-30T00:00:03Z", {"rpm": 1, "packet_sequence": 4}),
            TelemetrySample("2026-12-30T00:00:04Z", {"rpm": 1, "packet_sequence": 5}),
        ]
        findings = validate_samples(
            samples, {},
            anomaly_policies={"rpm": ChannelAnomalyPolicy(freeze_min_samples=3)},
            packet_policy=policy,
        )
        self.assertNotIn("DROPPED_PACKETS", {item.code for item in findings})
        self.assertNotIn("PACKET_TIME_GAP", {item.code for item in findings})
        self.assertNotIn("SENSOR_FREEZE", {item.code for item in findings})


class PacketContinuityIngestTests(unittest.TestCase):
    def test_csv_sequence_gaps_are_included_in_the_hashed_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "packets.csv"
            path.write_text(
                "timestamp,HKLD,WOB,RPM,SPPA,TORQUE,ROP,packet_sequence\n"
                "2026-12-30T00:00:00Z,300,60,90,12,20,15,1\n"
                "2026-12-30T00:00:01Z,301,61,91,12,20,15,2\n"
                "2026-12-30T00:00:04Z,304,64,94,12,20,15,5\n",
                encoding="utf-8",
            )
            receipt = run_benchmark(
                path,
                packet_policy=PacketContinuityPolicy(
                    expected_interval_seconds=1.0, require_sequence=True,
                ),
            )
            self.assertEqual(receipt["total_samples_processed"], 3)
            self.assertEqual(receipt["packet_schema"], ["packet_sequence"])
            self.assertIn("DROPPED_PACKETS", receipt["flag_counts"])
            self.assertIn("PACKET_TIME_GAP", receipt["flag_counts"])
            self.assertEqual(receipt["continuity_flags"], 2)
            self.assertEqual(len(receipt["output_sha256"]), 64)

    def test_cli_policy_configuration_enables_packet_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "packets.csv"
            source.write_text(
                "timestamp,HKLD,WOB,RPM,SPPA,TORQUE,ROP,packet_sequence\n"
                "2026-12-30T00:00:00Z,300,60,90,12,20,15,1\n"
                "2026-12-30T00:00:01Z,301,61,91,12,20,15,3\n",
                encoding="utf-8",
            )
            config = root / "policy.json"
            config.write_text(json.dumps({
                "packet_continuity_policy": {
                    "expected_interval_seconds": 1.0,
                    "require_sequence": True,
                }
            }), encoding="utf-8")
            receipt, markdown, integrity = build_reports(source, config_path=config)
            self.assertIn("DROPPED_PACKETS", receipt["flag_counts"])
            self.assertIn("Packet-continuity flags", markdown)
            self.assertEqual(integrity["receipt_sha256"], receipt["receipt_sha256"])


class MultiRegimeStressTests(unittest.TestCase):
    def test_synthetic_regime_suite_covers_faults_and_scale(self):
        first = run_regime_suite((256, 4096, 16384))
        second = run_regime_suite((256, 4096, 16384))
        self.assertEqual(first["receipt_sha256"], second["receipt_sha256"])
        self.assertEqual(first["control_interfaces"], [])
        self.assertEqual(first["evidence_class"], "SYNTHETIC_OFFLINE_SOFTWARE_STRESS")
        cases = {item["name"]: item for item in first["cases"]}
        self.assertIn("DROPPED_PACKETS", cases["dropped-packets"]["flag_counts"])
        self.assertIn("DUPLICATE_PACKET_SEQUENCE", cases["duplicate-packet"]["flag_counts"])
        self.assertIn("OUT_OF_ORDER_PACKET_SEQUENCE", cases["out-of-order-packet"]["flag_counts"])
        self.assertIn("IN_ENVELOPE_JITTER", cases["in-envelope-jitter"]["flag_counts"])
        self.assertNotIn("SENSOR_FREEZE", cases["freeze-window-reset-after-missing-sample"]["flag_counts"])
        self.assertIn("SENSOR_FREEZE", cases["continuous-sensor-freeze"]["flag_counts"])
        self.assertIn("RATE_OF_CHANGE_EXCEEDED", cases["rate-of-change-spike"]["flag_counts"])
        self.assertIn("GRID_PRICE_SPIKE", cases["grid-price-load-and-power-shortfall"]["flag_counts"])
        self.assertEqual([item["samples"] for item in first["bursts"]], [256, 4096, 16384])
        self.assertTrue(all(item["throughput_samples_per_second"] > 0 for item in first["bursts"]))

if __name__ == "__main__":
    unittest.main()
