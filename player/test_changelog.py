import os
import sys

import changelog


def test_parse_sorts_versions_and_extracts_bullets():
    assert changelog.parse_changelog(
        "# Log\n- ignored\n## 1.2.0\n- Earlier\n## 1.10.0\n"
        "### Added\n- New\n  continuation\n- Next\n## Unreleased\n- Ignore\n"
    ) == [{"version": "1.10.0", "changes": ["New", "Next"]},
          {"version": "1.2.0", "changes": ["Earlier"]}]


def test_changelog_routes_use_packaged_path_and_invalidate_by_mtime_on_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(changelog.player_state, "HERE", tmp_path / "player")
    monkeypatch.setattr(changelog.player_state, "settings", lambda: {"changelog_seen": "1.2.0"})
    monkeypatch.setattr(changelog.remote_security, "_remote_ok", lambda request: None)
    source = tmp_path / "CHANGELOG.md"
    source.write_text("## 1.2.0\n- Changed\n", encoding="utf-8")
    assert changelog.get_changelog()["unread"] is False
    stamp = source.stat().st_mtime_ns
    source.write_text("## 1.3.0\n- Added\n", encoding="utf-8")
    os.utime(source, ns=(stamp, stamp + 2_000_000_000))
    assert changelog.get_mobile_changelog(None) == {
        "versions": [{"version": "1.3.0", "changes": ["Added"]}],
        "unread": True,
    }
    source.unlink()
    assert changelog.get_changelog() == {"versions": [], "unread": False}
