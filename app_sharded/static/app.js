// Campus Pulse (sharded M6 API). The page is a client of one API; the API decides
// which shard(s) answer. Lists that span shards report `partial` when a shard did
// not answer, and the page says so instead of silently showing fewer rows.
const state = {
  token: localStorage.getItem("campus_token"),
  user: JSON.parse(localStorage.getItem("campus_user") || "null"),
  posts: [],
  tab: "campus",          // "campus" = every shard, newest first; "home" = people I follow
  cursor: null,
  following: new Set(),
};
const people = { q: "", page: 1 };
const searchState = { q: "", sort: "relevance", tag: null, page: 1 };

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => { const el = document.createElement("div"); el.textContent = value ?? ""; return el.innerHTML; };

function toast(message) {
  const el = $("#toast"); el.textContent = message; el.style.display = "block";
  setTimeout(() => { el.style.display = "none"; }, 3500);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401 && state.token) clearSession();
  const data = response.status === 204 ? null : await response.json();
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "Request failed");
  return data;
}

const partialNote = (data) => data.partial
  ? `<div class="warn">Some results may be missing: ${data.shards_failed.map(escapeHtml).join(", ")} did not answer.</div>` : "";

function saveSession(data) {
  state.token = data.access_token; state.user = data.user;
  localStorage.setItem("campus_token", state.token);
  localStorage.setItem("campus_user", JSON.stringify(state.user));
  showView(); loadAll();
}

function clearSession() {
  state.token = null; state.user = null;
  localStorage.removeItem("campus_token"); localStorage.removeItem("campus_user");
  showView();
}

function showView() {
  $("#auth-view").classList.toggle("hidden", !!state.token);
  $("#app-view").classList.toggle("hidden", !state.token);
  $("#logout").classList.toggle("hidden", !state.token);
  if (state.user) $("#welcome").textContent = `Welcome, ${state.user.display_name}`;
}

function postHtml(post) {
  const mine = state.user && post.author_id === state.user.id;
  const tags = (post.tags || []).map(t => `<span class="tag">#${escapeHtml(t)}</span>`).join("");
  return `
    <article class="card post">
      <header><strong>${escapeHtml(post.author.display_name)}</strong><small>${new Date(post.created_at).toLocaleString()}${post.updated_at && post.updated_at !== post.created_at ? " · edited" : ""}</small></header>
      <p>${escapeHtml(post.body)}</p>
      <div>${tags}</div>
      <div class="actions">
        <button data-act="like" data-id="${post.id}" data-author="${post.author_id}" data-liked="${post.liked_by_me}">${post.liked_by_me ? "Unlike" : "Like"} · ${post.like_count}</button>
        <button data-act="comments" data-id="${post.id}">Comments · <span data-count="${post.id}">${post.comment_count ?? 0}</span></button>
        ${mine ? `<button data-act="edit" data-id="${post.id}">Edit</button>` : ""}
        ${!mine && !state.following.has(post.author_id) ? `<button data-act="follow" data-user="${post.author_id}">Follow</button>` : ""}
      </div>
      <div class="comments hidden" data-comments="${post.id}"></div>
      ${post.stale ? '<div class="warn">Shown from the feed copy; the author\'s shard did not answer.</div>' : ""}
    </article>`;
}

async function loadPosts(append = false) {
  if (!append) state.cursor = null;
  const params = new URLSearchParams({ limit: 20 });
  if (state.cursor) params.set("cursor", state.cursor);
  const data = await api(`${state.tab === "campus" ? "/api/messages" : "/api/feed"}?${params}`);
  state.posts = append ? state.posts.concat(data.items) : data.items;
  state.cursor = data.next_cursor;
  $("#feed-meta").innerHTML = (state.tab === "campus" && data.total !== undefined
    ? `<p class="muted">${data.total.toLocaleString()} posts on campus</p>` : "") + partialNote(data);
  $("#posts").innerHTML = state.posts.map(postHtml).join("")
    || `<div class="card">${state.tab === "campus" ? "No messages yet. Write the first one!" : "Follow people to see their posts here."}</div>`;
  $("#more").classList.toggle("hidden", !state.cursor);
}

async function loadFollowing() {
  const list = await api("/api/following");
  state.following = new Set(list.map(p => p.id));
  $("#following").innerHTML = list.map(p => `<div class="person"><span>${escapeHtml(p.display_name)}</span><button data-act="unfollow" data-user="${p.id}">Unfollow</button></div>`).join("") || "You are not following anyone yet.";
}

