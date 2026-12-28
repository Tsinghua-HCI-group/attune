import asyncio
import csv
import io
import json
from zipfile import ZipFile

import pytest
from aiohttp.test_utils import TestClient, TestServer

from attune.server import ATTUNE_APP_KEY, create_app
from attune.earth_web import Camera


def test_earth_archive(tmp_path):
    async def run():
        path = tmp_path / "test.db"
        app = create_app(path)
        async with TestClient(TestServer(app)) as client:
            service = app[ATTUNE_APP_KEY].earth
            code = service.state()["study_code"]
            service.command(dict(action="start", task="PRIVATE-task", target_ms=90000))
            sid = service.current["session_id"]
            service.command(dict(action="note", note="PRIVATE-note", session_id=sid))
            service.command(dict(action="refocus", label="PRIVATE-refocus", session_id=sid))
            camera = Camera(service)
            service.camera = camera
            camera.engine.process_bgr_frame = lambda *_: dict(
                is_valid=True, facing_screen=True, is_closed=False, algorithm="test",
                ear_left=.3, ear_right=.32, blink_detected=True, prolonged_closure_detected=False,
                blink_rate_60s=8.5, closure_threshold=.22,
            )
            await camera.frame(dict(session_id=sid, capture=service.now(), idle_ms=22), b"test")
            camera.idle.close()
            service.begin_wait(sid)
            service.command(dict(action="stop", session_id=sid))
            rating = dict(action="end_rating", session_id=sid, attention=2, fatigue=0)
            for bad in [dict(fatigue=101), dict(attention=0), dict(attention=True)]:
                with pytest.raises(ValueError):
                    service.command({**rating, **bad})
            service.command(rating)
            with pytest.raises(ValueError):
                service.command(rating)
            service.command(dict(action="start", target_ms=60000))
            response = await client.get("/api/earth/study.zip")
            assert response.status == 200 and code in response.headers["Content-Disposition"]
            with ZipFile(io.BytesIO(await response.read())) as z:
                assert z.testzip() is None
                assert all(b"PRIVATE" not in z.read(name) for name in z.namelist())
                def rows(table):
                    return list(csv.DictReader(io.StringIO(z.read(table + ".csv").decode("utf-8-sig"))))
                sessions = rows("sessions")
                assert len(sessions) == 1 and sessions[0]["study_code"] == code
                assert sessions[0]["session_id"] == sid
                assert sessions[0]["end_fatigue"] == "0" and sessions[0]["work_blinks"] == "1"
                assert rows("eyes")[0]["blink_rate_60s"] == "8.5"
                assert len(rows("ratings")) == 2
                assert json.loads(z.read("manifest.json"))["rows"]["eyes"] == 1
            service.command(dict(action="stop", session_id=service.current["session_id"]))
            service.db.update_settings({"participant_id": "P02"})
            assert service.study_code() != code
            with ZipFile(io.BytesIO(await (await client.get("/api/earth/study.zip")).read())) as z:
                assert json.loads(z.read("manifest.json"))["rows"]["sessions"] == 0
            service.db.update_settings({"participant_id": "P01"})
        async with TestClient(TestServer(create_app(path))) as client:
            assert (await (await client.get("/api/earth")).json())["study_code"] == code
        async with TestClient(TestServer(create_app(tmp_path / "demo.db", earth_demo=True))) as client:
            assert (await client.get("/api/earth/study.zip")).status == 403
    asyncio.run(run())
