"""Whether a companion is with the player, read from the AI procedure saved in its actor data."""

from skyward.saves.save_followers import companion_status

PLAYER = b"\x40\x00\x14"
OTHER = b"\x40\x12\x34"


class FakeSave:
    """Resolves default-form refids (top bits 01) to their form id, like the real save."""

    def resolve(self, refid):
        return refid & 0x3FFFFF if refid >> 22 == 1 else 0


def actor(procedure, target=b""):
    name = procedure.encode()
    return b"\x00" * 40 + b"\x07\x00Stacked" + bytes([len(name)]) + b"\x00" + name + target + b"\x00" * 40


def test_following_the_player():
    assert companion_status(FakeSave(), actor("Follow", PLAYER)) == "following you"


def test_following_someone_else_is_not_with_you():
    assert companion_status(FakeSave(), actor("Follow", OTHER)) == "not with you"


def test_waiting():
    assert companion_status(FakeSave(), actor("Wait")) == "waiting"


def test_other_procedures_are_not_with_you():
    assert companion_status(FakeSave(), actor("Sandbox")) == "not with you"
    assert companion_status(FakeSave(), b"\x00" * 64) == "not with you"
