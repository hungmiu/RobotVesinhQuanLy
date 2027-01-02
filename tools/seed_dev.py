"""Tạo dữ liệu mẫu CHO MÁY PHÁT TRIỂN: 1 tổ chức, 1 cơ sở, mỗi vai trò 1 tài khoản dev với grant toàn cơ sở.

Dùng: VCLEAN_DATABASE_URL=... python tools/seed_dev.py   (chạy lại an toàn, không tạo trùng)
Đăng nhập thử: POST /api/auth/login {"credential": "<VCLEAN_DEV_LOGIN_SECRET>:dev-ql"} (cần VCLEAN_ENV=dev).
Người lập (dev-seed) và người duyệt (dev-approver) là hai tài khoản riêng, không ai tự duyệt grant của mình;
seed ghi thẳng approval 'approved' (bỏ qua luồng admin.decide) vì chỉ dùng cho dev.
Lưu ý: quyền CONDITIONAL (vd 05.approve_obligation, 02.run_robot) không được cấp ở đây; cấp qua API /api/admin/grants
(dev-qt lập yêu cầu, dev-pd duyệt). Ngoại lệ duy nhất: dev-pd có sẵn 07.approve_grant để luồng duyệt chạy được.
"""
import os
import sys

import psycopg

ROLES = ["VH", "VS", "QL", "GS", "KH", "HD", "KT", "TK", "QT", "HT"]
TAG = "dev"


def one(conn, sql, params=()):
    row = conn.execute(sql, params).fetchone()
    return row[0] if row else None


