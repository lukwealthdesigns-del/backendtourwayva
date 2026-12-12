"""Admin access to user content: the new permissions exist, only the right roles hold them, and every check in the service is a real code."""
import re
from pathlib import Path

from app.core.admin_permissions import ALL_PERMISSION_CODES, SYSTEM_ROLES

NEW = {"users:edit", "content:view", "content:moderate"}


def test_new_permissions_are_in_the_catalogue():
    assert NEW <= ALL_PERMISSION_CODES


def test_only_the_right_roles_get_content_access_by_default():
    roles = {r.name: r for r in SYSTEM_ROLES}
    assert NEW <= roles["admin"].permissions
    assert {"content:view", "content:moderate"} <= roles["moderation_admin"].permissions
    assert "content:view" in roles["content_admin"].permissions
    for name in ("support_admin", "finance_admin", "analytics_admin"):
        assert not (NEW & roles[name].permissions), f"{name} must not read or change user content by default"
    assert "users:edit" not in roles["moderation_admin"].permissions


def test_every_permission_the_content_service_checks_exists():
    src = (Path(__file__).resolve().parents[2] / "app" / "modules" / "admin" / "content_service.py").read_text(encoding="utf-8")
    used = set(re.findall(r'_need\([a-z_]+, "([a-z_]+:[a-z_]+)"\)', src))
    assert used and used <= ALL_PERMISSION_CODES
