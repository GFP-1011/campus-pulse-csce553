#!/usr/bin/env python3
"""Exercise a classroom deployment using a new fake account; never print tokens."""
import argparse
import json
import os
from pathlib import Path
import secrets
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--state', type=Path, required=True,
                        help='Private local state file outside the repository')
    parser.add_argument('--verify-after-reboot', action='store_true')
    args = parser.parse_args()
    token = None

    def request(path, method='GET', payload=None, expected=200):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = f'Bearer {token}'
        req = Request(args.base.rstrip('/') + path,
                      data=None if payload is None else json.dumps(payload).encode(),
                      headers=headers, method=method)
        try:
            with urlopen(req, timeout=30) as response:
                status, body = response.status, response.read()
        except HTTPError as error:
            status, body = error.code, error.read()
        assert status == expected, f'{method} {path}: expected {expected}, got {status}'
        print(f'PASS {method} {path}: {status}')
        return json.loads(body) if body else None

    request('/health')
    request('/ready')
    if args.verify_after_reboot:
        state = json.loads(args.state.read_text())
        token = state['token']
        posts = request('/api/messages')
        post = next(p for p in posts if p['id'] == state['post_id'])
        assert post['body'] == state['body'] and post['liked_by_me']
        print('PASS post, edit, like and session persisted after reboot')
        request('/api/auth/logout', 'POST')
        request('/api/messages', expected=401)
        args.state.unlink()
        return

    assert not args.state.exists(), 'State file already exists; do not overwrite'
    suffix = secrets.token_hex(6)
    credentials = {'email': f'lab3-{suffix}@example.com',
                   'password': secrets.token_urlsafe(24)}
    registration = request('/api/auth/register', 'POST',
                           dict(credentials, display_name='Lab3 deployment check'), 201)
    token = registration['access_token']
    request('/api/auth/logout', 'POST')
    token = None
    token = request('/api/auth/login', 'POST', credentials)['access_token']
    request('/api/messages')
    post = request('/api/messages', 'POST',
                   {'body': f'[Lab3 automated deployment check {suffix}]'}, 201)
    body = f'[Lab3 automated deployment check {suffix}: edited]'
    edited = request(f"/api/messages/{post['id']}", 'PATCH', {'body': body})
    assert edited['body'] == body
    liked = request(f"/api/messages/{post['id']}/like", 'POST')
    again = request(f"/api/messages/{post['id']}/like", 'POST')
    assert liked['liked_by_me'] and again['like_count'] == liked['like_count']
    with os.fdopen(os.open(args.state, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
        json.dump({'token': token, 'post_id': post['id'], 'body': body}, f)
    print('PASS deployment business flow; private state saved for reboot verification')


if __name__ == '__main__':
    main()
