import pytest

from webdav_sftp import parse_mode


@pytest.mark.parametrize("text,directory,expected", [
    ("", False, None),
    (None, True, None),
    (" 644 ", False, 0o644),
    ("0640", False, 0o640),
    ("2775", True, 0o2775),
])
def test_valid_modes(text, directory, expected):
    assert parse_mode(text, directory=directory) == expected


@pytest.mark.parametrize("text,directory", [
    ("abc", False),
    ("689", False),
    ("64", False),
    ("-644", False),
    ("00644", False),
    ("444", False),  # Eigentümer könnte die eigene Datei nicht schreiben
    ("644", True),  # Ordner ohne x ist nicht betretbar
])
def test_invalid_modes(text, directory):
    with pytest.raises(ValueError):
        parse_mode(text, directory=directory)
