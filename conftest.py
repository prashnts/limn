# Tests never touch the real capture store (RAM on the Pi, limn_cam/scan.py)
import os

import pytest

# The shell's own settings stay out of what the tests start (Firefox, Hugin, kicad-cli, the MCU sims):
# its LC_* (fr_FR: decimal commas) and the VIRTUAL_ENV a cd elsewhere left (zsh workon_cwd: uv run
# --active would sync that one with limn's packages). `uv run pytest` runs every suite (testpaths).
for _k in [k for k in os.environ if k.startswith('LC_')]:
    del os.environ[_k]
os.environ['LC_ALL'] = 'C.UTF-8'
os.environ.pop('VIRTUAL_ENV', None)


@pytest.fixture(autouse=True)
def _captures(tmp_path, monkeypatch):
    monkeypatch.setenv('LIMN_CAPTURES', str(tmp_path / 'captures'))


def pytest_configure(config):
    # The UI tests (plot/tests/test_ui.py) run in Firefox unless --browser says otherwise
    if config.pluginmanager.hasplugin('playwright') and not config.getoption('browser', None):
        config.option.browser = ['firefox']
