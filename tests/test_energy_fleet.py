import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from orcus.energy_fleet import (
    FleetIntelligenceStore, SCHEMA_VERSION, normalize_node_event,
)


BASE = datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def make_event(event_id, *, site="SITE-A", node="NODE-01", offset=0,
               health="healthy", uptime=1000, power=10.0, energy=42.0,
               temperature=40.0):
    observed = BASE + timedelta(seconds=offset)
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "site_id": site,
        "node_id": node,
        "observed_utc": observed.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "health_status": health,
        "uptime_seconds": uptime,
        "metrics": {
            "power_kw": power,
            "energy_kwh": energy,
            "temperature_c": temperature,
        },
        "labels": {"not_used": "ignored by contract"},
    }


class FleetIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "sentinet.sqlite3"
        self.store = FleetIntelligenceStore(self.database)

    def tearDown(self):
        self.temporary.cleanup()

    def test_multi_site_ingest_is_idempotent_and_aggregates_latest_node_metrics(self):
        events = [
            make_event("evt-a1", site="SITE-A", node="NODE-01", offset=1, power=10, energy=100),
            make_event("evt-a2", site="SITE-A", node="NODE-02", offset=1, power=25, energy=250),
            make_event("evt-b1", site="SITE-B", node="NODE-03", offset=1, power=5, energy=50),
        ]
        result = self.store.ingest(events, received_at=BASE + timedelta(seconds=2))
        self.assertEqual(result["accepted"], 3)
        self.assertEqual(result["duplicates"], 0)

        duplicate = self.store.ingest([events[0]], received_at=BASE + timedelta(seconds=3))
        self.assertEqual(duplicate["accepted"], 0)
        self.assertEqual(duplicate["duplicates"], 1)

        snapshot = self.store.snapshot(now=BASE + timedelta(seconds=4))
        self.assertEqual(snapshot["site_count"], 2)
        self.assertEqual(snapshot["node_count"], 3)
        site_a = next(site for site in snapshot["sites"] if site["site_id"] == "SITE-A")
        self.assertEqual(site_a["node_count"], 2)
        self.assertEqual(site_a["total_power_kw"], 35.0)
        self.assertEqual(site_a["total_energy_kwh"], 350.0)
        self.assertEqual(site_a["healthy_count"], 2)
        self.assertEqual(snapshot["active_alert_count"], 0)

    def test_latest_event_wins_when_batch_contains_out_of_order_samples(self):
        newest = make_event("evt-new", offset=20, power=75, energy=70)
        older = make_event("evt-old", offset=10, power=12, energy=60)
        self.store.ingest([newest, older], received_at=BASE + timedelta(seconds=21))
        node = self.store.snapshot(now=BASE + timedelta(seconds=22))["nodes"][0]
        self.assertEqual(node["last_seen_utc"], newest["observed_utc"])
        self.assertEqual(node["metrics"]["power_kw"], 75.0)

    def test_health_and_configured_metric_thresholds_create_real_alert_records(self):
        self.store.set_policy({
            "site_id": "SITE-A", "node_id": "*",
            "max_power_kw": 50, "max_temperature_c": 70,
        })
        self.store.ingest([
            make_event("evt-breach", health="critical", power=80, temperature=95)
        ], received_at=BASE + timedelta(seconds=1))
        alerts = self.store.list_alerts(status="ACTIVE")
        codes = {alert["code"] for alert in alerts}
        self.assertEqual(codes, {
            "DEVICE_HEALTH_CRITICAL",
            "POWER_LIMIT_BREACH",
            "TEMPERATURE_LIMIT_BREACH",
        })
        temperature = next(item for item in alerts if item["code"] == "TEMPERATURE_LIMIT_BREACH")
        self.assertEqual(temperature["severity"], "CRITICAL")
        self.assertEqual(temperature["value"], 95.0)
        self.assertEqual(temperature["threshold"], 70.0)

    def test_missing_metric_does_not_clear_an_existing_threshold_alert(self):
        self.store.set_policy({"site_id":"SITE-A","node_id":"NODE-01","max_power_kw":50})
        self.store.ingest([make_event("power-breach",offset=1,power=80)],
                          received_at=BASE+timedelta(seconds=2))
        follow_up=make_event("power-missing",offset=2,power=0)
        follow_up["metrics"].pop("power_kw")
        self.store.ingest([follow_up],received_at=BASE+timedelta(seconds=3))
        alerts=self.store.list_alerts(status="ACTIVE")
        self.assertIn("POWER_LIMIT_BREACH",{alert["code"] for alert in alerts})

    def test_power_drift_uses_prior_rolling_median_only_when_configured(self):
        self.store.set_policy({
            "site_id": "SITE-A", "node_id": "NODE-01",
            "drift_threshold_ratio": 0.5, "drift_window": 6,
        })
        baseline = [
            make_event(f"base-{i}", offset=i, power=10.0 + (i % 2) * 0.2)
            for i in range(1, 6)
        ]
        self.store.ingest(baseline, received_at=BASE + timedelta(seconds=6))
        breach = make_event("drift-event", offset=6, power=20.0)
        result = self.store.ingest([breach], received_at=BASE + timedelta(seconds=7))
        self.assertGreaterEqual(result["alerts_created"], 1)
        alert = next(item for item in self.store.list_alerts() if item["code"] == "POWER_DRIFT_CANDIDATE")
        self.assertEqual(alert["severity"], "WARNING")
        self.assertGreater(alert["value"], alert["threshold"])

    def test_offline_node_is_detected_from_last_accepted_heartbeat(self):
        self.store.set_policy({"site_id": "SITE-A", "node_id": "*", "offline_after_seconds": 30})
        self.store.ingest([
            make_event("last-heartbeat", offset=1, power=8)
        ], received_at=BASE + timedelta(seconds=2))
        snapshot = self.store.snapshot(now=BASE + timedelta(seconds=32))
        self.assertEqual(snapshot["nodes"][0]["status"], "offline")
        alert = next(item for item in snapshot["alerts"] if item["code"] == "NODE_OFFLINE")
        self.assertEqual(alert["severity"], "CRITICAL")
        self.assertGreater(alert["value"], alert["threshold"])

    def test_dashboard_refresh_does_not_count_as_repeated_offline_events(self):
        self.store.set_policy({"site_id":"SITE-A","node_id":"*","offline_after_seconds":10})
        self.store.ingest([make_event("offline-stable",offset=0)],received_at=BASE)
        first=self.store.snapshot(now=BASE+timedelta(seconds=12))["alerts"][0]
        second=self.store.snapshot(now=BASE+timedelta(seconds=20))["alerts"][0]
        self.assertEqual(first["alert_id"],second["alert_id"])
        self.assertEqual(first["occurrence_count"],1)
        self.assertEqual(second["occurrence_count"],1)
        self.assertEqual(first["last_seen_utc"],second["last_seen_utc"])

    def test_new_heartbeat_resolves_offline_alert_automatically(self):
        self.store.set_policy({"site_id": "SITE-A", "node_id": "*", "offline_after_seconds": 10})
        self.store.ingest([make_event("heartbeat-1", offset=0)], received_at=BASE)
        self.store.snapshot(now=BASE + timedelta(seconds=12))
        self.assertEqual(len(self.store.list_alerts(status="ACTIVE")), 1)
        self.store.ingest([make_event("heartbeat-2", offset=13)], received_at=BASE + timedelta(seconds=13))
        self.assertEqual(self.store.list_alerts(status="ACTIVE"), [])
        resolved = self.store.list_alerts(status="RESOLVED")
        self.assertEqual(resolved[0]["code"], "NODE_OFFLINE")

    def test_alert_acknowledge_and_resolve_lifecycle(self):
        self.store.ingest([
            make_event("critical-1", health="critical")
        ], received_at=BASE + timedelta(seconds=1))
        alert = self.store.list_alerts()[0]
        acknowledged = self.store.triage_alert(alert["alert_id"], "acknowledge", actor="operator-1", note="Investigating")
        self.assertEqual(acknowledged["status"], "ACKNOWLEDGED")
        self.assertEqual(acknowledged["acknowledged_by"], "operator-1")
        resolved = self.store.triage_alert(alert["alert_id"], "resolve", actor="operator-1", note="Reviewed")
        self.assertEqual(resolved["status"], "RESOLVED")
        with self.assertRaises(ValueError):
            self.store.triage_alert(alert["alert_id"], "acknowledge")

    def test_acknowledged_alert_stays_visible_until_resolved(self):
        self.store.ingest([make_event("critical-2", health="critical")], received_at=BASE+timedelta(seconds=1))
        alert=self.store.list_alerts()[0]
        self.store.triage_alert(alert["alert_id"],"acknowledge")
        snapshot=self.store.snapshot(now=BASE+timedelta(seconds=2))
        self.assertEqual(snapshot["open_alert_count"],1)
        self.assertEqual(snapshot["alerts"][0]["status"],"ACKNOWLEDGED")
        self.assertEqual(snapshot["active_alert_count"],0)

    def test_stale_event_does_not_replace_latest_snapshot_or_clear_newer_alert(self):
        self.store.set_policy({"site_id":"SITE-A","node_id":"NODE-01","max_power_kw":50})
        self.store.ingest([make_event("new-breach",offset=20,power=90)],received_at=BASE+timedelta(seconds=21))
        self.store.ingest([make_event("late-old",offset=10,power=10)],received_at=BASE+timedelta(seconds=22))
        snapshot=self.store.snapshot(now=BASE+timedelta(seconds=23))
        self.assertEqual(snapshot["nodes"][0]["metrics"]["power_kw"],90.0)
        self.assertIn("POWER_LIMIT_BREACH",{item["code"] for item in snapshot["alerts"]})

    def test_policy_node_override_takes_precedence_over_site_default(self):
        self.store.set_policy({"site_id":"SITE-A","node_id":"*","max_power_kw":50})
        self.store.set_policy({"site_id":"SITE-A","node_id":"NODE-01","max_power_kw":100})
        self.store.ingest([make_event("under-node-override",power=75)],received_at=BASE+timedelta(seconds=1))
        self.assertEqual(self.store.list_alerts(status="ACTIVE"),[])
        self.store.ingest([make_event("over-node-override",offset=1,power=110)],received_at=BASE+timedelta(seconds=2))
        self.assertIn("POWER_LIMIT_BREACH",{item["code"] for item in self.store.list_alerts()})

    def test_sqlite_persistence_survives_store_recreation(self):
        self.store.ingest([
            make_event("persistent-1",site="SITE-P",node="EDGE-7",power=11.5,energy=600)
        ],received_at=BASE+timedelta(seconds=1))
        reopened=FleetIntelligenceStore(self.database)
        snapshot=reopened.snapshot(site_id="SITE-P",now=BASE+timedelta(seconds=2))
        self.assertEqual(snapshot["node_count"],1)
        self.assertEqual(snapshot["nodes"][0]["node_id"],"EDGE-7")
        detail=reopened.node_detail("SITE-P","EDGE-7")
        self.assertEqual(detail["events"][0]["event_id"],"persistent-1")

    def test_site_filter_and_node_detail_are_scoped(self):
        self.store.ingest([
            make_event("site-one",site="SITE-1",node="N-1"),
            make_event("site-two",site="SITE-2",node="N-2"),
        ],received_at=BASE+timedelta(seconds=1))
        snapshot=self.store.snapshot(site_id="SITE-2",now=BASE+timedelta(seconds=2))
        self.assertEqual([node["node_id"] for node in snapshot["nodes"]],["N-2"])
        self.assertIsNone(self.store.node_detail("SITE-1","N-2"))

    def test_invalid_events_and_policies_are_rejected(self):
        bad=make_event("bad-timestamp")
        bad["observed_utc"]="2027-01-01T12:00:00"
        with self.assertRaises(ValueError):
            normalize_node_event(bad)
        bad=make_event("bad-power")
        bad["metrics"]["power_kw"]=float("nan")
        with self.assertRaises(ValueError):
            normalize_node_event(bad)
        with self.assertRaises(ValueError):
            self.store.set_policy({"site_id":"SITE-A","offline_after_seconds":1})
        cold_site_policy = self.store.set_policy({
            "site_id":"COLD-SITE","max_temperature_c":-25.0,
        })
        self.assertEqual(cold_site_policy["max_temperature_c"],-25.0)
        with self.assertRaises(ValueError):
            self.store.ingest([make_event("bad-health",health="unknown")])

    def test_reusing_event_id_with_different_payload_is_rejected(self):
        first=make_event("same-id",power=10)
        second=make_event("same-id",power=20)
        self.store.ingest([first],received_at=BASE+timedelta(seconds=1))
        with self.assertRaises(ValueError):
            self.store.ingest([second],received_at=BASE+timedelta(seconds=2))


if __name__ == "__main__":
    unittest.main()
