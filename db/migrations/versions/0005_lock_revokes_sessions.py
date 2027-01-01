"""Khóa/vô hiệu tài khoản tự hủy mọi phiên ở mức CSDL (mở khóa không làm phiên cũ sống lại)."""
from alembic import op

revision = "0005"
down_revision = "0004"

FUNCTION = """
CREATE OR REPLACE FUNCTION iam.revoke_sessions_on_user_deactivate() RETURNS trigger AS $$
BEGIN
  UPDATE iam.sessions SET revoked_at = now() WHERE user_id = NEW.id AND revoked_at IS NULL;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

TRIGGER = """
CREATE TRIGGER trg_users_deactivate_revoke_sessions
AFTER UPDATE OF state ON iam.users
FOR EACH ROW WHEN (OLD.state = 'active' AND NEW.state <> 'active')
EXECUTE FUNCTION iam.revoke_sessions_on_user_deactivate()
"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute(TRIGGER)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_users_deactivate_revoke_sessions ON iam.users")
    op.execute("DROP FUNCTION IF EXISTS iam.revoke_sessions_on_user_deactivate()")
