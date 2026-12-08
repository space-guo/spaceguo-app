"""Run the existing Calendar sync under a cross-runner Firestore lease."""
import datetime
import os
import uuid

import sync_gcal as sync

LEASE_SECONDS = 900
UTC = datetime.timezone.utc


def acquire(ref, owner):
    @sync.firestore.transactional
    def txn(transaction):
        snap = ref.get(transaction=transaction)
        data = snap.to_dict() or {}
        now = datetime.datetime.now(UTC)
        until = data.get("lease_until")
        if until and until > now:
            return False
        transaction.set(ref, {"owner": owner,
                              "lease_until": now + datetime.timedelta(seconds=LEASE_SECONDS)})
        return True
    return txn(sync.db.transaction())


def release(ref, owner):
    @sync.firestore.transactional
    def txn(transaction):
        snap = ref.get(transaction=transaction)
        if (snap.to_dict() or {}).get("owner") == owner:
            transaction.delete(ref)
    txn(sync.db.transaction())


def main():
    if os.environ.get("GCAL_DRY_RUN") == "true":
        sync.main()
        return
    ref = sync.db.collection("_system").document("gcal_sync_lock")
    owner = uuid.uuid4().hex
    if not acquire(ref, owner):
        raise RuntimeError("Calendar sync lease held by another execution")
    try:
        sync.main()
    finally:
        release(ref, owner)


if __name__ == "__main__":
    main()
