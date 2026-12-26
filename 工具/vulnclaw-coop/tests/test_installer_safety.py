"""Installer safety: self-heal must not pollute the rollback baseline; rollback
of config/skill must be guarded (only act on files that are still ours).

Run with the system interpreter::

    python3 -m pytest -q 工具/vulnclaw-coop/tests/test_installer_safety.py
"""

import importlib.util
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("install_coop", HERE / "install_coop.py")
ic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ic)

BASE_CONFIG = "mcp:\n  servers:\n"


def _backups(path: Path):
    return sorted(path.parent.glob(path.name + ".bak-coop-*"))


def test_fresh_config_creates_backup(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(BASE_CONFIG, encoding="utf-8")
    changed, _ = ic.patch_config(cfg)
    assert changed
    assert len(_backups(cfg)) == 1
    assert _backups(cfg)[0].read_text(encoding="utf-8") == BASE_CONFIG


def test_self_heal_does_not_backup_patched_content(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(BASE_CONFIG, encoding="utf-8")
    ic.patch_config(cfg)
    pristine_backup = _backups(cfg)[0]
    stale = cfg.read_text(encoding="utf-8").replace(str(ic.HERE), "/old/ws")
    cfg.write_text(stale, encoding="utf-8")
    changed, note = ic.patch_config(cfg)
    assert changed and "updated" in note
    assert str(ic.HERE) in cfg.read_text(encoding="utf-8")
    assert len(_backups(cfg)) == 1, "self-heal created a patched-content backup"
    assert _backups(cfg)[0] == pristine_backup
    assert pristine_backup.read_text(encoding="utf-8") == BASE_CONFIG


def _fake_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    (home / ".vulnclaw" / "skills").mkdir(parents=True)
    return home


def _fake_sp(tmp_path: Path) -> Path:
    sp = tmp_path / "site-packages"
    (sp / "vulnclaw" / "agent").mkdir(parents=True)
    (sp / "vulnclaw" / "cli").mkdir(parents=True)
    return sp


def test_rollback_config_guard(tmp_path):
    home = _fake_home(tmp_path)
    sp = _fake_sp(tmp_path)
    cfg = home / ".vulnclaw" / "config.yaml"
    cfg.write_text(BASE_CONFIG, encoding="utf-8")
    ic.patch_config(cfg)  # creates pristine backup + coop block
    result = ic.rollback(sp, home=home)
    assert str(cfg) in result["restored"]
    assert cfg.read_text(encoding="utf-8") == BASE_CONFIG

    # config without coop block must be left alone
    cfg.write_text("mcp:\n  servers:\n    other:\n      enabled: true\n", encoding="utf-8")
    before = cfg.read_text(encoding="utf-8")
    result = ic.rollback(sp, home=home)
    assert str(cfg) not in result["restored"]
    assert cfg.read_text(encoding="utf-8") == before
    assert any("config" in s for s in result["skipped"])


def test_rollback_skill_guard(tmp_path):
    home = _fake_home(tmp_path)
    sp = _fake_sp(tmp_path)
    skills = home / ".vulnclaw" / "skills"
    skill = skills / "coop-executor"
    skill.mkdir()
    source_text = (ic.SKILL_SRC / "SKILL.md").read_text(encoding="utf-8")
    (skill / "SKILL.md").write_text(source_text, encoding="utf-8")
    bak = skills / "coop-executor.bak-coop-20260101-000000"
    bak.mkdir()
    (bak / "SKILL.md").write_text("old version", encoding="utf-8")
    result = ic.rollback(sp, home=home)
    assert str(skill) in result["restored"]
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == "old version"

    # modified skill must be left alone
    (skill / "SKILL.md").write_text("user customized", encoding="utf-8")
    result = ic.rollback(sp, home=home)
    assert str(skill) not in result["restored"]
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == "user customized"
    assert any("coop-executor" in s for s in result["skipped"])


def test_rollback_skill_removed_when_no_backup(tmp_path):
    home = _fake_home(tmp_path)
    sp = _fake_sp(tmp_path)
    skill = home / ".vulnclaw" / "skills" / "coop-executor"
    skill.mkdir()
    source_text = (ic.SKILL_SRC / "SKILL.md").read_text(encoding="utf-8")
    (skill / "SKILL.md").write_text(source_text, encoding="utf-8")
    result = ic.rollback(sp, home=home)
    assert not skill.exists()
    assert any("removed" in s for s in result["restored"])


def test_rollback_venv_marker_guard(tmp_path):
    sp = _fake_sp(tmp_path)
    home = _fake_home(tmp_path)
    orch = sp / "vulnclaw" / "orchestrator.py"
    orch.write_text("# pristine upstream\n", encoding="utf-8")
    bak = sp / "vulnclaw" / "orchestrator.py.bak-coop-20260101-000000"
    shutil.copy2(orch, bak)
    # no marker -> upgraded/foreign file, refuse to downgrade
    result = ic.rollback(sp, home=home)
    assert str(orch) not in result["restored"]
    assert any("orchestrator" in s for s in result["skipped"])
    # marker present -> restore
    orch.write_text("# pristine upstream\n# coop-merge-v3\n", encoding="utf-8")
    result = ic.rollback(sp, home=home)
    assert str(orch) in result["restored"]
    assert orch.read_text(encoding="utf-8") == "# pristine upstream\n"