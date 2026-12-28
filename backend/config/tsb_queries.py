"""theScore Bet GraphQL persisted-query registry.

theScore Bet serves data via **GraphQL persisted queries** (GET): the client
sends only ``operationName`` + ``variables`` + an ``extensions`` blob carrying the
``sha256Hash`` of the server-side query body. Hashes and the app version rotate together
when the web app ships a new build, so they live in one env-overridable home.

Captured + validated live 2026-12-10 (app version ``26.24.0``). See ``docs/betting_odds/thescore-bet.md``.
"""

from __future__ import annotations

import json
import os

TSB_APP_VERSION = os.getenv("TSB_APP_VERSION", "26.24.0")

# Persisted-query version (the ``extensions.persistedQuery.version`` field). Stable at 1.
TSB_PERSISTED_QUERY_VERSION = int(os.getenv("TSB_PERSISTED_QUERY_VERSION", "1"))

# {operationName: sha256Hash}. Each value is also the path segment:
# /graphql/persisted_queries/<sha256Hash>?operationName=<Op>&variables=...&extensions=...
TSB_PERSISTED_QUERIES: dict[str, str] = {
    # Anonymous bootstrap — mints data.startup.anonymousToken (the JWE). No auth header.
    "Startup": "3ea17c8c4eda03d5017eaf29930bb58b75f29a5ca49412b06695f8cc7d233ec8",
    # Competition (league) page → section list (Lines / Home Runs / Futures / …).
    "CompetitionPage": "c6c97a349ed652adc850b5fdca31c903ef9809dc69286c3d8879a66fcaa0cac6",
    # Default Lines section → the games list (StandardEvent ids).
    "CompetitionPageSectionLinesTabNode": (
        "9c9414d5eea35185ba8694c6378f42b498343622cc355093342ab4da42f2ea3e"
    ),
    # Per-event page → that event's sections (pitcher-props / batter-props ids).
    "EventPage": "ea73e76bd4a828b507a14359bc702885cf473358f8a519315f9ad9569f641aa1",
    # Per-event section → drawer stubs (one *(O/U) drawer per stat).
    "EventSection": "8ac31d28c8fd43e02a73beebd64e888bb0390db701907ecbd7b633a1bf00a750",
    "CompetitionDrawerContent": "aec271380820632ed8aa6ef040dc9c32322fe72e7a79bd4d573e572788e0b804",
    # Per-drawer content → the actual OVER/UNDER markets + selections (the O/U leaf).
    "EventDrawerContent": "0f351a688287fbcb437b57d8b6ec26ded758eb18fc889ca04b2595f7aa6960f1",
}


def persisted_query_hash(operation_name: str) -> str:
    """Return the sha256Hash for an operationName, or raise if unregistered."""
    try:
        return TSB_PERSISTED_QUERIES[operation_name]
    except KeyError as exc:
        raise KeyError(
            f"no theScore Bet persisted-query hash registered for {operation_name!r}; "
            "re-capture hashes after an app-version bump and update config/tsb_queries.py"
        ) from exc


def persisted_query_extensions(operation_name: str) -> str:
    """Return the JSON ``extensions`` query-string value for an operationName."""
    extensions = {
        "persistedQuery": {
            "version": TSB_PERSISTED_QUERY_VERSION,
            "sha256Hash": persisted_query_hash(operation_name),
        }
    }
    return json.dumps(extensions, separators=(",", ":"))
