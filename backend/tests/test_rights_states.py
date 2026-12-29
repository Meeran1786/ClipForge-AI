"""Rights states (Phase 12, Stage 4): pending and not-authorised permission, an end date, conditions,
and that publishing is refused for missing, incomplete, pending, refused or expired permission, both by
the API and again by the upload stage. The download gate is unchanged."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from clipforge import youtube as yt
from clipforge.rights import PUBLISH_REFUSAL, download_blocker, publish_status

from .test_qc_export import finished_project, wait_ready
from .test_shorts_checklist import make_clip, video_file  # noqa: F401  (fixture)
from .test_youtube import client, client_file, connect  # noqa: F401  (fixtures)

TODAY = date(2026, 12, 8)


def project(status="licensed", creator="Studio", note="Email of 1 Dec", expires=None, restrictions=None):
    return SimpleNamespace(rights_status=status, creator=creator, rights_note=note, rights_expires=expires,
                           rights_restrictions=restrictions)


@pytest.mark.parametrize(("p", "expected"), [
    (project("own", None, None, "2000-01-01"), "own"),  # own footage never expires
    (project(), "licensed"),
    (project(expires="2026-12-08"), "licensed"),  # valid through its last day
    (project(expires="2026-12-07"), "expired"),
    (project("creator_permission", expires="2026-12-01"), "expired"),
    (project(note=" "), "invalid"),
    (project(creator=None), "invalid"),
    (project("pending"), "pending"),
    (project("not_authorized"), "not_authorized"),
    (project("unverified"), "unverified"),
])
def test_the_status_publishing_goes_by(p, expected):
    assert publish_status(p, TODAY) == expected


@pytest.mark.parametrize("status", ["pending", "not_authorized", "invalid", "expired", "unverified"])
def test_every_unauthorised_state_is_refused_with_its_reason(video_file, status):  # noqa: F811
    why = yt.publish_blocker(status, make_clip(video_file))
    assert why == PUBLISH_REFUSAL[status]
    result = yt.shorts_checklist(status, make_clip(video_file), connected=True, channel="c", defaults={})
    item = next(i for i in result["items"] if i["name"] == "rights")
    assert item["status"] == "fail" and not result["passed"]


def test_conditions_and_end_date_are_shown_on_the_checklist(video_file):  # noqa: F811
    result = yt.shorts_checklist("creator_permission", make_clip(video_file), connected=True, channel="c", defaults={},
                                 rights_info={"expires": "2027-03-01", "restrictions": "No monetisation"})
    items = {i["name"]: i for i in result["items"]}
    assert "Valid until 2027-03-01" in items["rights"]["detail"]
    assert items["conditions"]["status"] == "warn" and "No monetisation" in items["conditions"]["detail"]


def test_the_download_gate_is_unchanged():
    assert download_blocker("pending", "Studio", "asked") is not None
    assert download_blocker("not_authorized", "Studio", "refused") is not None
    assert download_blocker("licensed", "Studio", "CC BY") is None


def expire(client, project_id, days_ago=1, status="licensed"):
    r = client.patch(f"/api/projects/{project_id}/rights", json={
        "rights_status": status, "creator": "Studio", "rights_note": "Written permission by email.",
        "rights_expires": (date.today() - timedelta(days=days_ago)).isoformat(),
        "rights_restrictions": "Credit in the description"})
    assert r.status_code == 200, r.text
    return r.json()


def test_expired_permission_is_refused_by_the_api_and_nothing_reaches_youtube(client, client_file, fake_google,
                                                                                sample_video):
    connect(client, client_file, fake_google)
    proj, clip = finished_project(client, sample_video, rights="licensed", creator="Studio")
    body = expire(client, proj["id"])
    assert body["rights_expires"] and body["rights_restrictions"] == "Credit in the description"
    assert body["publish_status"] == "expired"
    before = len(fake_google.requests)
    r = client.post(f"/api/projects/{proj['id']}/upload", json={"clip_ids": [clip["id"]], "override": True})
    assert r.status_code == 409 and "expired" in r.json()["error"]
    assert len(fake_google.requests) == before and fake_google.uploads == []
    check = client.get(f"/api/projects/{proj['id']}/clips/{clip['id']}/publish-checklist").json()
    assert next(i for i in check["items"] if i["name"] == "rights")["status"] == "fail"
    # a renewed end date in the future lets it through again
    body = expire(client, proj["id"], days_ago=-30)
    assert body["publish_status"] == "licensed"


def test_the_upload_stage_refuses_expired_permission_itself(client, client_file, fake_google, sample_video):
    connect(client, client_file, fake_google)
    proj, clip = finished_project(client, sample_video, rights="licensed", creator="Studio")
    expire(client, proj["id"])
    client.app.state.ctx.worker.enqueue("upload", project_id=proj["id"], params={"clip_ids": [clip["id"]]})
    wait_ready(client, proj["id"])
    job = client.get(f"/api/jobs?project_id={proj['id']}").json()[0]
    assert job["kind"] == "upload" and job["status"] == "failed" and "expired" in job["error"]
    assert fake_google.uploads == []


def test_pending_permission_cannot_be_made_public(client, client_file, fake_google, sample_video):
    connect(client, client_file, fake_google)
    proj, clip = finished_project(client, sample_video, rights="licensed", creator="Studio")
    client.post(f"/api/projects/{proj['id']}/upload", json={"clip_ids": [clip["id"]]})
    wait_ready(client, proj["id"])
    [clip] = client.get(f"/api/projects/{proj['id']}/clips").json()
    client.patch(f"/api/projects/{proj['id']}/rights", json={"rights_status": "pending", "creator": "Studio",
                                                            "rights_note": "Asked on 1 Dec"})
    r = client.post(f"/api/projects/{proj['id']}/clips/{clip['id']}/publish",
                    json={"privacy": "public", "title": clip["youtube"]["title"], "confirm": True})
    assert r.status_code == 409 and "pending" in r.json()["error"] and fake_google.updates == []


def test_the_rights_record_carries_the_end_date_and_conditions(client, sample_video, settings):
    import json

    body = {"source": "local", "path": str(sample_video), "rights_status": "creator_permission", "creator": "Studio",
            "rights_note": "Email", "rights_expires": "2027-06-30", "rights_restrictions": "No monetisation"}
    proj = client.post("/api/projects", json=body).json()
    record = json.loads((settings.project_dir(proj["id"]) / "rights.json").read_text(encoding="utf-8"))
    assert record["expires"] == "2027-06-30" and record["restrictions"] == "No monetisation"
    assert proj["rights_expires"] == "2027-06-30" and proj["publish_status"] == "creator_permission"
