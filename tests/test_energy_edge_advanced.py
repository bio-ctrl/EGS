import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from orcus.energy_cli import build_reports, main
from orcus.energy_shadow import ChannelAnomalyPolicy, ChannelEnvelope, EnergyAdvisoryPolicy, TelemetrySample, validate_samples

class AdaptiveEnergyValidationTests(unittest.TestCase):
    def test_in_envelope_jitter_is_detected(self):
        samples = [TelemetrySample(f"2026-12-30T00:00:0{i}Z", {"rpm": value}) for i, value in enumerate((100,103,100,103,100,103))]
        findings = validate_samples(samples, {"rpm": ChannelEnvelope(90,110)},
            anomaly_policies={"rpm": ChannelAnomalyPolicy(jitter_window=6,jitter_min_peak_to_peak=2.0,jitter_min_direction_changes=3,jitter_min_step=0.5)})
        codes={item.code for item in findings}
        self.assertIn("IN_ENVELOPE_JITTER",codes)
        self.assertNotIn("OUTSIDE_CONFIGURED_ENVELOPE",codes)
    def test_sensor_freeze_detected_after_configured_run(self):
        samples=[TelemetrySample(f"2026-12-30T00:00:0{i}Z",{"pressure":10.0}) for i in range(6)]
        findings=validate_samples(samples,{},anomaly_policies={"pressure":ChannelAnomalyPolicy(freeze_min_samples=5)})
        matches=[item for item in findings if item.code=="SENSOR_FREEZE"]
        self.assertEqual(len(matches),1)
        self.assertEqual(matches[0].row,5)
    def test_rate_of_change_exceeded(self):
        samples=[TelemetrySample("2026-12-30T00:00:00Z",{"rpm":10}),TelemetrySample("2026-12-30T00:00:01Z",{"rpm":30})]
        findings=validate_samples(samples,{},anomaly_policies={"rpm":ChannelAnomalyPolicy(max_rate_per_second=5)})
        self.assertIn("RATE_OF_CHANGE_EXCEEDED",{item.code for item in findings})
    def test_power_and_grid_flags_are_advisory_only(self):
        samples=[TelemetrySample("2026-12-30T00:00:00Z",{"grid_price_usd_per_mwh":1500,"grid_load_mw":92000,"site_power_demand_kw":1000,"site_power_available_kw":700,"backup_power_available_kw":1100,"grid_available":False})]
        policy=EnergyAdvisoryPolicy(price_spike_threshold_usd_per_mwh=1000,grid_load_spike_threshold_mw=90000,minimum_power_margin_kw=50)
        codes={item.code for item in validate_samples(samples,{},energy_policy=policy)}
        self.assertTrue({"GRID_PRICE_SPIKE","GRID_LOAD_SPIKE","COMPUTE_THROTTLE_ADVISORY","POWER_FAILOVER_ADVISORY"}.issubset(codes))
        self.assertFalse(any("CONTROL" in code or "DISPATCH" in code for code in codes))
    def test_policy_rejects_invalid_settings(self):
        with self.assertRaises(ValueError): ChannelAnomalyPolicy(jitter_window=3,jitter_min_peak_to_peak=1.0)
        with self.assertRaises(ValueError): ChannelEnvelope(3,1)

class EnergyAuditCliTests(unittest.TestCase):
    def test_reports_hash_stably_and_cli_writes_all_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"site.csv"
            source.write_text("timestamp,HKLD,WOB,RPM,SPPA,TORQUE,ROP,grid_price_usd_per_mwh,grid_load_mw,site_power_demand_kw,site_power_available_kw,backup_power_available_kw,grid_available\n2026-12-30T00:00:00Z,400,70,95,14,22,18,1200,95000,1000,750,1200,false\n",encoding="utf-8")
            config=root/"policy.json"
            config.write_text(json.dumps({"anomaly_policies":{"rotary_rpm":{"freeze_min_samples":4}},"energy_advisory_policy":{"price_spike_threshold_usd_per_mwh":1000,"grid_load_spike_threshold_mw":90000,"minimum_power_margin_kw":50}}),encoding="utf-8")
            first,markdown,integrity=build_reports(source,config_path=config)
            second,_,_=build_reports(source,config_path=config)
            self.assertEqual(first["output_sha256"],second["output_sha256"])
            self.assertEqual(first["receipt_sha256"],second["receipt_sha256"])
            self.assertEqual(first["evidence_class"],"OFFLINE_SOFTWARE_BENCHMARK")
            self.assertEqual(first["control_interfaces"],[])
            self.assertEqual(integrity["markdown_sha256"],hashlib.sha256(markdown.encode()).hexdigest())
            json_out=root/"out.json";md_out=root/"out.md";integrity_out=root/"out.integrity.json"
            code=main([str(source),"--config",str(config),"--json-output",str(json_out),"--markdown-output",str(md_out),"--integrity-output",str(integrity_out)])
            self.assertEqual(code,0)
            document=json.loads(json_out.read_text());manifest=json.loads(integrity_out.read_text())
            self.assertEqual(document["receipt_sha256"],manifest["receipt_sha256"])
            self.assertEqual(hashlib.sha256(md_out.read_bytes()).hexdigest(),manifest["markdown_sha256"])

if __name__=="__main__": unittest.main()
