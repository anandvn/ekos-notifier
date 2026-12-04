import logging
from importlib.metadata import version

import pytest

from ekos_notifier import __version__, cli
from ekos_notifier.cli import main


def test_version_matches_package_metadata():
    assert __version__ == version("ekos-notifier")


def test_no_command_prints_help(capsys):
    assert main([]) == 0
    assert "ekos-notifier" in capsys.readouterr().out


def test_doctor_runs_the_checks(monkeypatch, tmp_path):
    from ekos_notifier import doctor

    seen = {}

    async def fake_run(config_path, db):
        seen.update(config=config_path, db=db)
        return 1

    monkeypatch.setattr(doctor, "run", fake_run)
    db = tmp_path / "x.db"
    assert main(["doctor", "--config", "c.yaml", "--db", str(db)]) == 1
    assert seen == {"config": "c.yaml", "db": db}


def test_config_check_without_a_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert main(["config", "check"]) == 0
    assert "records only" in capsys.readouterr().out


def test_config_check_flags_a_bad_url(tmp_path, capsys):
    cfg = tmp_path / "config.yaml"
    cfg.write_text('notify:\n  - "pover://short@x"\n  - "nonsense"\n')
    assert main(["config", "check", "--config", str(cfg)]) == 1
    assert "NOT a valid Apprise URL" in capsys.readouterr().err


def test_config_check_rejects_bad_yaml(tmp_path, capsys):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("notify: [unclosed\n")
    assert main(["config", "check", "--config", str(cfg)]) == 1
    assert "not valid YAML" in capsys.readouterr().err


def test_test_notify_needs_notifiers(tmp_path, capsys):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("notify: []\n")
    assert main(["test-notify", "--config", str(cfg)]) == 1


def test_config_without_subcommand_is_usage_error():
    with pytest.raises(SystemExit) as exc:
        main(["config"])
    assert exc.value.code == 2


def test_config_rejects_a_bad_expiry(tmp_path, capsys):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("notify_expire_minutes: soon\n")
    assert main(["config", "check", "--config", str(cfg)]) == 1
    assert "notify_expire_minutes" in capsys.readouterr().err


def test_config_check_shows_battery_levels(tmp_path, capsys):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("power:\n  preset: auto\n  battery: lifepo4_12v\n")
    assert main(["config", "check", "--config", str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "battery: lifepo4_12v, low at or under 12.8 V, critical at or under 12 V" in out
    assert "'power.preset' isn't used (power boxes are recognised automatically)" in out
    cfg.write_text("power:\n  battery: mains\n")
    assert main(["config", "check", "--config", str(cfg)]) == 0
    assert "battery: mains, voltage alerts off" in capsys.readouterr().out


def test_config_check_shows_dew_and_cooler(tmp_path, capsys):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("alerts:\n  dew_margin_c: 3\n  cooler_tolerance_c: 0\n")
    assert main(["config", "check", "--config", str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "dew risk: margin under 3 °C" in out and "cooler: off" in out


@pytest.fixture
def root_logging():
    root = logging.getLogger()
    saved = root.handlers[:], root.level
    yield
    for h in root.handlers:
        if h not in saved[0]:
            h.close()
    root.handlers, root.level = saved[0], saved[1]


def test_the_service_logs_to_a_file_next_to_its_database(tmp_path, root_logging):
    path = cli.log_path(tmp_path / "data" / "ekos-notifier.db")
    assert path == tmp_path / "data" / "ekos-notifier.log"
    assert cli.setup_logging(False, path) == path
    logging.getLogger("ekos_notifier").info("Session started")
    logging.getLogger("ekos_notifier").debug("not at the default level")
    for h in logging.getLogger().handlers:
        h.flush()
    text = path.read_text()
    assert "INFO ekos_notifier: Session started" in text and "default level" not in text


def test_the_log_file_is_rotated(tmp_path, root_logging, monkeypatch):
    monkeypatch.setattr(cli, "LOG_MAX_BYTES", 200)
    path = tmp_path / "ekos-notifier.log"
    cli.setup_logging(False, path)
    for n in range(100):
        logging.getLogger("ekos_notifier").info("line %d", n)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == [f"ekos-notifier.log{s}" for s in ("", ".1", ".2", ".3", ".4")]


def test_an_unwritable_log_file_leaves_the_journal(tmp_path, root_logging, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("")
    assert cli.setup_logging(False, blocker / "ekos-notifier.log") is None
    assert "Can't write the log file" in capsys.readouterr().err
