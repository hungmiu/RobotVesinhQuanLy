from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.modules.admin.domain import (SITE_WIDE, Approval, AuthzError, Grant, Role, Session, activate,
                                      decide, is_allowed, revoke, revoke_user_sessions, session_valid)

NOW = datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc)
U, SITE_A, SITE_B = uuid4(), uuid4(), uuid4()


def grant(role=Role.VH, site=SITE_A, **kw):
    base = dict(user_id=U, site_id=site, role=role, valid_from=NOW - timedelta(days=1),
                valid_to=None, state="active", policy_ver=1, scopes=frozenset({SITE_WIDE}))
    return Grant(**{**base, **kw})


PD = uuid4()


def pd_grants():
    """Người duyệt: QT được cấp rõ tư cách PD tại SITE_A."""
    return [grant(role=Role.QT, user_id=PD, explicit=frozenset({"07.approve_grant"}))]


def decide_ok(a, who, decision, reason=None, grants=None):
    decide(a, who, decision, reason, reviewer_grants=pd_grants() if grants is None else grants,
           site_id=SITE_A, now=NOW)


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
    maker = uuid4()
    for who in (maker, U):
        g = [grant(role=Role.QT, user_id=who, explicit=frozenset({"07.approve_grant"}))]
        with pytest.raises(AuthzError):
            decide_ok(Approval(maker, U, 1), who, "approved", grants=g)
    a = Approval(maker, U, 1)
    decide_ok(a, PD, "approved")
    with pytest.raises(AuthzError):
        decide_ok(a, PD, "rejected", "x")


def test_reviewer_needs_authority():
    maker, other = uuid4(), uuid4()
    with pytest.raises(AuthzError):  # không có grant nào
        decide_ok(Approval(maker, U, 1), other, "approved", grants=[])
    qt_no_pd = [grant(role=Role.QT, user_id=other)]  # QT nhưng chưa được cấp tư cách PD
    with pytest.raises(AuthzError):
        decide_ok(Approval(maker, U, 1), other, "approved", grants=qt_no_pd)
    other_site = [grant(role=Role.QT, user_id=other, site=SITE_B, explicit=frozenset({"07.approve_grant"}))]
    with pytest.raises(AuthzError):
        decide_ok(Approval(maker, U, 1), other, "approved", grants=other_site)


def test_reject_needs_reason():
    with pytest.raises(AuthzError):
        decide_ok(Approval(uuid4(), U, 1), PD, "rejected")


def test_activate_only_matching_revision():
    a = Approval(uuid4(), U, 2)
    decide_ok(a, PD, "approved")
    with pytest.raises(AuthzError):
        activate(grant(state="pending", policy_ver=1), a)
    assert activate(grant(state="pending", policy_ver=2), a).state == "active"


def test_scope_limits_grant_to_resource():
    zone1, zone2 = uuid4(), uuid4()
    g = grant(scopes=frozenset({("zone", zone1)}))
    assert is_allowed([g], U, SITE_A, "01.update_task", NOW, resource=("zone", zone1))
    assert not is_allowed([g], U, SITE_A, "01.update_task", NOW, resource=("zone", zone2))
    assert not is_allowed([g], U, SITE_A, "01.update_task", NOW)  # cấp cơ sở cần SITE_WIDE ghi rõ
    assert not is_allowed([grant(scopes=frozenset())], U, SITE_A, "01.update_task", NOW)


def test_revoke_all_sessions_on_account_lock():
    s = [Session(U, NOW + timedelta(hours=1), site_ids={SITE_A}),
         Session(uuid4(), NOW + timedelta(hours=1), site_ids={SITE_A})]
    assert revoke_user_sessions(s, U, NOW) == 1
    assert not session_valid(s[0], NOW) and session_valid(s[1], NOW, SITE_A)


def test_revoke_one_site_keeps_other_site_session():
    both = Session(U, NOW + timedelta(hours=1), site_ids={SITE_A, SITE_B})
    only_b = Session(U, NOW + timedelta(hours=1), site_ids={SITE_B})
    assert revoke_user_sessions([both, only_b], U, NOW, site_id=SITE_B) == 2
    assert session_valid(both, NOW, SITE_A) and not session_valid(both, NOW, SITE_B)
    assert not session_valid(only_b, NOW)


def test_export_report_needs_explicit_grant_even_for_roles_that_hold_it():
    for role in (Role.KH, Role.HD, Role.QL):
        assert not is_allowed([grant(role=role)], U, SITE_A, "03.export_report", NOW)
        assert is_allowed([grant(role=role, explicit=frozenset({"03.export_report"}))], U, SITE_A,
                          "03.export_report", NOW)
    for role in (Role.VH, Role.VS, Role.TK, Role.HT, Role.KT, Role.GS):
        g = grant(role=role, explicit=frozenset({"03.export_report"}))
        assert not is_allowed([g], U, SITE_A, "03.export_report", NOW)  # vai trò không có quyền này


def test_p05_permissions_are_reachable_only_with_explicit_grant():
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from app.modules.admin.domain import CONDITIONAL, SITE_WIDE, Grant, Role, is_allowed

    now = datetime.now(timezone.utc)
    site, user = uuid4(), uuid4()
    holders = {"05.approve_obligation": Role.QL, "05.confirm_provider": Role.QL, "05.respond_sign": Role.KH}
    for perm, role in holders.items():
        assert perm in CONDITIONAL

        def grant(explicit):
            return Grant(user, site, role, now - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE}),
                         explicit=frozenset(explicit))
        assert not is_allowed([grant(())], user, site, perm, now)  # thiếu cấp rõ: không có quyền
        assert is_allowed([grant((perm,))], user, site, perm, now)  # có cấp rõ: có quyền
        for other in Role:  # vai trò khác không thể có dù được cấp rõ
            if other != role:
                g = Grant(user, site, other, now - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE}),
                          explicit=frozenset({perm}))
                assert not is_allowed([g], user, site, perm, now), (perm, other)
    # HD lập hồ sơ/đối soát; QT không tự có quyền HD
    hd = Grant(user, site, Role.HD, now - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE}))
    assert is_allowed([hd], user, site, "05.manage_contract", now)
    qt = Grant(user, site, Role.QT, now - timedelta(days=1), None, "active", 1, frozenset({SITE_WIDE}))
    assert not is_allowed([qt], user, site, "05.manage_contract", now)
