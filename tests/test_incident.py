import numpy as np

from vsa.incident.analyze import cluster_tracks, link_and_score, person_label, segments_from_bins
from vsa.incident.pose import ActionDetector, Obs
from vsa.incident.store import IncidentStore


def standing(x, y=100, h=200, wrist=None, conf=0.9):
    """Upright person at x; optional right wrist position (arm from shoulder)."""
    kp = np.zeros((17, 3), np.float32)
    s = h / 200
    pts = {5: (x - 20 * s, y + 40 * s), 6: (x + 20 * s, y + 40 * s), 11: (x - 15 * s, y + 110 * s),
           12: (x + 15 * s, y + 110 * s), 7: (x - 30 * s, y + 75 * s), 9: (x - 30 * s, y + 105 * s),
           8: (x + 30 * s, y + 75 * s), 10: (x + 30 * s, y + 105 * s), 13: (x - 15 * s, y + 155 * s),
           14: (x + 15 * s, y + 155 * s), 15: (x - 15 * s, y + 195 * s), 16: (x + 15 * s, y + 195 * s)}
    if wrist is not None:
        pts[8] = ((pts[6][0] + wrist[0]) / 2, (pts[6][1] + wrist[1]) / 2)  # elbow halfway: arm straight
        pts[10] = wrist
    for i, (px, py) in pts.items():
        kp[i] = (px, py, conf)
    return Obs(0, (x - 40 * s, y, x + 40 * s, y + h), kp)


def at(o, t):
    o.t = t
    return o


def test_punch_towards_neighbour_is_flagged():
    det = ActionDetector()
    found = []
    for i, t in enumerate(np.arange(0, 1.0, 0.1)):
        punching = i == 5
        a = at(standing(100, wrist=(205, 140) if punching else (130, 205)), t)
        b = at(standing(240), t)
        acts, _, _ = det.step(t, {1: a, 2: b})
        found += acts
    assert [(x.kind, x.actor, x.target) for x in found] == [("strike", 1, 2)]


def test_walking_past_is_not_flagged():
    det = ActionDetector()
    found = []
    for i, t in enumerate(np.arange(0, 3, 0.1)):
        a = at(standing(50 + i * 8), t)        # walking pace
        b = at(standing(400 - i * 8), t)
        acts, _, _ = det.step(t, {1: a, 2: b})
        found += acts
    assert found == []


def test_fast_arm_with_nobody_in_reach_is_not_flagged():
    det = ActionDetector()
    found = []
    for i, t in enumerate(np.arange(0, 1.0, 0.1)):
        a = at(standing(100, wrist=(205, 140) if i == 5 else (130, 205)), t)
        far = at(standing(600), t)
        found += det.step(t, {1: a, 2: far})[0]
    assert found == []


def test_overlapping_people_keypoint_mixup_is_not_flagged():
    det = ActionDetector()
    found = []
    for i, t in enumerate(np.arange(0, 1.0, 0.1)):
        a = at(standing(100 + i * 3, wrist=(150, 140) if i == 5 else (130, 205)), t)
        b = at(standing(125 + i * 3), t)  # mostly behind person 1
        found += det.step(t, {1: a, 2: b})[0]
    assert found == []


def test_walking_step_near_someone_is_not_a_kick():
    det = ActionDetector()
    found = []
    for i, t in enumerate(np.arange(0, 1.0, 0.1)):
        a = at(standing(100), t)
        if i == 5:  # foot swings forward along the ground, not raised
            a.kp[16] = (200, 295, 0.9)
        b = at(standing(240), t)
        found += det.step(t, {1: a, 2: b})[0]
    assert [x.kind for x in found] == []


def lying(x, y=300):
    kp = np.zeros((17, 3), np.float32)
    for i in range(17):
        kp[i] = (x + i * 10, y + (i % 2) * 5, 0.9)
    return Obs(0, (x, y - 20, x + 200, y + 40), kp)


def test_person_on_ground_and_kick_at_them():
    det = ActionDetector()
    started, kicks = [], []
    for i, t in enumerate(np.arange(0, 3, 0.1)):
        victim = at(lying(200), t)
        attacker = at(standing(150, y=140), t)
        if i == 25:  # right ankle swings onto the person on the ground
            attacker.kp[16] = (230, 300, 0.9)
        acts, g, _ = det.step(t, {1: victim, 2: attacker})
        started += g
        kicks += [a for a in acts if a.kind == "kick"]
    assert started == [1]
    assert len(kicks) == 1 and kicks[0].target == 1 and kicks[0].target_down


def test_segments_from_bins():
    segs = segments_from_bins({10: 1, 11: 2, 12: 0, 13: 1, 30: 0.5, 40: 1, 50: 3}, gap=3)
    assert [(a, b) for a, b, _, _ in segs] == [(10, 14.0), (50, 51.0)]  # weak and single blips are dropped
    assert segs[0][3] == 11.5


def test_clustering_respects_cannot_link():
    e = np.array([[1, 0, 0], [0.99, 0.14, 0], [0, 1, 0], [0.98, 0.2, 0]], np.float32)
    e /= np.linalg.norm(e, axis=1, keepdims=True)
    cannot = np.zeros((4, 4), bool)
    cannot[0, 3] = cannot[3, 0] = True  # on screen at the same time
    groups = sorted(sorted(g) for g in cluster_tracks(e, cannot, 0.8))
    assert [2] in groups and not any({0, 3} <= set(g) for g in groups)


def test_labels():
    assert [person_label(i) for i in (0, 1, 25, 26)] == ["Person A", "Person B", "Person Z", "Person AA"]


def test_link_and_score_ranks_attacker_first(db):
    st = IncidentStore(db)
    s1 = db.upsert_source("file", "cam1.mp4", "/tmp/cam1.mp4")
    s2 = db.upsert_source("file", "cam2.mp4", "/tmp/cam2.mp4")
    iid = st.create("test", None, [s1, s2])
    st.set_sync(iid, s1, 10.0)
    st.set_sync(iid, s2, 4.0)  # cam2 started 6 s later
    assert {s["id"]: s["offset"] for s in st.sources(iid)} == {s1: 0.0, s2: 6.0}
    red = np.array([1, 0, 0], np.float32)
    blue = np.array([0, 1, 0], np.float32)
    att1 = st.add_track(iid, s1, 1, 0, 20, 50, red, None, {})
    vic1 = st.add_track(iid, s1, 2, 0, 20, 50, blue, None, {})
    att2 = st.add_track(iid, s2, 7, 0, 15, 40, red * 0.99 + blue * 0.05, None, {})  # same attacker, other camera
    st.add_action(iid, att1, vic1, s1, "strike", 5, None, 4.0, False, None)
    st.add_action(iid, vic1, None, s1, "on_ground", 6, 9, None, False, None)
    st.add_action(iid, att2, None, s2, "kick", 3, None, 4.0, True, None)
    st.add_segment(iid, s1, 4, 10, 5, 5, None)
    link_and_score(st, iid, 0.5)
    people = st.people(iid)
    assert len(people) == 2
    top = people[0]
    assert top["label"] == "Person A" and top["n_cameras"] == 2
    assert top["components"]["strikes"] == 1 and top["components"]["kicks"] == 1 and top["components"]["on_downed"] == 1
    assert people[1]["was_down"] == 1
