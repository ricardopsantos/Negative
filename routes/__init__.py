# summary: the HTTP routes of Photos, one Flask blueprint per area (PH133); server.py registers them.
from . import assets, auth, dashboard, explore, formats, handshake, library, people, phone, pin, qr, search, sync, timeline, trash, webapp, webhelpers

BLUEPRINTS = (assets.bp, auth.bp, dashboard.bp, explore.bp, formats.bp, handshake.bp, library.bp, people.bp, phone.bp, pin.bp, qr.bp, search.bp, sync.bp, timeline.bp, trash.bp, webapp.bp, webhelpers.bp)
