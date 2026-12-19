"""core.failure → 엔진이 죽기 직전 Airflow 로 보내는 장애 보고.

가짜 urlopen 으로 요청 순서 / 본문 / 409 / 실패 삼킴 / 건너뛰는 경우를 본다 (인프라 불필요).
"""
from __future__ import annotations

import io
import json
import os
import unittest
import urllib.error
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from data_pipeline.core import failure

_ENV = {
    "AIRFLOW_API_URL": "http://airflow:8080",
    "FAILURE_REPORT_DAG": "logwriterdetail",
    "FAILURE_REPORT_USERNAME": "u",
    "FAILURE_REPORT_PASSWORD": "p",
    "HOSTNAME": "cdm-mapper-x",
    "CDM_TZ": "Asia/Seoul",
    "FAILURE_REPORT_TIMEOUT": "5",
    "FAILURE_REPORT_MESSAGE_LIMIT": "2000",
}


def _dlq_exit() -> SystemExit:
    """매퍼 _send_dlq 처럼 except 안에서 SystemExit(1) 로 바꿔 죽는 모양."""
    try:
        try:
            raise ConnectionError("broker down")
        except Exception:
            raise SystemExit(1)
    except SystemExit as e:
        return e


def _library_error() -> ValueError:
    """우리 코드가 라이브러리(json)를 불렀다가 라이브러리 안에서 터지는 모양."""
    try:
        json.loads("{")
    except ValueError as e:
        return e


class _FakeAirflow:
    """urlopen 대역 → 받은 요청을 기록하고 토큰 / 실행 응답을 흉내 낸다."""

    def __init__(self, run_status: int = 200, run_body: bytes = b"") -> None:
        self.calls: list[tuple[str, str | None, dict, float]] = []
        self.run_status = run_status
        self.run_body = run_body

    def __call__(self, req, timeout):
        self.calls.append((req.full_url, req.get_header("Authorization"), json.loads(req.data), timeout))
        if req.full_url.endswith("/auth/token"):
            return io.BytesIO(b'{"access_token": "t"}')
        if self.run_status != 200:
            raise urllib.error.HTTPError(req.full_url, self.run_status, "x", {}, io.BytesIO(self.run_body))
        return io.BytesIO(b"{}")


class FailureReportTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _ENV)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _report(self, exc: BaseException, fake: _FakeAirflow) -> None:
        with mock.patch.object(failure.urllib.request, "urlopen", fake):
            failure.report_failure("mapper", "raw.t", exc)

    def test_root_cause_behind_system_exit(self):
        f = failure.build_failure("mapper", "raw.t", _dlq_exit())
        self.assertEqual((f.error_type, f.message, f.pod), ("ConnectionError", "broker down", "cdm-mapper-x"))
        self.assertRegex(f.where, r"^test_failure_report\.py:\d+ in _dlq_exit$")

    def test_where_skips_library_frames(self):
        f = failure.build_failure("mapper", "raw.t", _library_error())
        self.assertRegex(f.where, r"^test_failure_report\.py:\d+ in _library_error$")

    def test_token_then_dag_run(self):
        fake = _FakeAirflow()
        with self.assertLogs(failure.log, "INFO"):
            self._report(_dlq_exit(), fake)
        (url1, auth1, body1, t1), (url2, auth2, body2, t2) = fake.calls
        self.assertEqual((url1, auth1, body1), ("http://airflow:8080/auth/token", None, {"username": "u", "password": "p"}))
        self.assertEqual((url2, auth2), ("http://airflow:8080/api/v2/dags/logwriterdetail/dagRuns", "Bearer t"))
        self.assertIsNone(body2["logical_date"])
        self.assertRegex(body2["dag_run_id"], r"^mapper-raw\.t-\d{11}0$")
        self.assertEqual(set(body2["conf"]), {"engine", "instance", "pod", "error_type", "message", "where", "occurred_at"})
        self.assertEqual((t1, t2), (5.0, 5.0))  # FAILURE_REPORT_TIMEOUT

    def test_run_id_same_within_10_minutes(self):
        def rid(h, m):
            return failure._run_id(failure.build_failure("mapper", "raw.t", RuntimeError("x"),
                                                         now=datetime(2026, 12, 13, h, m, tzinfo=ZoneInfo("Asia/Seoul"))))
        self.assertEqual(rid(12, 31), rid(12, 39))
        self.assertNotEqual(rid(12, 39), rid(12, 40))
        self.assertEqual(rid(12, 40), "mapper-raw.t-202612131240")

    def test_run_id_replaces_unsafe_chars(self):
        f = failure.build_failure("mapper", "raw/a b", RuntimeError("x"))
        self.assertRegex(failure._run_id(f), r"^mapper-raw_a_b-\d{12}$")

    def test_409_is_ok(self):
        with self.assertLogs(failure.log, "INFO") as logs:
            self._report(RuntimeError("x"), _FakeAirflow(run_status=409))
        self.assertTrue(any("이미 보고됨" in line for line in logs.output))

    def test_400_logs_reason(self):
        # DAG params 검증 실패 → Airflow 가 400 + detail(필드 / 사유) → 엔진 로그에 그대로
        body = '{"detail": "Invalid input for param engine: No value passed and Param has no default value"}'
        with self.assertLogs(failure.log, "ERROR") as logs:
            self._report(RuntimeError("x"), _FakeAirflow(run_status=400, run_body=body.encode()))
        self.assertTrue(any("Airflow 거절 400" in line and "param engine" in line for line in logs.output))
        self.assertTrue(any("보고 실패" in line for line in logs.output))

    def test_errors_are_swallowed(self):
        for fake in (_FakeAirflow(run_status=500), mock.Mock(side_effect=urllib.error.URLError("down"))):
            with self.subTest(fake=fake), self.assertLogs(failure.log, "ERROR") as logs:
                self._report(RuntimeError("x"), fake)
            self.assertTrue(any("보고 실패" in line for line in logs.output))

    def test_message_limit_from_env(self):
        os.environ["FAILURE_REPORT_MESSAGE_LIMIT"] = "3"
        self.assertEqual(failure.build_failure("mapper", "raw.t", RuntimeError("abcdef")).message, "abc")

    def test_missing_tunable_env_is_swallowed(self):
        os.environ.pop("FAILURE_REPORT_TIMEOUT")
        fake = _FakeAirflow()
        with self.assertLogs(failure.log, "ERROR") as logs:
            self._report(RuntimeError("x"), fake)
        self.assertTrue(any("missing env: FAILURE_REPORT_TIMEOUT" in line for line in logs.output))

    def test_missing_env_skips_http(self):
        os.environ.pop("AIRFLOW_API_URL")
        fake = _FakeAirflow()
        with self.assertLogs(failure.log, "WARNING"):
            self._report(RuntimeError("x"), fake)
        self.assertEqual(fake.calls, [])

    def test_normal_exit_not_reported(self):
        for exc in (SystemExit(0), SystemExit(None), KeyboardInterrupt()):
            fake = _FakeAirflow()
            with self.subTest(exc=repr(exc)):
                self._report(exc, fake)
                self.assertEqual(fake.calls, [])


if __name__ == "__main__":
    unittest.main()
