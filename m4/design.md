# Data model and query design

```mermaid
erDiagram
    users ||--o{ posts : authors
    users ||--o{ sessions : authenticates
    users ||--o{ likes : gives
    posts ||--o{ likes : receives
    users ||--o{ friendships : source
    users ||--o{ friendships : destination
```

`users → posts` is one-to-many. `users ↔ posts` is many-to-many through `likes`, whose `(user_id, post_id)` unique constraint prevents duplicate likes. `friendships` is a directed many-to-many self-relation; `(user_id, friend_id)` is unique and self-friendship is prohibited. All relationships have foreign keys. Existing baseline indexes include author ID, post creation time, both friendship directions, both like foreign keys, unique email, and session token/expiration. Exact deployed index definitions are captured with query plans.

M4 adds `(author_id, id DESC)` for author-filtered pagination; this additive migration does not remove existing foreign-key or uniqueness indexes. `create_all` alone cannot migrate indexes on existing tables, so `m4.indexes` explicitly issues `CREATE INDEX IF NOT EXISTS`.

| Endpoint under `/api/scaling` | Business tables | SQL operation | Shape |
|---|---|---|---|
| `/users/{id}` | users | Primary-key lookup | One object |
| `/users?after=0&limit=20` | users | Ordered keyset page | List |
| `/posts/{id}` | posts, users | INNER JOIN author | One object |
| `/posts?before=1001&limit=20` | posts, users | INNER JOIN, ordered keyset page | List |
| `/post-stats/{id}` | posts, users, likes | INNER JOIN author, LEFT JOIN likes, COUNT | One object |
| `/post-stats?before=1001&limit=20` | posts, users, likes | Same joins and grouping, ordered page | List |

The two post-list endpoints also accept `author_id` on their list forms. An optional `before` cursor is exclusive; rows sort by post ID descending. User pages sort by ID ascending and use exclusive `after`. Post IDs in generated data follow publication time.

All APIs require existing bearer authentication. Each request additionally queries `sessions` and `users`; those separate statements are included in HTTP latency but excluded from the one/two/three **business-table** labels. `/health` does not query PostgreSQL. Query builders are shared by the endpoints and the EXPLAIN recorder so recorded SQL matches implementation. The three-table query counts non-null `likes.id`, not `COUNT(*)`, preserving zero-like posts and avoiding duplicate post results.

## Distribution hypotheses

- 20% of users produce approximately 80% of posts.
- The first 20% of posts receive approximately 80% of likes; likes are unique user/post pairs.
- The last 20% of posts deliberately receive no likes; some other posts may also receive none.
- Publication timestamps cover 150 days; bodies have similar sizes to control response-size differences.
- Each user has ten distinct outgoing friendships. This simplified fixed-degree graph demonstrates the self-relation; friendship endpoints are outside the main load matrix.
- No real users, content, or passwords are copied.

Small/medium/large contain 100/1,000/10,000 users, 1,000/10,000/100,000 posts, and 5,000/50,000/500,000 likes respectively. Distribution assumptions are synthetic, not claims about observed campus behavior. The dataset manifest records achieved shares, zero-like counts, maximum popularity, actual row counts, and table-plus-index sizes.

Single-result post workloads sample five high-like posts plus fifteen seeded random posts. List workloads rotate between three positions covering recent zero-like posts and older liked posts. All lists return exactly 20 records. Request selection is deterministic per worker, although the total completed sequence depends on timing. Different APIs have different payload widths; byte sizes are retained to make that confound explicit.

## Supplemental aggregate query

`GET /api/scaling/popular-posts?limit=20` joins posts, users and likes and orders by `COUNT(likes.id) DESC, posts.id DESC`. It ranks the complete dataset, including zero-like posts if necessary, rather than taking a page by indexed post ID. This optional seventh API can support a future aggregation experiment; it was not load-tested in the final reduced submission.
