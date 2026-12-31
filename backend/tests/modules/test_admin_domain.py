from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.modules.admin.domain import (Approval, AuthzError, Grant, Role, Session, activate, decide,
                                      is_allowed, revoke, revoke_user_sessions, session_valid)

NOW = datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc)
U, SITE_A, SITE_B = uuid4(), uuid4(), uuid4()


def grant(role=Role.VH, site=SITE_A, **kw):
    base = dict(user_id=U, site_id=site, role=role, valid_from=NOW - timedelta(days=1),
                valid_to=None, state="active", policy_ver=1)
    return Grant(**{**base, **kw})


def test_ten_roles():
    assert len(Role) == 10


def test_other_site_denied():
    assert is_allowed([grant()], U, SITE_A, "01.update_task", NOW)
    assert not is_allowed([grant()], U, SITE_B, "01.update_task", NOW)


def test_expired_or_pending_or_revoked_denied():
    assert not is_allowed([grant(valid_to=NOW)], U, SITE_A, "01.update_task", NOW)
    assert not is_allowed([grant(state="pending")], U, SITE_A, "01.update_task", NOW)
    assert not is_allowed([revoke(grant())], U, SITE_A, "01.update_task", NOW)


def test_conditional_needs_explicit():
    assert not is_allowed([grant()], U, SITE_A, "02.run_robot", NOW)
    assert is_allowed([grant(explicit=frozenset({"02.run_robot"}))], U, SITE_A, "02.run_robot", NOW)


def test_ht_has_no_robot_command_or_photo():
    g = grant(role=Role.HT, explicit=frozenset({"02.run_robot", "04.upload_photo"}))
    assert not is_allowed([g], U, SITE_A, "02.run_robot", NOW)
    assert not is_allowed([g], U, SITE_A, "04.upload_photo", NOW)


def test_deny_wins():
    g = grant(denied=frozenset({"01.update_task"}))
    assert not is_allowed([g, grant()], U, SITE_A, "01.update_task", NOW)


def test_maker_and_beneficiary_cannot_review():
    maker, rev = uuid4(), uuid4()
    for who in (maker, U):
        with pytest.raises(AuthzError):
            decide(Approval(maker, U, 1), who, "approved")
    a = Approval(maker, U, 1)
    decide(a, rev, "approved")
    with pytest.raises(AuthzError):
        decide(a, rev, "rejected", "x")


def test_reject_needs_reason():
    with pytest.raises(AuthzError):
        decide(Approval(uuid4(), U, 1), uuid4(), "rejected")


def test_activate_only_matching_revision():
    a = Approval(uuid4(), U, 2)
    decide(a, uuid4(), "approved")
    with pytest.raises(AuthzError):
        activate(grant(state="pending", policy_ver=1), a)
    assert activate(grant(state="pending", policy_ver=2), a).state == "active"


def test_revoke_blocks_open_sessions():
    s = [Session(U, NOW + timedelta(hours=1)), Session(uuid4(), NOW + timedelta(hours=1))]
    assert revoke_user_sessions(s, U, NOW) == 1
    assert not session_valid(s[0], NOW) and session_valid(s[1], NOW)
