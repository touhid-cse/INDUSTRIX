# Windows Event Monitoring

INDUSTRIX stores Windows events in the generic `alerts_windowsevent` table. Each row retains endpoint identity and source fields; classification is a separate, versioned interpretation. Metrics remain in their monitoring apps.

## Collection and queue

The Agent uses the five baseline channels and selected IDs in `windows_agent/event_collection_policy.json`: System, Application, Security, Windows Defender Operational, and WindowsUpdateClient Operational. The file is copied into the packaged Agent and may be overridden at `%LOCALAPPDATA%/INDUSTRIX/event_collection_policy.json`. Its version must match the supported policy version. Optional `providers` lists narrow a channel's ID allowlist. Missing, disabled, or inaccessible channels are logged and skipped while other channels continue. It polls every 30 seconds, limits each channel page to 250 events, and uploads batches of 100. SQLite persists queued payloads and channel bookmarks; failed uploads remain queued. Collection is bounded and does not read every Windows log.

## Classification

`classification.py` contains a versioned catalog keyed by channel, provider, and event ID. Unknown events are retained as `Other`/`unclassified`; ambiguous source matches are not guessed. Normalized severity is nullable and only set by an explicit rule. Add rules only after verifying the exact source tuple and meaning.

## Model and APIs

The model preserves the existing channel, provider, ID, text level, message, timestamp, record ID, and filtered EventData fields. It also has optional source metadata/XML and normalized classification fields. `event_signature` is non-unique; event identity remains `(agent, channel, record_id, event_timestamp)`. Upload routes remain available under `/api/windows-events/<agent_id>/windows-events/` and the legacy `/api/alerts/<agent_id>/windows-events/` route.

Older Agent payloads remain accepted because new source fields are optional. Raw XML is disabled by default. Enable it separately on Agent and server with `INDUSTRIX_EVENT_RAW_XML_ENABLED=1`; the Agent's `INDUSTRIX_EVENT_RAW_XML_MAX_LENGTH` sets its byte cap up to 16384. Both sides omit XML that exceeds the cap or contains a sensitive EventData key name. Raw XML details are shown only to superusers; other staff can view its status.

## Dashboard and admin

Staff can browse events at `/windows-events/`, filter and paginate them, and open event details. The overview counts only explicit normalized severity values; null severity is not counted in any severity bucket. Django admin provides classification filters and read-only source details.

## Migration and tests

Review before applying:

```powershell
python manage.py showmigrations agents alerts windows_events
python manage.py sqlmigrate windows_events 0002_windowsevent_category_and_more
python manage.py migrate --plan
```

Run backend checks with `python manage.py check` and `python manage.py test windows_events`. Agent tests should be run on Windows or with mocked Event Log calls. No real Windows endpoint compatibility is implied by unit tests.

No event retention cleanup is configured. Agent rows with Windows Events are protected from deletion; retire endpoints using their existing inactive/disabled state.

## Limitations

The baseline is not complete coverage of all Windows, hardware, vendor, or driver events. Channels can be missing, disabled, or inaccessible. Raw XML is not collected until explicitly enabled. This module does not generate alerts or perform health analysis.
