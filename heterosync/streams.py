"""Own each reader until its cursor is closed, without masking the first failure."""
from contextlib import contextmanager


def _detach_dead_result(cursor,db):
    # PyMySQL 1.x may keep the active flag after _read_bytes has discarded
    # the socket. Both SSCursor and MySQLResult finalizers would drain it.
    # Touch only this dead connection's result, never a live transaction.
    for result in (getattr(cursor,'_result',None),getattr(db,'_result',None)):
        if getattr(result,'connection',None) is db:
            result.unbuffered_active = False
            result.connection = None
    cursor.connection = None


def _close(cursor,mysql):
    if mysql is not None and not mysql.open:
        _detach_dead_result(cursor,mysql)
        return
    try:
        cursor.close()
    except Exception:
        # A disconnect is also possible while draining after cancellation.
        if mysql is not None and not mysql.open:
            _detach_dead_result(cursor,mysql)
        raise


@contextmanager
def reader(cursor,*,mysql=None):
    try:
        yield cursor
    except BaseException as primary:
        try:
            _close(cursor,mysql)
        except Exception:
            primary.add_note('Reader cleanup also failed.')
        raise
    else:
        _close(cursor,mysql)


def mysql_stream(db):
    from pymysql.cursors import SSCursor
    return reader(db.cursor(SSCursor),mysql=db)


def rollback(db):
    # A disconnected MySQL session cannot receive ROLLBACK. Sending it
    # would replace the useful read error with InterfaceError(0, '').
    if getattr(db,'open',True) is not False:
        db.rollback()
