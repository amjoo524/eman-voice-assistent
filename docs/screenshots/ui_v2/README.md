# UI v2 screenshot evidence

These images were captured from the PySide6 widgets with `QT_QPA_PLATFORM=offscreen` and `QWidget.grab().save()`. The app was isolated from microphone, network, API keys, and persistent user settings; the smoke harness substitutes the external providers.

The three Error-state captures preserve the dashboard and set the state indicators directly for a stable screenshot. Other state captures use the matching assistant state. The side-by-side image places the supplied reference on the left and the rendered dashboard on the right. It is provided for visual review, not as a claim of a match.

CPU usage was not measured.
