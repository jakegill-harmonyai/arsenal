import pytest


@pytest.fixture
def pin():
    return {
        "id": "report-fork",
        "version": "2.0.0",
        "basePath": "/reports",
        "navigation": [{"route": "list", "label": "My reports"}],
    }


@pytest.fixture
def release():
    return {
        "id": "report-fork",
        "version": "2.0.0",
        "sdk": 1,
        "entry": "assets/entry-12345678.js",
        "routes": [
            {"id": "list", "title": "Reports", "layout": "standard"},
            {
                "id": "edit",
                "title": "Editor",
                "path": "/edit",
                "subpaths": True,
                "layout": "fullscreen",
                "imports": ["assets/edit-12345678.js"],
            },
            {"id": "help", "title": "Help", "path": "/edit/help", "layout": "standard"},
        ],
    }
