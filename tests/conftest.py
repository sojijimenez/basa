from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication
import pytest


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# snapshots kept by the edit guard are not tests
collect_ignore_glob = ["_working/*"]


@pytest.fixture(autouse=True)
def close_windows():
    """Windows left open, with their reading threads, crashed Python as it exited, after "passed"."""
    yield
    app = QApplication.instance()
    if app:
        for w in app.topLevelWidgets():
            w.close()
            w.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


def pytest_sessionfinish(session):
    """A test that copies leaves Python's data on the clipboard, and Python then crashes as it exits, after
    "passed", which hides the real result. Empty the clipboard first."""
    app = QApplication.instance()
    if app:
        app.clipboard().clear()
