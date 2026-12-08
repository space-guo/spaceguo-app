# GUO WORKS Calendar migration (not deployed)

## Safe cutover
- Verify current GitHub schedule and manual dry-run first. Do not turn off the existing schedule before cloud verification.
- Confirm the existing Firebase project, billing, region, service-account identity and Calendar access. Do not create a new service-account key or commit any credentials. Use Secret Manager for the existing compatible credential during migration; later evaluate keyless auth with Calendar-specific identity/scopes.
- Build from the repository root: `docker build -f cloud/gcal/Dockerfile -t IMAGE .`
- Create a Cloud Run Job with 1 task, parallelism 1, timeout 8 minutes, max retries 0, no public endpoint; attach a least-privilege runtime service account and the existing secret as FIREBASE_SA_JSON. Set GCAL_ID to the currently authorized calendar, GCAL_ALLOW_DELETE=false, GCAL_DRY_RUN=true. Execute manually and inspect output; no calendar writes or Firestore status/lock writes in dry-run.
- For real cutover, first disable GitHub scheduled writes and wait for any older job to finish. Set GCAL_DRY_RUN=false in the Cloud Run job and execute once, verify Calendar and _system/gcal_sync. GitHub manual fallback must use the same lock wrapper and must remain disabled for scheduled writes.
- Create an authenticated Cloud Scheduler HTTP job with cron */10 * * * *, Asia/Seoul. Target POST https://run.googleapis.com/v2/projects/PROJECT_ID/locations/REGION/jobs/JOB:run using OAuth and dedicated scheduler service account granted roles/run.invoker on that job. Do not create until cutover is approved and real execution verified.
- Alert if no successful sync for 30 minutes. Scheduler HTTP success does not mean the Cloud Run execution succeeded. Monitor Job result and Firestore heartbeat independently.
- Rollback: pause Scheduler, wait until all running jobs finish, restore GitHub schedule, and verify manually. Never run legacy unprotected sync concurrently with the locked runner.
- The 15-minute Firestore lease assumes a hard 8-minute runtime limit in every writer. Do not extend job timeout past lease. Dry-run bypasses the lease because it does not write. Automatic deletion stays off.
- Cloud usage can incur costs. Verify billing account, quotas, budget alerts, Secret Manager access, and IAM before provisioning.

## Employee and GUO (Dots) boundary
Existing index.html subscribes to all myEvents; documents contain scope and site but no owner UID or project ACL. Existing settings/main contains business and private operational fields. No firestore.rules or firebase.json exists at the repository root. Do not invite staff or publish new rules until the deployed rules have been exported, legacy fields mapped and access tested.

Target:
- members/{uid}: role, active, project assignments, server-managed only. Individual identity, approval and revocation.
- personal schedules owner-only; project schedules shared with assigned staff; company schedules shared with active approved members. Separate company and personal calendar destinations. No automatic export of employee-private events into owner calendar. Do not share credentials.
- Firestore rules enforce access, not front-end visibility. Migrate existing docs with verified owner/visibility, preserve historical events; audit create/update/delete with actor UID and timestamps. Split private finance and access codes from shared project fields. Test deny cases before invitations.
- GUO (Dots): use approved connected project and private reviewable draft receipt. Only explicitly requested schedules, call/meeting summaries; no raw conversations, credentials or unnecessary customer data. Store source, request_key (idempotency), owner UID, project ID and review state. Approved drafts become authorized project records; Calendar export follows visibility. Never auto-publish all chats. Current connector project list empty; project link required. No claim of deployed inbound sync or direct Dots API.
- Two-way Calendar: separate inbound import with external event ID and origin; preserve manual events; conflict queue for concurrent edits; dedupe and no echo loop. Do not silently overwrite GUO WORKS from the owner's personal calendar.