def ensure_user(conn, subject, name):
    uid = one(conn, "select id from iam.users where issuer='dev' and subject=%s", (subject,))
    return uid or one(conn, "insert into iam.users(issuer,subject,display_name,state) values ('dev',%s,%s,'active') "
                            "returning id", (subject, name))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # console Windows mặc định cp1252 không in được tiếng Việt
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if os.environ.get("VCLEAN_ENV") != "dev":  # chặn seed nhầm vào môi trường thật (tạo tài khoản dev có quyền)
        print("Từ chối: chỉ chạy seed khi VCLEAN_ENV=dev", file=sys.stderr)
        return 2
    dsn = os.environ.get("VCLEAN_DATABASE_URL")
    if not dsn:
        print("Thiếu VCLEAN_DATABASE_URL", file=sys.stderr)
        return 2
    dsn = dsn.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(dsn) as conn:
        org = one(conn, "select id from org.organizations where code=%s", (TAG,)) or one(
            conn, "insert into org.organizations(code,name) values (%s,'Tổ chức dev') returning id", (TAG,))
        group = one(conn, "select id from org.site_groups where org_id=%s and code=%s", (org, TAG)) or one(
            conn, "insert into org.site_groups(org_id,code,name) values (%s,%s,'Nhóm dev') returning id", (org, TAG))
        site = one(conn, "select id from org.sites where group_id=%s and code=%s", (group, TAG)) or one(
            conn, "insert into org.sites(group_id,code,name,timezone,active) "
                  "values (%s,%s,'Cơ sở dev','Asia/Ho_Chi_Minh',true) returning id", (group, TAG))
        maker = ensure_user(conn, "dev-seed", "Dev seed (người lập grant)")
        approver = ensure_user(conn, "dev-approver", "Dev approver (người duyệt grant, không hưởng quyền nào)")
        system = ensure_user(conn, "dev-system", "Dev system actor")
        out = {}
        for code in ROLES:
            role = one(conn, "select id from iam.roles where code=%s", (code,)) or one(
                conn, "insert into iam.roles(code,name) values (%s,%s) returning id", (code, code))
            subject = f"dev-{code.lower()}"
            user = ensure_user(conn, subject, f"Dev {code}")
            out[subject] = user
            if one(conn, "select id from iam.grants where site_id=%s and user_id=%s and role_id=%s and state='active'",
                   (site, user, role)):
                continue
            approval = one(conn, "insert into iam.approvals(site_id,kind,target_type,target_id,revision,maker_id,"
                                 "reviewer_id,decision) values (%s,'grant','grant',gen_random_uuid(),1,%s,%s,'approved') "
                                 "returning id", (site, maker, approver))
            grant = one(conn, "insert into iam.grants(site_id,user_id,role_id,valid,approval_id,state,policy_ver) "
                              "values (%s,%s,%s,tstzrange(now() - interval '1 minute', null),%s,'active',1) returning id",
                        (site, user, role, approval))
            conn.execute("insert into iam.grant_scopes(site_id,grant_id,scope_kind) values (%s,%s,'site')", (site, grant))
        # dev-pd: QT có tư cách phê duyệt grant (07.approve_grant phải cấp rõ); người duyệt là dev-approver, không tự duyệt.
        pd_user = ensure_user(conn, "dev-pd", "Dev PD (người duyệt grant)")
        out["dev-pd"] = pd_user
        qt_role = one(conn, "select id from iam.roles where code='QT'")
        if not one(conn, "select id from iam.grants where site_id=%s and user_id=%s and role_id=%s and state='active'",
                   (site, pd_user, qt_role)):
            approval = one(conn, "insert into iam.approvals(site_id,kind,target_type,target_id,revision,maker_id,"
                                 "reviewer_id,decision) values (%s,'grant','grant',gen_random_uuid(),1,%s,%s,'approved') "
                                 "returning id", (site, maker, approver))
            grant = one(conn, "insert into iam.grants(site_id,user_id,role_id,valid,approval_id,state,policy_ver) "
                              "values (%s,%s,%s,tstzrange(now() - interval '1 minute', null),%s,'active',1) returning id",
                        (site, pd_user, qt_role, approval))
            conn.execute("insert into iam.grant_scopes(site_id,grant_id,scope_kind) values (%s,%s,'site')", (site, grant))
            perm = one(conn, "select id from iam.permissions where code='07.approve_grant'") or one(
                conn, "insert into iam.permissions(code,description) values ('07.approve_grant','07.approve_grant') "
                      "returning id")
            conn.execute("insert into iam.grant_permissions(site_id,grant_id,permission_id,effect) "
                         "values (%s,%s,%s,'allow')", (site, grant, perm))
        # Danh mục mẫu để làm theo hướng dẫn: chưa có API tạo tòa nhà/tầng/khu vực/dịch vụ, nên dev seed sẵn.
        building = one(conn, "select id from org.buildings where site_id=%s and code='A'", (site,)) or one(
            conn, "insert into org.buildings(site_id,code,name) values (%s,'A','Tòa A') returning id", (site,))
        floor = one(conn, "select id from org.floors where building_id=%s and code='T1'", (building,)) or one(
            conn, "insert into org.floors(site_id,building_id,code,level) values (%s,%s,'T1',1) returning id",
            (site, building))
        zones = {}
        for code in ("SANH", "HANHLANG"):
            zones[code] = one(conn, "select id from org.zones where building_id=%s and code=%s", (building, code)) or one(
                conn, "insert into org.zones(site_id,building_id,floor_id,code) values (%s,%s,%s,%s) returning id",
                (site, building, floor, code))
        service = one(conn, "select id from clean.services where org_id=%s and code='LAU_SAN'", (org,)) or one(
            conn, "insert into clean.services(org_id,code,name,method,evidence_rule) "
                  "values (%s,'LAU_SAN','Lau sàn','manual','{}'::jsonb) returning id", (org,))
        conn.commit()
    print(f"site_id={site}  (gửi header X-Site-Id này)")
    print(f"VCLEAN_SYSTEM_ACTOR_ID={system}")
    print(f"ma_khu_vuc_SANH={zones['SANH']}")
    print(f"ma_khu_vuc_HANHLANG={zones['HANHLANG']}")
    print(f"ma_dich_vu_LAU_SAN={service}")
    for subject, user_id in out.items():
        print(f"tài khoản: {subject}  mã người dùng: {user_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
