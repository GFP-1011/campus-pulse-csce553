import json
from m4.load import paths, request, percentile


def test_workload_covers_hot_random_and_list_positions():
    d={'post_ids':[1,7,99], 'user_ids':[1,4], 'counts':{'users':100},'list_before_ids':[101,50,20]}
    assert paths('stats-one',d)==['/api/scaling/post-stats/1','/api/scaling/post-stats/7','/api/scaling/post-stats/99']
    assert paths('user-list',d)==['/api/scaling/users?limit=20&after=0','/api/scaling/users?limit=20&after=50']
    assert all('limit=20' in path for path in paths('stats-list',d))
    assert percentile([100,10,50],50)==50


def test_http_200_with_wrong_shape_is_failure(monkeypatch):
    class Response:
        status=200
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return b'[]'
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**kw:Response())
    result=request('http://localhost/test','fake-token',expected_list=True)
    assert result[1]==200 and result[-1]=='ValueError'
