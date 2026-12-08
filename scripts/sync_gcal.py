# -*- coding: utf-8 -*-
"""
공간구오 앱 일정(myEvents) → 구글 캘린더 단방향 동기화
알림: 전날 20:00 / 당일 07:00 / 시작 1시간 전
"""
import os, json, re, datetime, hashlib
from zoneinfo import ZoneInfo
import firebase_admin
from firebase_admin import credentials, firestore
from google.oauth2 import service_account
from googleapiclient.discovery import build

CAL_ID = os.environ.get('GCAL_ID', 'space.guo24@gmail.com')
TZ = 'Asia/Seoul'
TAG = 'spaceguo'
PAST_DAYS = 30
FUTURE_DAYS = 400

sa = json.loads(os.environ['FIREBASE_SA_JSON'])
firebase_admin.initialize_app(credentials.Certificate(sa))
db = firestore.client()

gcred = service_account.Credentials.from_service_account_info(
    sa, scopes=['https://www.googleapis.com/auth/calendar'])
svc = build('calendar', 'v3', credentials=gcred, cache_discovery=False)


def p_date(s):
    m = re.match(r'(\d{4})\D+(\d{1,2})\D+(\d{1,2})', str(s or ''))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def p_time(s):
    m = re.match(r'(\d{1,2}):(\d{2})', str(s or ''))
    if not m:
        return None
    try:
        return datetime.time(int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def reminders(start_dt, all_day):
    base = start_dt if not all_day else datetime.datetime.combine(
        start_dt.date(), datetime.time(9, 0))
    out = []
    if not all_day:
        out.append(60)
    d7 = datetime.datetime.combine(base.date(), datetime.time(7, 0))
    d20 = datetime.datetime.combine(base.date() - datetime.timedelta(days=1),
                                    datetime.time(20, 0))
    for d in (d7, d20):
        mins = int((base - d).total_seconds() // 60)
        if 0 < mins <= 40320:
            out.append(mins)
    out = sorted(set(out))[:5]
    return [{'method': 'popup', 'minutes': m} for m in out]


def build_body(ev):
    d = p_date(ev.get('date'))
    if not d:
        return None
    t = p_time(ev.get('time'))
    end_d = p_date(ev.get('endDate')) or d

    title = (ev.get('title') or '일정').strip()
    if ev.get('type') == 'todo':
        title = ('✔ ' if ev.get('done') else '☐ ') + title

    body = {
        'summary': title,
        'description': (ev.get('note') or '') + '\n\n— 공간구오 앱에서 자동 동기화',
        'extendedProperties': {'private': {'source': TAG, 'appId': ev['id']}},
    }

    if t:
        start = datetime.datetime.combine(d, t)
        end = start + datetime.timedelta(hours=1)
        body['start'] = {'dateTime': start.isoformat(), 'timeZone': TZ}
        body['end'] = {'dateTime': end.isoformat(), 'timeZone': TZ}
        body['reminders'] = {'useDefault': False,
                             'overrides': reminders(start, False)}
    else:
        start = datetime.datetime.combine(d, datetime.time(0, 0))
        body['start'] = {'date': d.isoformat()}
        body['end'] = {'date': (end_d + datetime.timedelta(days=1)).isoformat()}
        body['reminders'] = {'useDefault': False,
                             'overrides': reminders(start, True)}
    return body


def comparable(body):
    def date_value(key):
        value = body.get(key, {})
        if 'date' in value:
            return value['date']
        dt = datetime.datetime.fromisoformat(value['dateTime'].replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(TZ))
        return dt.astimezone(ZoneInfo(TZ)).isoformat()
    rem = body.get('reminders', {})
    return (body.get('summary', ''), body.get('description', ''),
            date_value('start'), date_value('end'), rem.get('useDefault', False),
            sorted((r['method'], r['minutes']) for r in rem.get('overrides', [])))


def main():
    today = datetime.datetime.now(ZoneInfo(TZ)).date()
    lo = today - datetime.timedelta(days=PAST_DAYS)
    hi = today + datetime.timedelta(days=FUTURE_DAYS)

    events = []
    all_ids = set()
    for doc in db.collection('myEvents').stream():
        all_ids.add(doc.id)
        v = doc.to_dict() or {}
        v['id'] = doc.id
        d = p_date(v.get('date'))
        if d and lo <= d <= hi:
            events.append(v)
    print('앱 일정 %d건 (기간 내)' % len(events))

    existing, token = {}, None
    while True:
        r = svc.events().list(calendarId=CAL_ID,
                              privateExtendedProperty='source=' + TAG,
                              maxResults=250, pageToken=token,
                              showDeleted=False).execute(num_retries=3)
        for it in r.get('items', []):
            aid = it.get('extendedProperties', {}).get('private', {}).get('appId')
            if aid:
                if aid in existing:
                    raise RuntimeError('Duplicate calendar mapping')
                existing[aid] = it
        token = r.get('nextPageToken')
        if not token:
            break
    print('구글 기존 %d건' % len(existing))

    created = updated = deleted = skipped = errors = unchanged = 0
    dry_run = os.environ.get('GCAL_DRY_RUN') == 'true'
    seen = set()

    for ev in events:
        body = build_body(ev)
        if not body:
            skipped += 1
            errors += 1
            continue
        seen.add(ev['id'])
        cur = existing.get(ev['id'])
        try:
            if cur:
                if comparable(cur) == comparable(body):
                    unchanged += 1
                    continue
                if not dry_run:
                    svc.events().patch(calendarId=CAL_ID, eventId=cur['id'],
                                       body=body).execute(num_retries=3)
                updated += 1
            else:
                body['id'] = hashlib.sha256((TAG + ':' + ev['id']).encode()).hexdigest()
                if not dry_run:
                    svc.events().insert(calendarId=CAL_ID, body=body).execute()
                created += 1
        except Exception as e:
            print('SYNC_ERROR:', type(e).__name__)
            skipped += 1
            errors += 1

    candidates = [it for aid, it in existing.items() if aid not in all_ids]
    # Preserve history and protect against accidental bulk deletion.
    if os.environ.get('GCAL_ALLOW_DELETE') == 'true' and not errors:
        if not all_ids or len(candidates) > 5:
            if candidates:
                raise RuntimeError('Deletion safety limit')
        else:
            for it in candidates:
                try:
                    if not dry_run:
                        svc.events().delete(calendarId=CAL_ID, eventId=it['id']).execute(num_retries=3)
                    deleted += 1
                except Exception as e:
                    print('DELETE_ERROR:', type(e).__name__)
                    errors += 1

    print(json.dumps(dict(created=created, updated=updated, deleted=deleted,
                          skipped=skipped, unchanged=unchanged, errors=errors,
                          pending_delete=len(candidates)-deleted, dry_run=dry_run)))
    if errors:
        raise RuntimeError('Calendar sync incomplete')
    if not dry_run:
        db.collection('_system').document('gcal_sync').set({
            'last_success_at': firestore.SERVER_TIMESTAMP,
            'created': created, 'updated': updated, 'unchanged': unchanged,
            'deleted': deleted, 'pending_delete': len(candidates)-deleted
        }, merge=True)


if __name__ == '__main__':
    main()
