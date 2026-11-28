"""Environment variable naming rules and no real secrets in committed example files."""

import importlib.util
from pathlib import Path

_path = Path(__file__).parents[2] / "scripts" / "check_env_names.py"
_spec = importlib.util.spec_from_file_location("check_env_names", _path)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


def test_committed_env_examples_and_code_follow_the_naming_rules():
    assert check.run() == []


def test_a_real_looking_key_or_a_lowercase_name_in_an_example_file_is_caught(tmp_path):
    bad = tmp_path / ".env.example"
    bad.write_text("Test_Key_ID = rzp_test_AbCdEfGh123456\nGOOD_NAME=1\n")
    check.ROOT = tmp_path
    try:
        problems = check.check_file(bad, example=True)
    finally:
        check.ROOT = Path(__file__).parents[2]
    text = " ".join(problems)
    assert (
        "UPPER_SNAKE_CASE" in text
        and "spaces around" in text
        and "secret-looking" in text
    )
