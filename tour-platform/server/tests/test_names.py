from pathlib import Path

import pytest

from mantis_server.names import BadName, inside, safe_name, safe_relpath


@pytest.mark.parametrize("name", ["Palm Hills", "Flat 4", "شقة ١٢", "B-12_north", "v1.2"])
def test_good_names(name):
    assert safe_name(name) == name


def test_spare_spaces_are_tidied():
    assert safe_name("  Palm   Hills ") == "Palm Hills"


@pytest.mark.parametrize("name", [
    "", "   ", ".", "..", "../x", "a/b", "a\\b", "..\\x", "C:", "c:\\windows", "/etc", ".hidden", "ends.",
    "CON", "con", "nul.txt", "COM1", "LPT9.jpg", "a\x00b", "a\nb", "a\tb", "what?", "star*", "a|b", 'q"q', "<x>",
    "x" * 81, "bidi\u202eevil", None, 7,
])
def test_bad_names(name):
    with pytest.raises(BadName):
        safe_name(name)


@pytest.mark.parametrize("path", ["trajectory.txt", "photos/IMG_20270110_113213_00_007.jpg", "raw/day 1/scan.las"])
def test_good_paths(path):
    assert "/".join(safe_relpath(path)) == path


@pytest.mark.parametrize("path", [
    "", "/", "/etc/passwd", "../x", "a/../../x", "a/./b", "a//b", "photos/", "photos\\x.jpg", "..", "a/..",
    "c:/x", "photos/.htaccess", "x.part", "photos/x.jpg.PART", " photos/x.jpg", "photos/x.jpg ", "a/b/c/d/e/f/g",
    "nul", "photos/con.jpg", "x" * 400,
])
def test_bad_paths(path):
    with pytest.raises(BadName):
        safe_relpath(path)


def test_inside_refuses_a_path_that_leaves(tmp_path: Path):
    base = tmp_path / "job"
    base.mkdir()
    assert inside(base, ("photos", "a.jpg")) == base.resolve() / "photos" / "a.jpg"
    with pytest.raises(BadName):
        inside(base, ("..", "x"))
    # a link inside the job folder that points outside is not followed
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (base / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this computer does not allow links")
    with pytest.raises(BadName):
        inside(base, ("link", "x"))
