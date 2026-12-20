# 0007 · Enforce scheduling and stock invariants in PostgreSQL, not only in code

**Context.** Two managers can book the same technician at the same time, and two technicians can reserve the
last unit of a part at the same time. A check-then-write in application code races.

**Decision.**
- **No double booking.** `maintenance_schedule` has a GiST exclusion constraint
  `(technician_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&)` over active bookings. An overlap fails
  in the database and is mapped to `409 SCHEDULE_CONFLICT`. Back-to-back slots are allowed (half-open ranges).
- **No oversell.** `spare_parts` has `CHECK (quantity_reserved <= quantity_on_hand)` and non-negative checks.
  Reservations lock the part row (`SELECT … FOR UPDATE`), check availability, update stock and append to the
  `spare_part_transactions` ledger in one transaction.
- **No lost updates.** Versioned rows (equipment, work orders) use optimistic locking: a mismatch returns
  `409 STALE_VERSION`.
- **Audit integrity.** `audit_logs` is append-only, enforced by a trigger.

**Consequences.**
- Invariants hold even for writes that bypass the API.
- Tested in `backend/tests/integration/test_database.py`: six concurrent reservations of the full available
  stock yield exactly one success and five `409`s, and stock never goes negative.
- Tested in `backend/tests/integration/test_api.py`: overlapping and back-to-back bookings.
