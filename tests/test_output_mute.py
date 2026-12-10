import json

from meeting_agent import output_mute
from meeting_agent.output_mute import SILENT, MuteKeeper, Output

from test_listener import Clock, _daemon, _events


class FakeMac:
    def __init__(self, volume=88, muted=True):
        self.output = Output(volume, muted)
        self.writes = []

    def read(self):
        return self.output

    def write(self, output):
        self.writes.append(output)
        self.output = output
        return True


def _keeper(mac, notes=None):
    return MuteKeeper(read=mac.read, write=mac.write, interval=60, notify=(notes if notes is not None else []).append)


def test_a_muted_mac_becomes_volume_zero_and_comes_back():
    mac, notes = FakeMac(88, True), []
    keeper = _keeper(mac, notes)
    keeper.start()
    assert mac.output == SILENT
    assert len(notes) == 1 and "volume 0" in notes[0]
    keeper.stop()
    assert mac.output == Output(88, True)


def test_muting_again_during_the_meeting_is_swapped_and_the_first_state_restored():
    mac = FakeMac(50, False)
    keeper = _keeper(mac)
    keeper.start()
    assert mac.writes == []  # not muted: nothing to do
    mac.output = Output(50, True)
    keeper.check()
    assert mac.output == SILENT
    mac.output = Output(0, True)  # mute pressed again at volume 0
    keeper.check()
    keeper.stop()
    assert mac.output == Output(50, True)
    assert keeper.describe() == {"swaps": 2}


def test_a_volume_turned_up_during_the_meeting_is_left_alone():
    mac = FakeMac(88, True)
    keeper = _keeper(mac)
    keeper.start()
    mac.output = Output(30, False)  # you wanted to hear the call
    keeper.stop()
    assert mac.output == Output(30, False)


def test_an_unreadable_output_changes_nothing():
    writes = []
    keeper = MuteKeeper(read=lambda: None, write=writes.append, interval=60)
    keeper.start()
    keeper.stop()
    assert writes == []


async def test_the_listener_keeps_the_meeting_audible_only_when_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(output_mute, "supported", lambda: True)
    mac = FakeMac(88, True)
    daemon, _ = _daemon(tmp_path, Clock(), capture_when_muted=True, echo_window_seconds=0)
    daemon.mute_keeper_factory = lambda: _keeper(mac)
    await daemon.start_meeting("requested")
    assert mac.output == SILENT
    meeting = daemon.storage.directory
    await daemon.stop_meeting("requested")
    assert mac.output == Output(88, True)
    assert daemon.mute_keeper is None
    assert json.loads((meeting / "metadata.json").read_text())["output_mute"] == {"swaps": 1}

    other = FakeMac(88, True)
    daemon2, _ = _daemon(tmp_path / "off", Clock(), echo_window_seconds=0)
    daemon2.mute_keeper_factory = lambda: _keeper(other)
    await daemon2.start_meeting("requested")
    await daemon2.stop_meeting("requested")
    assert other.writes == []
    assert "MEETING_END" in [e["type"] for e in _events(daemon2)]
