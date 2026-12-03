"""Durable satisfaction schedules, feedback and a leased notification outbox."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import math
import sqlite3
from uuid import UUID, uuid4

from homenest.data import storage


CATEGORIES = {'', 'general', 'interface', 'agent', 'data', 'performance', 'other'}
STATUSES = {'new', 'reviewed'}
FIRST_PROMPT_AFTER_SECONDS = 180
HEARTBEAT_INTERVAL_SECONDS = 15
MAX_HEARTBEAT_CREDIT_SECONDS = 30
MAX_ACTIVE_HEARTBEAT_GAP_SECONDS = 45
PROMPT_POLICY_VERSION = 2
REPEAT_PROMPT_DAYS = 30
SNOOZE_DAYS = 1
SUBMISSION_COOLDOWN_HOURS = 24
NOTIFICATION_LEASE = timedelta(minutes=10)
MAX_NOTIFICATION_ATTEMPTS = 5


class FeedbackConflictError(ValueError):
    """A request ID changed meaning, or a recent submission is still cooling down."""


def _moment(now=None):
    moment = now or datetime.now(timezone.utc)
    if not isinstance(moment, datetime) or moment.tzinfo is None:
        raise ValueError('Thời gian phản hồi phải có múi giờ.')
    return moment.astimezone(timezone.utc)


def _iso(moment):
    return moment.isoformat(timespec='microseconds')


def _time(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc) if value else None


def _actor(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512 or any(ord(c) < 32 for c in value):
        raise ValueError('Định danh người gửi phản hồi chưa hợp lệ.')
    return value.strip()


def _uuid(value):
    try:
        parsed = UUID(str(value))
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError('Mã yêu cầu phản hồi chưa hợp lệ.') from error
    if str(parsed) != str(value).lower():
        raise ValueError('Mã yêu cầu phản hồi chưa hợp lệ.')
    return str(parsed)


def database_path():
    return storage.DATA_FILE.with_name('feedback.sqlite3')


@contextmanager
def _connection():
    connection = None
    try:
        path = database_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        connection.executescript('''
            CREATE TABLE IF NOT EXISTS feedback_schedule (
                actor TEXT PRIMARY KEY,
                first_seen_at TEXT NOT NULL,
                next_due_at TEXT NOT NULL,
                last_submitted_at TEXT,
                snoozed_until TEXT,
                active_usage_seconds REAL NOT NULL DEFAULT 0,
                last_activity_at TEXT,
                prompt_policy_version INTEGER NOT NULL DEFAULT 2
            );
            CREATE TABLE IF NOT EXISTS feedback (
                id TEXT PRIMARY KEY,
                actor TEXT NOT NULL,
                request_id TEXT NOT NULL,
                rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
                category TEXT NOT NULL,
                comment TEXT NOT NULL,
                search_text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new', 'reviewed')),
                reviewed_at TEXT,
                reviewed_by TEXT,
                notification_state TEXT NOT NULL DEFAULT 'pending'
                    CHECK(notification_state IN ('pending','sending','sent','failed','disabled')),
                notification_attempts INTEGER NOT NULL DEFAULT 0,
                last_notification_error TEXT NOT NULL DEFAULT '',
                notification_updated_at TEXT,
                notification_claim_token TEXT,
                UNIQUE(actor, request_id),
                FOREIGN KEY(actor) REFERENCES feedback_schedule(actor)
            );
            CREATE INDEX IF NOT EXISTS feedback_created ON feedback(created_at DESC);
            CREATE INDEX IF NOT EXISTS feedback_status_rating ON feedback(status,rating);
            CREATE TABLE IF NOT EXISTS feedback_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                feedback_id TEXT NOT NULL REFERENCES feedback(id),
                actor TEXT NOT NULL,
                from_status TEXT NOT NULL,
                to_status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        ''')
        required = {'active_usage_seconds', 'last_activity_at', 'prompt_policy_version'}
        columns = {row['name'] for row in connection.execute('PRAGMA table_info(feedback_schedule)')}
        if not required.issubset(columns):
            # Recheck under the write lock if two clients first open an old DB.
            connection.execute('BEGIN IMMEDIATE')
            columns = {row['name'] for row in connection.execute('PRAGMA table_info(feedback_schedule)')}
            for name, definition in (
                ('active_usage_seconds', 'REAL NOT NULL DEFAULT 0'),
                ('last_activity_at', 'TEXT'),
                ('prompt_policy_version', 'INTEGER NOT NULL DEFAULT 1'),
            ):
                if name not in columns:
                    connection.execute(f'ALTER TABLE feedback_schedule ADD COLUMN {name} {definition}')
            connection.commit()
        yield connection
        connection.commit()
    except (sqlite3.Error, OSError) as error:
        if connection is not None:
            connection.rollback()
        raise storage.DataStoreError('Chưa truy cập được phản hồi. Vui lòng thử lại.') from error
    except BaseException:
        if connection is not None:
            connection.rollback()
        raise
    finally:
        if connection is not None:
            connection.close()


def _schedule(connection, actor, moment, first_seen_at=None):
    first = moment
    if first_seen_at is not None:
        try:
            supplied = datetime.fromisoformat(first_seen_at) if isinstance(first_seen_at, str) else first_seen_at
            first = min(moment, _moment(supplied))
        except (ValueError, TypeError):
            first = moment
    connection.execute('''INSERT OR IGNORE INTO feedback_schedule
        (actor,first_seen_at,next_due_at) VALUES (?,?,?)''',
        (actor, _iso(first), _iso(moment + timedelta(seconds=FIRST_PROMPT_AFTER_SECONDS))))
    row = connection.execute('SELECT * FROM feedback_schedule WHERE actor=?', (actor,)).fetchone()
    if row['prompt_policy_version'] < PROMPT_POLICY_VERSION:
        # Keep submissions, repeat deadlines and any existing deferral intact.
        # Registration age is not evidence of actual use of the application.
        connection.execute('''UPDATE feedback_schedule SET active_usage_seconds=0,
            last_activity_at=NULL,prompt_policy_version=? WHERE actor=?''', (PROMPT_POLICY_VERSION, actor))
        row = connection.execute('SELECT * FROM feedback_schedule WHERE actor=?', (actor,)).fetchone()
    return row


def _status(row, moment):
    usage = min(FIRST_PROMPT_AFTER_SECONDS, max(0, float(row['active_usage_seconds'])))
    remaining = max(0, FIRST_PROMPT_AFTER_SECONDS - usage)
    # The first deadline estimates remaining active time. A calendar deadline
    # alone never makes an account that has not used the app eligible.
    due_at = (_time(row['next_due_at']) if row['last_submitted_at'] else
              moment + timedelta(seconds=remaining))
    if row['snoozed_until']:
        due_at = max(due_at, _time(row['snoozed_until']))
    cooldown = (_time(row['last_submitted_at']) + timedelta(hours=SUBMISSION_COOLDOWN_HOURS)
                if row['last_submitted_at'] else None)
    return {'first_seen_at': row['first_seen_at'], 'next_due_at': _iso(due_at),
            'last_submitted_at': row['last_submitted_at'], 'snoozed_until': row['snoozed_until'],
            'due': remaining <= 0 and moment >= due_at and (cooldown is None or moment >= cooldown),
            'can_submit': cooldown is None or moment >= cooldown,
            'next_submission_at': _iso(cooldown) if cooldown else None,
            'first_prompt_after_seconds': FIRST_PROMPT_AFTER_SECONDS,
            'active_usage_seconds': usage, 'remaining_usage_seconds': remaining,
            'heartbeat_interval_seconds': HEARTBEAT_INTERVAL_SECONDS,
            'repeat_prompt_days': REPEAT_PROMPT_DAYS,
            'snooze_days': SNOOZE_DAYS}


def get_feedback_status(actor, *, now=None, first_seen_at=None):
    actor, moment = _actor(actor), _moment(now)
    with _connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        return _status(_schedule(connection, actor, moment, first_seen_at), moment)


def heartbeat_feedback(actor, *, now=None):
    """Credit bounded server-observed foreground heartbeats once per account.

    Clients supply no duration or identity. Concurrent tabs share the previous
    server timestamp, so their overlapping intervals do not add extra usage.
    Callers should send a heartbeat only while their app is visible and active.
    """
    actor, moment = _actor(actor), _moment(now)
    with _connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        row = _schedule(connection, actor, moment)
        last = _time(row['last_activity_at'])
        elapsed = (moment - last).total_seconds() if last is not None else 0
        credit = min(elapsed, MAX_HEARTBEAT_CREDIT_SECONDS) if 0 < elapsed <= MAX_ACTIVE_HEARTBEAT_GAP_SECONDS else 0
        if last is None or moment > last:
            connection.execute('''UPDATE feedback_schedule SET active_usage_seconds=MIN(?,active_usage_seconds+?),
                last_activity_at=? WHERE actor=?''',
                (FIRST_PROMPT_AFTER_SECONDS, credit, _iso(moment), actor))
        row = connection.execute('SELECT * FROM feedback_schedule WHERE actor=?', (actor,)).fetchone()
        return _status(row, moment)


def _record(row, *, include_claim=False):
    result = dict(row)
    result.pop('search_text', None)
    result.pop('request_id', None)
    if not include_claim:
        result.pop('notification_claim_token', None)
    return result


def get_feedback(identifier):
    identifier = _uuid(identifier)
    with _connection() as connection:
        row = connection.execute('SELECT * FROM feedback WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise LookupError('Không tìm thấy phản hồi này.')
        return _record(row)


def submit_feedback(actor, *, request_id, rating, category='', comment='', now=None):
    actor, request_id, moment = _actor(actor), _uuid(request_id), _moment(now)
    if (type(rating) is not int or not 1 <= rating <= 5 or not isinstance(category, str)
            or category not in CATEGORIES or not isinstance(comment, str) or len(comment) > 2000
            or '\x00' in comment):
        raise ValueError('Điểm đánh giá, chủ đề hoặc nội dung phản hồi chưa hợp lệ.')
    comment = comment.strip()
    with _connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        schedule = _schedule(connection, actor, moment)
        previous = connection.execute('SELECT * FROM feedback WHERE actor=? AND request_id=?',
                                      (actor, request_id)).fetchone()
        if previous:
            if (previous['rating'], previous['category'], previous['comment']) != (rating, category, comment):
                raise FeedbackConflictError('Mã yêu cầu đã được sử dụng cho một phản hồi khác.')
            return {'feedback': _record(previous), 'created': False, 'status': _status(schedule, moment)}
        if not _status(schedule, moment)['can_submit']:
            raise FeedbackConflictError('Bạn đã gửi đánh giá gần đây. Vui lòng chờ 24 giờ trước khi gửi thêm.')
        identifier = str(uuid4())
        connection.execute('''INSERT INTO feedback
            (id,actor,request_id,rating,category,comment,search_text,created_at,notification_updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)''',
            (identifier, actor, request_id, rating, category, comment,
             f'{actor} {category} {comment}'.casefold(), _iso(moment), _iso(moment)))
        connection.execute('''UPDATE feedback_schedule SET last_submitted_at=?,next_due_at=?,
            snoozed_until=NULL,active_usage_seconds=0,last_activity_at=NULL WHERE actor=?''',
            (_iso(moment), _iso(moment + timedelta(days=REPEAT_PROMPT_DAYS)), actor))
        schedule = connection.execute('SELECT * FROM feedback_schedule WHERE actor=?', (actor,)).fetchone()
        item = connection.execute('SELECT * FROM feedback WHERE id=?', (identifier,)).fetchone()
        return {'feedback': _record(item), 'created': True, 'status': _status(schedule, moment)}


def snooze_feedback(actor, *, now=None):
    actor, moment = _actor(actor), _moment(now)
    with _connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        schedule = _schedule(connection, actor, moment)
        due = _status(schedule, moment)['due']
        if due:
            connection.execute('UPDATE feedback_schedule SET snoozed_until=? WHERE actor=?',
                               (_iso(moment + timedelta(days=SNOOZE_DAYS)), actor))
            schedule = connection.execute('SELECT * FROM feedback_schedule WHERE actor=?', (actor,)).fetchone()
        return {**_status(schedule, moment), 'snoozed': due}


def list_feedback(*, page=1, page_size=20, rating=None, status=None, query=''):
    if (type(page) is not int or not 1 <= page <= 1_000_000 or type(page_size) is not int
            or not 1 <= page_size <= 100 or rating is not None and (type(rating) is not int or not 1 <= rating <= 5)
            or status is not None and status not in STATUSES or not isinstance(query, str) or len(query) > 200):
        raise ValueError('Bộ lọc phản hồi chưa hợp lệ.')
    clauses, values = [], []
    if rating is not None:
        clauses.append('rating=?')
        values.append(rating)
    if status is not None:
        clauses.append('status=?')
        values.append(status)
    if query.strip():
        clauses.append("search_text LIKE ? ESCAPE '\\'")
        query = query.strip().casefold().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        values.append('%' + query + '%')
    where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
    with _connection() as connection:
        connection.execute('BEGIN')
        total = connection.execute('SELECT COUNT(*) FROM feedback' + where, values).fetchone()[0]
        items = connection.execute('SELECT * FROM feedback' + where + ' ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?',
                                   [*values, page_size, (page - 1) * page_size]).fetchall()
        summary = connection.execute('''SELECT COUNT(*) AS total,AVG(rating) AS average_rating,
            COALESCE(SUM(status='new'),0) AS new_count,COALESCE(SUM(rating<=2),0) AS low_rating_count
            FROM feedback''').fetchone()
        histogram = {str(rating): 0 for rating in range(1, 6)}
        histogram.update({str(row[0]): row[1] for row in connection.execute('SELECT rating,COUNT(*) FROM feedback GROUP BY rating')})
        return {'items': [_record(item) for item in items], 'total': total, 'page': page,
                'page_size': page_size, 'pages': max(1, math.ceil(total / page_size)),
                'metrics': dict(summary), 'histogram': histogram}


def update_feedback_status(identifier, *, status, actor, now=None):
    identifier, actor, moment = _uuid(identifier), _actor(actor), _moment(now)
    if status not in STATUSES:
        raise ValueError('Trạng thái phản hồi chưa hợp lệ.')
    with _connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute('SELECT * FROM feedback WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise LookupError('Không tìm thấy phản hồi này.')
        if row['status'] != status:
            connection.execute('UPDATE feedback SET status=?,reviewed_at=?,reviewed_by=? WHERE id=?',
                               (status, _iso(moment) if status == 'reviewed' else None,
                                actor if status == 'reviewed' else None, identifier))
            connection.execute('''INSERT INTO feedback_audit
                (feedback_id,actor,from_status,to_status,created_at) VALUES (?,?,?,?,?)''',
                (identifier, actor, row['status'], status, _iso(moment)))
        return _record(connection.execute('SELECT * FROM feedback WHERE id=?', (identifier,)).fetchone())


def claim_feedback_notification(identifier, *, now=None):
    identifier, moment = _uuid(identifier), _moment(now)
    with _connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute('SELECT * FROM feedback WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise LookupError('Không tìm thấy phản hồi này.')
        if row['notification_state'] == 'sent' or row['notification_attempts'] >= MAX_NOTIFICATION_ATTEMPTS:
            return None
        if (row['notification_state'] == 'sending' and row['notification_updated_at']
                and moment < _time(row['notification_updated_at']) + NOTIFICATION_LEASE):
            return None
        token = str(uuid4())
        connection.execute('''UPDATE feedback SET notification_state='sending',notification_attempts=notification_attempts+1,
            notification_claim_token=?,notification_updated_at=?,last_notification_error='' WHERE id=?''',
            (token, _iso(moment), identifier))
        return _record(connection.execute('SELECT * FROM feedback WHERE id=?', (identifier,)).fetchone(), include_claim=True)


def complete_feedback_notification(identifier, *, state, claim_token, error='', now=None):
    identifier, moment = _uuid(identifier), _moment(now)
    if state not in {'sent', 'failed', 'disabled'} or not isinstance(error, str):
        raise ValueError('Trạng thái thông báo chưa hợp lệ.')
    claim_token = _uuid(claim_token)
    error = ''.join(c for c in error if ord(c) >= 32)[:500] if state == 'failed' else ''
    with _connection() as connection:
        connection.execute('BEGIN IMMEDIATE')
        updated = connection.execute('''UPDATE feedback SET notification_state=?,last_notification_error=?,
            notification_updated_at=?,notification_claim_token=NULL,
            notification_attempts=notification_attempts-?
            WHERE id=? AND notification_state='sending' AND notification_claim_token=?''',
            (state, error, _iso(moment), 1 if state == 'disabled' else 0, identifier, claim_token))
        return updated.rowcount == 1


def list_pending_notifications(*, limit=20, now=None):
    moment = _moment(now)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Số thông báo cần xử lý chưa hợp lệ.')
    with _connection() as connection:
        rows = connection.execute('''SELECT * FROM feedback
            WHERE notification_attempts<? AND (notification_state IN ('pending','failed')
                OR (notification_state='sending' AND notification_updated_at<=?))
            ORDER BY created_at ASC,id ASC LIMIT ?''',
            (MAX_NOTIFICATION_ATTEMPTS, _iso(moment - NOTIFICATION_LEASE), limit)).fetchall()
        return [_record(row) for row in rows]
