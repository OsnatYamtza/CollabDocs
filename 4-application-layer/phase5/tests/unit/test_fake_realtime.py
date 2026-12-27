from collabdocs.infrastructure.fake_realtime import FakeRealtime


def test_broadcasts_are_recorded_in_order():
    realtime = FakeRealtime()
    realtime.attach(app=None, verify_token=None, can_join=None)
    realtime.broadcast_document({"id": "1", "version": 2})
    realtime.broadcast_document({"id": "1", "version": 3})
    assert [d["version"] for d in realtime.broadcasts] == [2, 3]
