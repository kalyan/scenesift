import numpy as np

from vsa.pipeline.faces import Gallery


def _src(db):
    return db.upsert_source("file", "a.mp4", "/tmp/a.mp4")


def test_upsert_is_idempotent(db):
    assert _src(db) == _src(db)


def test_search_by_label_text_and_plate_fragment(db):
    sid = _src(db)
    db.add_event(source_id=sid, type="object", label="person", t_start=1, t_end=3, wall_start=1000)
    db.add_event(source_id=sid, type="plate", label="plate", t_start=5, t_end=6, wall_start=1005, text="AB12 CDE")
    eid = db.add_event(source_id=sid, type="motion", label="motion", t_start=5, t_end=9, wall_start=1005,
                       desc_status="pending", thumb="x.jpg")
    db.set_description(eid, "A red van parks by the gate.", "done")

    assert [e["label"] for e in db.search_events(q="person")] == ["person"]
    assert [e["text"] for e in db.search_events(q="AB12")] == ["AB12 CDE"]
    assert [e["text"] for e in db.search_events(q="b12c")] == ["AB12 CDE"]  # across the space
    assert [e["id"] for e in db.search_events(q="red van")] == [eid]
    assert db.search_events(q="blue van") == []
    assert len(db.search_events(types=["plate", "motion"])) == 2
    assert len(db.search_events(wall_from=1004)) == 2
    assert db.next_pending_description() is None


def test_delete_source_removes_events(db):
    sid = _src(db)
    db.add_event(source_id=sid, type="object", label="car", t_start=0, t_end=1)
    db.delete_source(sid)
    assert db.search_events() == []


def _vec(seed):
    v = np.random.default_rng(seed).normal(size=128).astype(np.float32)
    return v / np.linalg.norm(v)


def test_gallery_matches_enrolled_and_groups_unknowns(db):
    alice = db.add_identity("Alice")
    a = _vec(1)
    db.add_embedding(alice, a, None, "enrol")
    g = Gallery(db, threshold=0.363)

    near_a = a + 0.2 * _vec(2)
    near_a /= np.linalg.norm(near_a)
    ident, name, sim = g.match(near_a, None)
    assert (ident, name) == (alice, "Alice") and sim > 0.363

    stranger = _vec(3)
    u1, n1, _ = g.match(stranger, None)
    assert n1.startswith("Unknown #")
    u2, _, _ = g.match(stranger + 0.05 * _vec(4), None)  # same stranger again -> same group
    assert u2 == u1
    u3, _, _ = g.match(_vec(5), None)  # different stranger -> new group
    assert u3 != u1


def test_naming_unknown_and_merging(db):
    sid = _src(db)
    bob = db.add_identity("Bob")
    unk = db.new_unknown_identity()
    db.add_embedding(unk, _vec(7), None, "auto")
    db.add_event(source_id=sid, type="face", label=db.identity_name(unk), text=db.identity_name(unk),
                 t_start=0, t_end=1, extra={"identity_id": unk})
    survivor = db.rename_identity(unk, "Bob")  # merge into existing Bob
    assert survivor == bob
    assert db.count_embeddings(bob) == 1
    assert [e["label"] for e in db.search_events(q="Bob")] == ["Bob"]
    db.delete_identity(bob)
    assert db.search_events(types=["face"]) == []
