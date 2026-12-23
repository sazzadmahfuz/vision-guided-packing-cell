"""CrossPoint: the operator console (cell_live) as a desktop program.

One process: a native window (pywebview, WebView2) and, in a background thread, the same backend that
`python -m cell_live` starts. Closing the window stops the backend; while a run is active the window does not close.

    python -m cell_desktop [--config PATH] [--port N]     from software/, with the build venv's Python
    python -m cell_desktop --self-test OUT.json           no window, no backend: can this Python run the console?

Installed, the same package runs from loose files beside CrossPoint.exe (software/installer/README.md).
"""
