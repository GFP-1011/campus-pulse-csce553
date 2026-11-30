"""Read-only deployment preflight: python -m app.check_db."""
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database import engine


def main() -> int:
    if engine.dialect.name != 'postgresql':
        print('FAIL: deployment requires a PostgreSQL DATABASE_URL; SQLite is configured.')
        return 1
    try:
        with engine.connect() as connection:
            connection.execute(text('SELECT 1'))
    except SQLAlchemyError:
        # Connection exceptions can contain database identifiers or credentials.
        print('FAIL: cannot connect to PostgreSQL. Check the current Supabase Connect URL, '
              'project status, username, password, port, SSL settings and VM network access.')
        return 1
    finally:
        engine.dispose()
    print('OK: PostgreSQL connection succeeded (read-only check).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
