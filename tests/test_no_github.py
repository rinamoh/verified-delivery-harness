"""Tests never create repos: GitHub stays off even when the GitHub App settings are in the environment."""


def test_github_is_off_in_tests(monkeypatch):
    from harness.github import GitHubApp
    for k, v in {"VDH_GITHUB_APP_ID": "1", "VDH_GITHUB_APP_KEY": "k", "VDH_GITHUB_ORG": "o"}.items():
        monkeypatch.setenv(k, v)
    assert GitHubApp.from_env() is None