async function searchPeople() {
  const data = await api(`/api/users?${new URLSearchParams({ q: people.q, page: people.page })}`);
  const from = data.total ? (data.page - 1) * data.page_size + 1 : 0;
  $("#people-meta").innerHTML = `<p class="muted">${data.total.toLocaleString()} ${data.total === 1 ? "person" : "people"}${data.total ? ` · showing ${from}–${from + data.results.length - 1}` : ""}</p>`;
  $("#people").innerHTML = data.results.map(person => {
    const me = state.user && person.id === state.user.id;
    const following = state.following.has(person.id);
    return `<div class="person"><span>${escapeHtml(person.display_name)}<small>${escapeHtml(person.email)}</small></span>${me ? "" : following
      ? `<button data-act="unfollow" data-user="${person.id}">Unfollow</button>` : `<button data-act="follow" data-user="${person.id}">Follow</button>`}</div>`;
  }).join("");
  $("#people-pager").innerHTML = `${people.page > 1 ? '<button data-act="people-page" data-page="-1">Previous</button>' : ""}${data.has_more ? '<button data-act="people-page" data-page="1">Next</button>' : ""}`;
}

async function runSearch() {
  const { q, sort, tag, page } = searchState;
  if (!q) { $("#search-meta").innerHTML = ""; $("#search-facets").innerHTML = ""; $("#search-results").innerHTML = ""; return; }
  const params = new URLSearchParams({ q, sort, page });
  if (tag) params.set("tag", tag);
  const data = await api(`/api/search?${params}`);
  const total = data.total ?? 0;
  const from = total ? (page - 1) * data.page_size + 1 : 0;
  const to = (page - 1) * data.page_size + data.results.length;
  $("#search-meta").innerHTML = `<p class="muted">${total.toLocaleString()} result${total === 1 ? "" : "s"}${tag ? ` in #${escapeHtml(tag)} <button class="link" data-act="tag" data-tag="">clear</button>` : ""}${total ? ` · showing ${from}–${to}` : ""} · ${data.db_ms} ms · ${data.shards_ok.length} shard${data.shards_ok.length === 1 ? "" : "s"}</p>${partialNote(data)}`;
  $("#search-facets").innerHTML = data.facets.map(f => `<button class="chip${f.tag === tag ? " active" : ""}" data-act="tag" data-tag="${escapeHtml(f.tag)}">#${escapeHtml(f.tag)} (${data.facets_exact ? "" : "≈"}${f.n})</button>`).join("");
  const pager = `<div class="actions pager">${page > 1 ? `<button data-act="search-page" data-page="${page - 1}">Previous</button>` : ""}${to < total ? `<button data-act="search-page" data-page="${page + 1}">Next</button>` : ""}</div>`;
  $("#search-results").innerHTML = data.results.map(postHtml).join("") + (data.results.length ? pager : '<div class="card">No matching posts.</div>');
}

async function loadAll() {
  try { await loadFollowing(); await Promise.all([loadPosts(), searchPeople()]); } catch (error) { toast(error.message); }
}

// Comments: one list per post, oldest first; only the writer sees Delete.
async function loadComments(postId, box) {
  const data = await api(`/api/messages/${postId}/comments?limit=50`);
  document.querySelectorAll(`[data-count="${postId}"]`).forEach(el => { el.textContent = data.total; });
  box.innerHTML = data.items.map(c => `
    <div class="comment"><strong>${escapeHtml(c.author.display_name)}</strong> <small>${new Date(c.created_at).toLocaleString()}</small>
      ${c.mine ? `<button class="link" data-act="del-comment" data-post="${postId}" data-id="${c.id}">Delete</button>` : ""}
      <div>${escapeHtml(c.body)}</div></div>`).join("")
    + (data.total > data.items.length ? `<p class="muted">Showing the first ${data.items.length} of ${data.total}.</p>` : "")
    + `<form class="inline comment-form" data-post="${postId}"><input name="body" maxlength="1000" required placeholder="Write a comment"><button>Reply</button></form>`;
}

function commentBoxes(postId) {
  return document.querySelectorAll(`[data-comments="${postId}"]`);
}

function findPost(id) {
  return state.posts.find(p => p.id === id);
}

async function refreshLists() {
  await Promise.all([loadPosts(), searchState.q ? runSearch() : null]);
}

