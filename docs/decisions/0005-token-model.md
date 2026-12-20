# 0005 · Memory-held access token, rotating HttpOnly refresh cookie with reuse detection

**Context.** The SPA needs sessions that survive reloads without putting a long-lived credential where scripts
can read it.

**Decision.**
- **Access token:** a JWT (HS256, 15 min, issuer and audience checked), kept in memory only.
- **Refresh token:**
  - an opaque random value; only its SHA-256 hash is stored;
  - sent as an HttpOnly, SameSite cookie scoped to `/api/v1/auth`;
  - rotated on every use.
- **CSRF:** refresh and logout require an `X-CSRF-Token` header matching the session (double submit). The CSRF
  value is not a credential; it lives in `localStorage` so new tabs can refresh.
- **Reuse detection:** presenting an already-rotated refresh token revokes the whole token family
  (`401 REFRESH_REUSED`). That catches a stolen cookie the next time either party uses it.
- **Concurrent tabs:** browser tabs serialize refreshes with the Web Locks API, so two tabs never trip reuse
  detection on each other.
- **Logout** revokes the family.
- **Rate limits** (Redis fixed windows) cover login per IP and per email, refresh, writes, predictions,
  ingestion and reports.

**Consequences.**
- XSS cannot read a refresh token.
- Access tokens carry their family id, and every request checks that the family is still live. Logging out
  or reuse detection therefore cuts off outstanding access tokens immediately, not after 15 minutes.
- Tested in `backend/tests/unit/test_tokens.py`, `backend/tests/integration/test_api.py` and
  `frontend/src/api/client.test.ts`.
- Production cross-site hosting needs `COOKIE_SECURE=true` and `COOKIE_SAMESITE=none`.
