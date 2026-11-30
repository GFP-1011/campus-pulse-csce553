from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.main import app


@pytest.mark.parametrize('blank', [' ', '\t\n', '\u3000'])
def test_blank_input_rejected(client, alice, blank):
    _, headers = alice
    assert client.post('/api/auth/register', json={
        'email': 'blank@example.com', 'password': 'test-pass-123',
        'display_name': blank,
    }).status_code == 422
    assert client.post('/api/messages', headers=headers, json={'body': blank}).status_code == 422
    post = client.post('/api/messages', headers=headers, json={'body': ' valid '}).json()
    assert post['body'] == 'valid'
    assert client.patch(f"/api/messages/{post['id']}", headers=headers, json={'body': blank}).status_code == 422
    assert client.get('/api/messages', headers=headers).json()[0]['body'] == 'valid'


def test_readiness_reports_database_failure(client, monkeypatch):
    assert client.get('/ready').json() == {'status': 'ok', 'database': 'ok'}

    def unavailable(*args, **kwargs):
        raise OperationalError('SELECT 1', {}, Exception('private connection details'))

    monkeypatch.setattr(Session, 'execute', unavailable)
    response = client.get('/ready')
    assert response.status_code == 503
    assert response.json() == {'detail': 'Database unavailable'}
    assert client.get('/health').status_code == 200


@pytest.mark.parametrize('operation', ['register', 'like'])
def test_concurrent_duplicate_requests(tmp_path, monkeypatch, operation):
    # Separate connections to a file DB are essential for real commit conflicts.
    engine = create_engine(f'sqlite:///{tmp_path}/race.db', connect_args={'check_same_thread': False})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr('app.main.engine', engine)

    def get_test_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = get_test_db
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            payload = {'email': 'race@example.com', 'password': 'test-pass-123', 'display_name': 'Race'}
            if operation == 'like':
                token = client.post('/api/auth/register', json=payload).json()['access_token']
                headers = {'Authorization': f'Bearer {token}'}
                post_id = client.post('/api/messages', headers=headers, json={'body': 'Race'}).json()['id']
            barrier = Barrier(2)
            original_scalar = Session.scalar
            table = 'users' if operation == 'register' else 'likes'

            def synchronized_scalar(self, statement, *args, **kwargs):
                value = original_scalar(self, statement, *args, **kwargs)
                if f'FROM {table}' in str(statement) and not self.info.get('synchronized'):
                    self.info['synchronized'] = True
                    barrier.wait(timeout=10)
                return value

            monkeypatch.setattr(Session, 'scalar', synchronized_scalar)

            def send(_):
                if operation == 'register':
                    return client.post('/api/auth/register', json=payload)
                return client.post(f'/api/messages/{post_id}/like', headers=headers)

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(send, range(2)))
            assert sorted(r.status_code for r in responses) == ([201, 409] if operation == 'register' else [200, 200])
            if operation == 'like':
                assert all(r.json()['like_count'] == 1 and r.json()['liked_by_me'] for r in responses)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
