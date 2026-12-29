import asyncio

from aiohttp.test_utils import TestClient, TestServer

from attune.fatigue import session
from attune.server import ATTUNE_APP_KEY, create_app


def test_fatigue_gaps():
    events = [dict(at_ms=5000, kind="Pause"), dict(at_ms=35000, kind="Resume")]
    points = [(0, "manual", 0), (45000, "ai", 100), (46000, "manual", None),
              (50000, "periodic", 21), (55000, "closure_rise", 55), (90000, "end", 42)]
    _, _, samples = session("A", 60000, events, points)
    assert samples[0][1] == 0 and samples[1][0] == .25
    assert [r[3] for r in samples] == [False, False, False, True, False]
    assert samples[-1][0] == 1


def test_report_downloads(tmp_path):
    async def run():
        app = create_app(tmp_path/"report.db")
        url = "/api/earth/fatigue."
        async with TestClient(TestServer(app)) as c:
            e = app[ATTUNE_APP_KEY].earth
            assert (await c.head(url+"pdf")).status == 404
            e.command(dict(action="start", task="PRIVATE", target_ms=120000))
            sid = e.current["session_id"]
            e.command(dict(action="stop", session_id=sid))
            e.command(dict(action="end_rating", session_id=sid, attention=2, fatigue=0))
            assert (await c.head(url+"pdf")).status == 204
            response = await c.get(url+"html")
            body = await response.text()
            assert response.content_type == "text/html"
            assert "PRIVATE" not in body and '0, "end"' in body
            assert "Try next session" in body and "/*REPORT*/null" not in body
            for fmt, magic in (("png", b"\x89PNG"), ("pdf", b"%PDF")):
                response = await c.get(url+fmt)
                body = await response.read()
                assert body.startswith(magic) and b"PRIVATE" not in body
                assert response.headers["Cache-Control"] == "no-store"
            e.db.update_settings({"participant_id": "P02"})
            assert (await c.get(url+"pdf")).status == 404
        async with TestClient(TestServer(create_app(tmp_path/"demo.db", earth_demo=True))) as c:
            assert (await c.get(url+"pdf")).status == 403
    asyncio.run(run())