// One delegated click handler; ids travel in data- attributes, never inside script text.
document.addEventListener("click", async (event) => {
  const el = event.target.closest("[data-act]");
  if (!el) return;
  const { act } = el.dataset;
  try {
    if (act === "like") {
      const liked = el.dataset.liked === "true";
      const path = `/api/messages/${el.dataset.id}/like`;
      if (liked) await api(`${path}?author_id=${el.dataset.author}`, { method: "DELETE" });
      else await api(path, { method: "POST", body: JSON.stringify({ author_id: el.dataset.author }) });
      await refreshLists();
    } else if (act === "edit") {
      const post = findPost(el.dataset.id);
      const body = prompt("Edit your message", post?.body || "");
      if (!body) return;
      await api(`/api/messages/${el.dataset.id}`, { method: "PATCH", body: JSON.stringify({ body }) });
      await refreshLists();
    } else if (act === "comments") {
      const box = el.closest("article").querySelector("[data-comments]");
      box.classList.toggle("hidden");
      if (!box.classList.contains("hidden")) await loadComments(el.dataset.id, box);
    } else if (act === "del-comment") {
      await api(`/api/messages/${el.dataset.post}/comments/${el.dataset.id}`, { method: "DELETE" });
      for (const box of commentBoxes(el.dataset.post)) if (!box.classList.contains("hidden")) await loadComments(el.dataset.post, box);
    } else if (act === "follow") {
      await api("/api/follow", { method: "POST", body: JSON.stringify({ user_id: el.dataset.user }) });
      await loadFollowing(); await Promise.all([searchPeople(), loadPosts()]); toast("Following");
    } else if (act === "unfollow") {
      await api(`/api/follow/${el.dataset.user}`, { method: "DELETE" });
      await loadFollowing(); await Promise.all([searchPeople(), loadPosts()]); toast("Unfollowed");
    } else if (act === "people-page") {
      people.page += Number(el.dataset.page); await searchPeople();
    } else if (act === "tag") {
      searchState.tag = el.dataset.tag || null; searchState.page = 1; await runSearch();
    } else if (act === "search-page") {
      searchState.page = Number(el.dataset.page); await runSearch();
    }
  } catch (e) { toast(e.message); }
});

document.addEventListener("submit", async (event) => {
  const form = event.target.closest(".comment-form");
  if (!form) return;
  event.preventDefault();
  const body = new FormData(form).get("body").trim();
  if (!body) return;
  try {
    await api(`/api/messages/${form.dataset.post}/comments`, { method: "POST", body: JSON.stringify({ body }) });
    for (const box of commentBoxes(form.dataset.post)) if (!box.classList.contains("hidden")) await loadComments(form.dataset.post, box);
  } catch (e) { toast(e.message); }
});

function setTab(tab) {
  state.tab = tab;
  $("#tab-campus").classList.toggle("active", tab === "campus");
  $("#tab-home").classList.toggle("active", tab === "home");
  loadPosts().catch(e => toast(e.message));
}
$("#tab-campus").addEventListener("click", () => setTab("campus"));
$("#tab-home").addEventListener("click", () => setTab("home"));
$("#more").addEventListener("click", () => loadPosts(true).catch(e => toast(e.message)));

$("#login-form").addEventListener("submit", async event => { event.preventDefault(); const values = Object.fromEntries(new FormData(event.target)); try { saveSession(await api("/api/auth/login", { method: "POST", body: JSON.stringify(values) })); event.target.reset(); } catch (e) { toast(e.message); } });
$("#register-form").addEventListener("submit", async event => { event.preventDefault(); const values = Object.fromEntries(new FormData(event.target)); try { saveSession(await api("/api/auth/register", { method: "POST", body: JSON.stringify(values) })); event.target.reset(); } catch (e) { toast(e.message); } });
$("#post-form").addEventListener("submit", async event => { event.preventDefault(); const body = new FormData(event.target).get("body"); try { await api("/api/messages", { method: "POST", body: JSON.stringify({ body }) }); event.target.reset(); await loadPosts(); } catch (e) { toast(e.message); } });
$("#search-form").addEventListener("submit", event => { event.preventDefault(); people.q = new FormData(event.target).get("q").trim(); people.page = 1; searchPeople().catch(e => toast(e.message)); });
$("#post-search-form").addEventListener("submit", event => { event.preventDefault(); const values = Object.fromEntries(new FormData(event.target)); Object.assign(searchState, { q: values.q.trim(), sort: values.sort, tag: null, page: 1 }); runSearch().catch(e => toast(e.message)); });
$("#logout").addEventListener("click", async () => { try { await api("/api/auth/logout", { method: "POST" }); } catch (_) {} clearSession(); });

showView();
if (state.token) loadAll();
