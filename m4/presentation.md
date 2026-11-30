# Campus Pulse — Project Experience

## Slide 1 — What We Built

- Our project is called **Campus Pulse**.
- It is a small social media website designed for a campus community.
- The goal is to give students a simple place to connect and share updates.
- Users can create an account, log in, find friends, write and edit posts, read the feed, and like posts.
- The website uses FastAPI for the backend and PostgreSQL for the database.
- We deployed the application on Render and AWS EC2.

**What to say:**

Hello everyone. Our project is called Campus Pulse. We designed it as a small social media website for a campus community. The main idea is to give students a simple place to connect with other students and share short updates. A user can create an account, log in, search for other users, add friends, write and edit posts, read the message feed, and like posts. We started with a simple local application and later deployed it on Render and AWS EC2. This helped us experience both software development and cloud deployment.

---

## Slide 2 — How the Website Works

- The frontend uses HTML, CSS, and JavaScript.
- FastAPI provides the web server and JSON APIs.
- SQLAlchemy connects Python code to PostgreSQL.
- PostgreSQL stores all persistent application data.
- The same APIs can be used by the browser or an external client.

**What to say:**

The website has three main layers. The frontend uses HTML, CSS, and JavaScript to show the pages and send HTTP requests. FastAPI is the backend. It checks the request, validates the user, and applies the business rules. SQLAlchemy translates the Python database operations into SQL. PostgreSQL stores all data that must remain after the application restarts. The browser and external tools use the same JSON APIs, so we only need one backend interface.

---

## Slide 3 — Main User Experience

- A new user registers with an email, display name, and password.
- After login, the user receives a temporary access token.
- The user can search for people and add friends.
- The user can publish and edit a message.
- The feed shows posts, authors, like counts, and whether the current user liked each post.

**What to say:**

The main user flow begins with registration or login. After a successful login, the application returns a temporary access token. The browser sends this token with protected requests. A user can then search for other people, add friends, publish a message, edit their own message, and like a post. The feed combines information from several database tables. It shows the post text, the author's name, the number of likes, and whether the current user already liked the post.

---

## Slide 4 — Database Tables

| Table | Purpose |
|---|---|
| `users` | `id`, `email`, `display_name`, `password_hash`, `created_at` |
| `posts` | `id`, `author_id`, `body`, `created_at`, `updated_at` |
| `likes` | `id`, `user_id`, `post_id`, `created_at` |
| `friendships` | `id`, `user_id`, `friend_id`, `created_at` |
| `sessions` | `id`, `user_id`, `token_hash`, `expires_at`, `created_at` |

**What to say:**

We organized the application data into five tables. Every table has an ID as its primary key. The users table stores account information. The posts table stores the message body and the author ID. The likes table records one user and one post for each like. The friendships table records one user connecting to another user. The sessions table stores login sessions and their expiration times. For security, we store password hashes and token hashes instead of the original passwords and access tokens.

---

## Slide 5 — Table Relationships

```text
users 1 ───── many posts

users many ── likes ── many posts

users many ── friendships ── many users

users 1 ───── many sessions
```

- `posts.author_id` connects a post to its author.
- `likes.user_id` and `likes.post_id` connect users and posts.
- `friendships.user_id` and `friendships.friend_id` both connect to users.
- `sessions.user_id` connects a login session to its user.
- A unique rule prevents the same user from liking the same post twice.
- Indexes help PostgreSQL find related rows faster.

**What to say:**

One user can write many posts, so users and posts have a one-to-many relationship. Users can like many posts, and one post can be liked by many users. We use the likes table to represent this many-to-many relationship. Friendships create another many-to-many relationship between users. One user can also have multiple login sessions. Foreign keys ensure that a post, like, friendship, or session cannot point to a user that does not exist.

---

## Slide 6 — Database Rules and Indexes

