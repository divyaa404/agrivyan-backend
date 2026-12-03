import os
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Use an isolated temporary SQLite database for tests
TEST_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
TEST_DB.close()
os.environ["AGRIVYAAN_DB_PATH"] = TEST_DB.name

import config  # noqa: E402
config.settings.DB_PATH = TEST_DB.name
# Force deterministic rule-based offline NLU in unit tests
config.settings.SARVAM_API_KEY = ""

import database  # noqa: E402
database.init_db(TEST_DB.name)

from main import app  # noqa: E402


class BackendAPITestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        with database.db_session(TEST_DB.name) as conn:
            conn.execute("DELETE FROM bookings")
            conn.execute("DELETE FROM conversation_sessions")

    def test_health_and_fields(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "healthy")
        self.assertEqual(data["fields_count"], 2)
        self.assertFalse(data["sarvam_configured"])

        fields_resp = self.client.get("/fields")
        self.assertEqual(fields_resp.status_code, 200)
        fields = fields_resp.json()
        self.assertEqual(len(fields), 2)
        self.assertEqual(fields[0]["name"], "My First Field")
        self.assertEqual(fields[0]["size_acres"], 2.0)
        self.assertEqual(fields[1]["name"], "Vegetable Farm")
        self.assertEqual(fields[1]["size_acres"], 1.0)

    def test_voice_without_api_key_returns_clear_error(self) -> None:
        resp = self.client.post(
            "/voice",
            files={"file": ("test.wav", b"RIFF0000WAVE", "audio/wav")},
            data={"language": "hi-IN", "session_id": "test-session"},
        )
        self.assertEqual(resp.status_code, 503)
        self.assertIn("SARVAM_API_KEY", resp.json()["detail"])

    def test_multi_turn_drone_booking_requires_confirmation(self) -> None:
        sid = "hinglish-flow"
        self.client.post("/conversation/reset", json={"session_id": sid})

        # Step 1: Request booking without field or date
        r1 = self.client.post(
            "/command",
            json={"text": "Mere khet ke liye drone book kar do.", "language": "hinglish", "session_id": sid},
        ).json()
        self.assertEqual(r1["intent"], "BOOK_DRONE_SCAN")
        self.assertEqual(r1["state"], "waiting_for_field")
        self.assertFalse(r1["needs_confirmation"])

        # Step 2: Provide field (2 acre)
        r2 = self.client.post(
            "/command",
            json={"text": "Mera 2 acre wala khet.", "language": "hinglish", "session_id": sid},
        ).json()
        self.assertEqual(r2["state"], "waiting_for_date")
        self.assertEqual(r2["context"]["selected_field_name"], "My First Field")

        # Step 3: Accept suggested tomorrow ("Haan")
        r3 = self.client.post(
            "/command",
            json={"text": "Haan", "language": "hinglish", "session_id": sid},
        ).json()
        self.assertEqual(r3["state"], "waiting_for_confirmation")
        self.assertTrue(r3["needs_confirmation"])

        # Verify booking is NOT yet created in SQLite before explicit confirmation
        bookings_before = self.client.get("/bookings").json()
        self.assertEqual(len(bookings_before), 0)

        # Step 4: Explicit confirmation
        r4 = self.client.post(
            "/command",
            json={"text": "Haan", "language": "hinglish", "session_id": sid},
        ).json()
        self.assertEqual(r4["state"], "completed")
        self.assertEqual(r4["action"], "booking_confirmed")
        self.assertIn("AGR001", r4["response_text"])

        # Verify booking persisted in SQLite
        bookings_after = self.client.get("/bookings").json()
        self.assertEqual(len(bookings_after), 1)
        self.assertEqual(bookings_after[0]["booking_code"], "AGR001")
        self.assertEqual(bookings_after[0]["status"], "Confirmed (Simulated)")
        self.assertTrue(bookings_after[0]["is_simulated"])

        # Step 5: Check booking status
        r5 = self.client.post(
            "/command",
            json={"text": "Meri drone booking ka status batao.", "language": "hinglish", "session_id": sid},
        ).json()
        self.assertEqual(r5["intent"], "CHECK_BOOKING")
        self.assertIn("AGR001", r5["response_text"])

        # Step 6: Cancel booking
        r6 = self.client.post(
            "/command",
            json={"text": "Meri booking cancel kar do.", "language": "hinglish", "session_id": sid},
        ).json()
        self.assertEqual(r6["intent"], "CANCEL_BOOKING")
        b_get = self.client.get("/bookings/AGR001").json()
        self.assertEqual(b_get["status"], "Cancelled")

    def test_list_fields_and_direct_booking_endpoints(self) -> None:
        r = self.client.post(
            "/command",
            json={"text": "List my fields", "language": "en-IN", "session_id": "en-flow"},
        ).json()
        self.assertEqual(r["intent"], "LIST_FIELDS")
        self.assertIn("My First Field", r["response_text"])
        self.assertIn("Vegetable Farm", r["response_text"])

        # Direct REST booking + confirm
        created = self.client.post(
            "/bookings",
            json={
                "field_id": 2,
                "scheduled_date": "2026-12-05",
                "confirmed": False,
            },
        ).json()
        self.assertEqual(created["status"], "Pending Confirmation")
        confirmed = self.client.post(f"/bookings/{created['booking_code']}/confirm").json()
        self.assertEqual(confirmed["status"], "Confirmed (Simulated)")


if __name__ == "__main__":
    unittest.main()
