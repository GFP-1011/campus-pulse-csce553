from sqlalchemy import select
from app.m4_api import post_query
from app.models import Post, User, Like


def test_scaling_shapes_and_join_counts(client, alice):
    data, headers = alice
    first = client.post('/api/messages',headers=headers,json={'body':'First'}).json()['id']
    second = client.post('/api/messages',headers=headers,json={'body':'Second'}).json()['id']
    client.post(f'/api/messages/{first}/like',headers=headers)
    bob = client.post('/api/auth/register',json={'email':'bob@example.com','display_name':'Bob','password':'test-pass-123'}).json()
    client.post(f'/api/messages/{first}/like',headers={'Authorization':f"Bearer {bob['access_token']}"})
    client.post(f'/api/messages/{first}/like',headers=headers)
    assert client.get(f'/api/scaling/users/{data["user"]["id"]}',headers=headers).json()['display_name']=='Alice'
    assert 'password_hash' not in client.get('/api/scaling/users',headers=headers).text
    assert client.get('/api/scaling/users?limit=1',headers=headers).json()[0]['id']==data['user']['id']
    rows=client.get('/api/scaling/post-stats',headers=headers).json()
    assert [(r['id'],r['like_count']) for r in rows]==[(second,0),(first,2)]
    assert client.get(f'/api/scaling/post-stats/{first}',headers=headers).json()['like_count']==2
    assert client.get(f'/api/scaling/posts/{first}',headers=headers).json()['author_name']=='Alice'
    assert len(client.get(f'/api/scaling/posts?before={second}&limit=1',headers=headers).json())==1
    assert client.get(f'/api/scaling/post-stats?author_id={bob["user"]["id"]}',headers=headers).json()==[]
    for path in ['users','posts','post-stats']:
        assert client.get(f'/api/scaling/{path}/999999',headers=headers).status_code==404
        assert client.get(f'/api/scaling/{path}').status_code==401
        assert client.get(f'/api/scaling/{path}?limit=101',headers=headers).status_code==422


def test_explicit_join_sql():
    sql=str(post_query(stats=True)).lower()
    assert 'join users' in sql and 'left outer join likes' in sql
    assert 'count(likes.id)' in sql


def test_popular_posts_rank_by_likes_and_keep_zero_like_posts(client, alice):
    _, headers=alice
    older=client.post('/api/messages',headers=headers,json={'body':'Popular'}).json()['id']
    newer=client.post('/api/messages',headers=headers,json={'body':'New but unliked'}).json()['id']
    client.post(f'/api/messages/{older}/like',headers=headers)
    rows=client.get('/api/scaling/popular-posts',headers=headers).json()
    assert [(r['id'],r['like_count']) for r in rows]==[(older,1),(newer,0)]
    assert len(client.get('/api/scaling/popular-posts?limit=1',headers=headers).json())==1