- User email addresses must be unique.
- A user cannot like the same post twice.
- A user cannot add the same friend twice or add themselves.
- Foreign keys use cascade deletion to avoid broken related records.
- Indexes cover email, foreign keys, token hashes, expiration time, and post time.
- A combined `(author_id, id)` index supports author-based post pages.

**What to say:**

The database is responsible for protecting data quality, not only storing data. Email addresses are unique. The combination of user ID and post ID is unique in the likes table, so duplicate likes are impossible. Friendship rules prevent duplicate connections and self-friendships. Foreign keys use cascade deletion, so related sessions, posts, likes, and friendships do not become broken records after a user or post is removed. We also added indexes to the columns used for searches, relationships, authentication, and post ordering.

---

## Slide 7 — Database Queries

- One-table query: read users.
- Two-table query: join posts with their authors.
- Three-table query: join posts, authors, and likes.
- Detail APIs return one object.
- List APIs return a page of objects.
- Keyset pagination limits each list to a small number of rows.

**What to say:**

We created several types of database queries. A user query reads one table. A post query joins the posts and users tables to include the author's name. A post statistics query also joins the likes table and counts the likes for each post. For every query type, we have an API that returns one result and another API that returns a list. The list APIs use keyset pagination and a limit, so the database does not return every row at the same time.

---

## Slide 8 — Database Scaling Work

- We created APIs that query one, two, and three business tables.
- Some APIs return one object, and others return a list.
- We automatically generated small, medium, and large datasets.
- The largest dataset contains:
  - 20,000 users
  - 200,000 posts
  - 1,000,000 likes
  - 200,000 friendships
- The generated data follows an 80/20 pattern for active users and popular posts.

**What to say:**

For the database scaling assignment, we added different query types. A user query reads one table. A post query joins posts and users. A post statistics query joins posts, users, and likes. We also created an automatic data generator. The largest dataset has twenty thousand users, two hundred thousand posts, one million likes, and two hundred thousand friendships. This is 1.42 million business records in total. We made the data uneven because real social websites usually have a small number of very active users and popular posts.

---

## Slide 9 — Challenges We Met

- Designing correct one-to-many and many-to-many relationships
- Preventing duplicate likes and duplicate friendships
- Generating a large amount of realistic test data efficiently
- Keeping test data separate from the original website data
- Handling limited database connections during load tests
- Comparing performance fairly when network conditions can change

**What to say:**

We met several challenges. First, we needed to design the relationships correctly. For example, the likes table needs two foreign keys, and it must prevent duplicate likes. Second, inserting hundreds of thousands of rows one at a time was too slow, so we used PostgreSQL COPY for batch loading. Third, we did not want to damage the original application data, so every test size used a separate database schema. We also found a database connection limit during load testing. At higher concurrency, requests waited for a connection, so latency increased even when throughput did not increase much.

---

## Slide 10 — What We Learned

- A clear database design makes API development easier.
- Foreign keys and unique constraints protect data quality.
- Indexes are useful, but they do not solve every performance problem.
- Good performance tests need controlled data and repeatable methods.
- Separating test data protects the real application data.

**What to say:**

This project taught us that database structure is very important. Foreign keys and unique constraints stop invalid data before it enters the system. We also learned that indexes should match the actual query pattern. An index does not automatically make every query faster. Separating the test schemas from the original application data also made our experiments safer. Most importantly, we learned how the application code, database design, and deployment environment work together as one system.

---

## Slide 11 — Final Thoughts

- The project grew from a simple website into a system we could deploy and measure.
- The most useful part was connecting software design with real performance results.
- If we continued, we would improve connection management, add database monitoring, and test more complex queries.

**What to say:**

At the beginning, Campus Pulse was only a small web application. During the course, it became a system that we could deploy, monitor, populate with large datasets, and load-test. The most useful experience was seeing how design decisions affect real performance. If we continue the project, we would improve connection management, add more database monitoring, and test more complex queries. Thank you.
