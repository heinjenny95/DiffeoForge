"""Coalesce repeated clicks only while the identical pilot inspection is loading."""

from dataclasses import dataclass


@dataclass(frozen=True)
class InspectionScope:
    """A new decision can replace the selected fit without changing directories."""

    view: object
    route: object

    @classmethod
    def capture(cls, window):
        return cls(getattr(window, "_prepared_view", None), getattr(window, "_pilot_route", None))

    def matches(self, window):
        return (not window._view_loading and not getattr(window, "_restoring_search", False)
                and self.view is getattr(window, "_prepared_view", None)
                and self.route is getattr(window, "_pilot_route", None))


@dataclass(frozen=True)
class _Inspection:
    token: int
    scope: InspectionScope
    key: tuple
    options: tuple
    view_hint: object


def request_inspection(window, key, prepare, *, options=(), view_hint=None):
    loader = window._viewer_preparation
    scope = InspectionScope.capture(window)
    previous = getattr(window, "_pilot_inspection", None)
    if (previous is not None and loader.is_current_request(previous.token)
            and previous.scope.matches(window) and previous.view_hint is view_hint
            and previous.key == key and previous.options == options):
        return
    token = loader.request_operation(key, prepare)
    # An activity listener can synchronously queue a different request.
    if token is not None and loader.is_current_request(token):
        window._pilot_inspection = _Inspection(token, scope, key, options, view_hint)


def finish_inspection(window):
    """Release before a modal viewer re-enters the pilot. Never cache a result."""
    request = getattr(window, "_pilot_inspection", None)
    window._pilot_inspection = None
    if request is None or not window._viewer_preparation.is_current_request(request.token):
        return True  # A separate comparison handler owns this delivery.
    # Completed options may be inspected while another option is computing.
    if window._worker is not None and request.key[0] == window.study_directory:
        return True
    return request.scope.matches(window)
