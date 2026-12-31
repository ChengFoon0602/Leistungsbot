# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The maintenance commands: /showIds, /stats, /botlogs, /backup.

These commands read the bot's group registry (stored on the data volume),
the real poll count from the database and real log records. Tests run from an
empty working directory and never pre-seed `joined_groups.txt` or
`POLL_LOGS.txt` files. See #131.
"""

from __future__ import annotations

import logging

import pytest

from leistungsbot import log_capture
from leistungsbot.group_registry import GroupRegistry
from tests import support

STRANGER = "hackl"


@pytest.fixture
def workdir(monkeypatch, tmp_path):
    """Run from an empty working directory with isolated persistent storage."""
    from leistungsbot import leistungs_config as lc

    monkeypatch.setitem(
        lc.config["sqlite"],
        "path",
        str(tmp_path / "bot-data" / "leistungs_db.sqlite"),
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def clean_file_logs():
    """Ensure rotating file log handlers are closed after the test."""
    yield
    log_capture.teardown_file_logging()


# --- /stats -------------------------------------------------------------


def test_stats_reports_real_poll_and_group_counts(app, workdir):
    support.send_command(app, "hello", chat_id=-100501, chat_type="supergroup")
    support.send_command(app, "hi there", chat_id=-100502, chat_type="group")
    support.send_command(
        app,
        "/stats",
        chat_id=-100501,
        chat_type="supergroup",
    )

    support.assert_said(app, "Number of polls Made: 41")
    support.assert_said(app, "#Nr of groups bot has been added to: 2")
    support.assert_no_dev_error(app)


def test_stats_is_refused_to_a_stranger(app, workdir):
    support.send_command(app, "/stats", username=STRANGER)

    support.assert_said(app, "You Are Not Allowed To Use This Command")


def test_stats_works_with_no_groups_recorded(app, workdir):
    support.send_command(
        app,
        "/stats",
        chat_type="private",
        chat_id=999999,
    )

    support.assert_said(app, "Number of polls Made: 41")
    support.assert_said(app, "#Nr of groups bot has been added to: 0")
    support.assert_no_dev_error(app)


def test_groups_is_the_same_command(app, workdir):
    support.send_command(app, "/groups")

    support.assert_said(app, "Number of polls Made:")
    support.assert_no_dev_error(app)


# --- /botlogs -----------------------------------------------------------


def test_botlogs_sends_real_captured_logs(app, workdir):
    logging.getLogger("leistungsbot-test").info("marker-from-memory-9876")

    support.send_command(app, "/botlogs")

    assert app.bot.send_document.called
    assert b"marker-from-memory-9876" in app.documents[-1][2]
    support.assert_no_dev_error(app)


def test_botlogs_reads_the_log_file_on_the_data_volume(
    app,
    workdir,
    clean_file_logs,
):
    path = log_capture.setup_file_logging()
    logging.getLogger("leistungsbot-test").info("marker-from-file-5432")
    for handler in logging.getLogger().handlers:
        handler.flush()

    support.send_command(app, "/botlogs")

    assert path.is_file()
    assert app.bot.send_document.called
    assert b"marker-from-file-5432" in app.documents[-1][2]
    assert app.documents[-1][1] == "leistungsbot.log"
    support.assert_no_dev_error(app)


def test_botlogs_is_refused_to_a_stranger(app, workdir):
    support.send_command(app, "/botlogs", username=STRANGER)

    support.assert_said(app, "You Are Not Allowed For This Command")
    assert not app.bot.send_document.called


# --- /showIds -----------------------------------------------------------


def test_show_ids_lists_only_group_chats(app, workdir):
    support.send_command(app, "ping", chat_id=-100701, chat_type="supergroup")
    support.send_command(app, "pong", chat_id=-100702, chat_type="group")
    support.send_command(app, "dm", chat_id=777777, chat_type="private")
    app.outbox.clear()
    app.documents.clear()

    support.send_command(app, "/showIds", chat_id=-100701)

    assert app.bot.send_document.called
    sent = app.documents[-1][2].decode("utf-8")
    assert "-100701" in sent
    assert "-100702" in sent
    assert "777777" not in sent
    support.assert_no_dev_error(app)


def test_show_ids_survives_a_restart_of_the_registry(app, workdir):
    support.send_command(app, "join", chat_id=-100888, chat_type="supergroup")
    app.documents.clear()

    # Simulate a new process using the same persistent data directory.
    app.group_registry = GroupRegistry()
    support.send_command(app, "/showIds")

    assert b"-100888" in app.documents[-1][2]


def test_show_ids_is_refused_to_a_stranger(app, workdir):
    support.send_command(app, "/showIds", username=STRANGER)

    support.assert_said(app, "You Are Not Allowed To Use This Command")
    assert not app.bot.send_document.called


def test_show_ids_without_known_groups_still_sends_a_list(app, workdir):
    support.send_command(
        app,
        "/showIds",
        chat_type="private",
        chat_id=999999,
    )

    assert app.bot.send_document.called
    assert b"No group chats recorded yet." in app.documents[-1][2]
    support.assert_no_dev_error(app)


def test_my_chat_member_updates_track_join_and_leave(app, workdir):
    import telebot

    def member_update(update_id, status):
        return telebot.types.Update.de_json(
            {
                "update_id": update_id,
                "my_chat_member": {
                    "chat": {
                        "id": -100999,
                        "type": "supergroup",
                        "title": "Neue Gruppe",
                    },
                    "from": {"id": 42, "is_bot": False, "first_name": "A"},
                    "date": 1700000000,
                    "old_chat_member": {
                        "user": {"id": 7, "is_bot": True, "first_name": "B"},
                        "status": "left",
                    },
                    "new_chat_member": {
                        "user": {"id": 7, "is_bot": True, "first_name": "B"},
                        "status": status,
                    },
                },
            },
        )

    app.bot.process_new_updates([member_update(1, "member")])
    assert "-100999" in app.group_registry.groups()

    app.bot.process_new_updates([member_update(2, "kicked")])
    assert "-100999" not in app.group_registry.groups()


# --- /backup ------------------------------------------------------------


def test_backup_is_refused_to_a_pleb(pleb):
    support.send_command(pleb, "/backup")

    support.assert_said(pleb, "nicht für den Pöbel")
    assert not pleb.bot.send_document.called


def test_backup_announces_itself_first(app):
    support.send_command(app, "/backup")

    support.assert_said(app, "I grab da de Datenbank zaum")
