// ============ 全局状态 ============
const state = {
    nickname: "",
    page: 1,
    pages: 0,
    keyword: "",
    currentQuestionId: null,
    currentDoc: null,
    answerPage: 1,
    answerPages: 0,
    myVotes: {}, // "question:1" / "answer:5" -> 1 | -1
};

const $ = (id) => document.getElementById(id);

// ============ 通用请求封装 ============
async function api(path, options = {}) {
    const res = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options,
    });
    let data;
    try {
        data = await res.json();
    } catch (e) {
        throw new Error("服务器返回异常（HTTP " + res.status + "）");
    }
    if (!res.ok || data.success === false) {
        throw new Error(data.error || "请求失败（HTTP " + res.status + "）");
    }
    return data;
}

function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
}

function formatDate(value) {
    if (!value) return "";
    const date = new Date(String(value).replace(" ", "T"));
    if (isNaN(date.getTime())) return value;
    const diff = Date.now() - date.getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return "刚刚";
    if (mins < 60) return mins + " 分钟前";
    const hours = Math.floor(mins / 60);
    if (hours < 24) return hours + " 小时前";
    const days = Math.floor(hours / 24);
    if (days < 7) return days + " 天前";
    return date.toLocaleDateString("zh-CN");
}

// ============ 登录 ============
function renderUser() {
    if (state.nickname) {
        $("userInfo").textContent = "当前用户：" + state.nickname;
        $("nicknameInput").style.display = "none";
        $("loginBtn").style.display = "none";
        $("logoutBtn").style.display = "inline-block";
    } else {
        $("userInfo").textContent = "未登录（投票与提问需要昵称）";
        $("nicknameInput").style.display = "inline-block";
        $("loginBtn").style.display = "inline-block";
        $("logoutBtn").style.display = "none";
    }
}

async function login() {
    const nickname = $("nicknameInput").value.trim();
    if (!nickname) return alert("请输入昵称");
    try {
        const data = await api("/api/login", {
            method: "POST",
            body: JSON.stringify({ nickname }),
        });
        state.nickname = data.nickname;
        renderUser();
        if (state.currentQuestionId) loadDetail(state.currentQuestionId);
    } catch (e) {
        alert("进入失败：" + e.message);
    }
}

async function logout() {
    await api("/api/logout", { method: "POST" });
    state.nickname = "";
    state.myVotes = {};
    renderUser();
    if (state.currentQuestionId) loadDetail(state.currentQuestionId);
}

// ============ 问题列表 ============
async function loadQuestions(page = 1) {
    state.page = page;
    try {
        const query = new URLSearchParams({ page: String(page), size: "20" });
        if (state.keyword) query.set("q", state.keyword);
        const data = await api("/api/questions?" + query.toString());
        state.pages = data.pages;
        $("listInfo").textContent = data.keyword
            ? `“${data.keyword}” 命中 ${data.total} 个问题`
            : `共 ${data.total} 个问题`;
        renderQuestions(data.items);
        $("pageInfo").textContent = `第 ${data.page} / ${data.pages || 1} 页`;
        $("prevPage").disabled = data.page <= 1;
        $("nextPage").disabled = data.page >= (data.pages || 1);
    } catch (e) {
        $("questionsList").innerHTML =
            '<div class="empty-state">加载失败：' + escapeHtml(e.message) + "</div>";
    }
}

function renderQuestions(items) {
    const box = $("questionsList");
    if (!items.length) {
        box.innerHTML = '<div class="empty-state">还没有问题，来提第一个吧！</div>';
        return;
    }
    box.innerHTML = items
        .map((q) => {
            const active = String(q._id) === String(state.currentQuestionId) ? " active" : "";
            return `
            <div class="question-item${active}" data-id="${q._id}">
                <div class="question-title">${escapeHtml(q.title)}</div>
                <div class="question-meta">
                    <span>${escapeHtml(q.author || "匿名")} · ${formatDate(q.created_at)}</span>
                    <span class="question-stats">
                        <span>回答 ${q.answer_count}</span>
                        <span>赞 ${q.upvotes}</span>
                        <span>踩 ${q.downvotes}</span>
                    </span>
                </div>
            </div>`;
        })
        .join("");
    box.querySelectorAll(".question-item").forEach((el) => {
        el.addEventListener("click", () => loadDetail(el.dataset.id));
    });
}

// ============ 问题详情 ============
async function loadDetail(id) {
    try {
        const data = await api("/api/questions/" + id);
        state.currentQuestionId = String(id);
        state.currentDoc = data.question;
        state.myVotes = {};
        if (data.my_votes.question) {
            state.myVotes["question:" + id] = data.my_votes.question;
        }
        Object.keys(data.my_votes).forEach((key) => {
            if (key !== "question" && data.my_votes[key]) {
                state.myVotes["answer:" + key] = data.my_votes[key];
            }
        });

        renderDetail(data.question);
        $("questionDetail").style.display = "block";
        $("placeholder").style.display = "none";
        $("answerPager").style.display = "none";
        document.querySelectorAll(".question-item").forEach((el) => {
            el.classList.toggle("active", el.dataset.id === String(id));
        });
    } catch (e) {
        alert("加载详情失败：" + e.message);
    }
}

function renderDetail(q) {
    $("detailTitle").textContent = q.title;
    $("detailAuthor").textContent = "提问者：" + (q.author || "匿名");
    $("detailDate").textContent = formatDate(q.created_at);
    $("detailHot").textContent = "热度 " + q.hot_score;
    $("detailContent").textContent = q.content;
    $("qUp").textContent = q.upvotes;
    $("qDown").textContent = q.downvotes;
    $("detailAnswerCount").textContent = q.answer_count;

    $("detailTags").innerHTML = (q.tags || [])
        .map((t) => `<span class="tag">${escapeHtml(t)}</span>`)
        .join("");

    document.querySelectorAll('.btn-vote[data-type="question"]').forEach((btn) => {
        btn.dataset.id = q._id;
        updateVoteButtonState(btn);
    });

    renderAnswers($("topAnswers"), q.top_answers || [], true);
}

function renderAnswers(box, items, limited) {
    if (!items.length) {
        box.innerHTML = '<div class="empty-state">还没有回答</div>';
        return;
    }
    box.innerHTML = items
        .map((a) => {
            const aid = a.answer_id || a.id;
            return `
            <div class="answer-item" data-id="${aid}">
                <div class="answer-content">${escapeHtml(a.content)}</div>
                <div class="answer-meta">
                    <span>${escapeHtml(a.author || "匿名")} · ${formatDate(a.created_at)}</span>
                    <span class="vote-section">
                        <button class="btn-vote upvote" data-type="answer" data-id="${aid}" data-dir="1">
                            赞 <span class="up">${a.upvotes}</span>
                        </button>
                        <button class="btn-vote downvote" data-type="answer" data-id="${aid}" data-dir="-1">
                            踩 <span class="down">${a.downvotes}</span>
                        </button>
                        <button class="btn-vote cancel" data-type="answer" data-id="${aid}">取消</button>
                    </span>
                </div>
            </div>`;
        })
        .join("");
    box.querySelectorAll(".btn-vote").forEach((btn) => {
        btn.addEventListener("click", handleVoteClick);
        if (btn.dataset.dir) updateVoteButtonState(btn);
    });
    if (limited) {
        const tip = document.createElement("div");
        tip.className = "muted";
        tip.textContent = "以上为读模型内嵌的前 5 条高票回答摘要。";
        box.appendChild(tip);
    }
}

// ============ 投票 ============
function updateVoteButtonState(btn) {
    const type = btn.dataset.type;
    const id = btn.dataset.id;
    const dir = Number(btn.dataset.dir);
    if (!dir) return;
    const mine = state.myVotes[type + ":" + id];
    btn.classList.toggle("active", mine === dir);
}

async function handleVoteClick(event) {
    const btn = event.currentTarget;
    const type = btn.dataset.type;
    const id = btn.dataset.id;
    const dir = Number(btn.dataset.dir);
    if (!id) return;

    try {
        if (!dir) {
            // 取消投票
            await api("/api/unvote", {
                method: "POST",
                body: JSON.stringify({ target_type: type, target_id: Number(id) }),
            });
            delete state.myVotes[type + ":" + id];
        } else {
            const mine = state.myVotes[type + ":" + id];
            if (mine === dir) {
                alert("你已经" + (dir === 1 ? "赞" : "踩") + "过，可点击“取消”后再改。");
                return;
            }
            if (mine) {
                alert("你已经投过票，请先取消后再投。");
                return;
            }
            const data = await api("/api/vote", {
                method: "POST",
                body: JSON.stringify({
                    target_type: type,
                    target_id: Number(id),
                    direction: dir,
                }),
            });
            state.myVotes[type + ":" + id] = dir;
            applyCounts(type, id, data.upvotes, data.downvotes);
        }
        syncVoteButtons(type, id);
        // 读模型有秒级延迟，稍后自动刷新一次
        if (state.currentQuestionId) {
            setTimeout(() => loadDetail(state.currentQuestionId), 1200);
        }
    } catch (e) {
        if (e.message.includes("已经投过票")) {
            if (confirm("你已经投过票，是否取消？")) {
                await api("/api/unvote", {
                    method: "POST",
                    body: JSON.stringify({ target_type: type, target_id: Number(id) }),
                });
                delete state.myVotes[type + ":" + id];
                syncVoteButtons(type, id);
            }
        } else {
            alert("操作失败：" + e.message);
        }
    }
}

function applyCounts(type, id, upvotes, downvotes) {
    if (type === "question" && String(id) === String(state.currentQuestionId)) {
        $("qUp").textContent = upvotes;
        $("qDown").textContent = downvotes;
    }
    const row = document.querySelector(`.answer-item[data-id="${id}"]`);
    if (row) {
        const up = row.querySelector(".up");
        const down = row.querySelector(".down");
        if (up) up.textContent = upvotes;
        if (down) down.textContent = downvotes;
    }
}

function syncVoteButtons(type, id) {
    document
        .querySelectorAll(`.btn-vote[data-type="${type}"][data-id="${id}"]`)
        .forEach(updateVoteButtonState);
}

// ============ 展开全部回答（回源 MySQL） ============
async function loadAllAnswers(page = 1) {
    if (!state.currentQuestionId) return;
    try {
        const data = await api(
            `/api/questions/${state.currentQuestionId}/answers?page=${page}&size=20`
        );
        state.answerPage = data.page;
        state.answerPages = data.pages;
        const box = document.createElement("div");
        renderAnswers(box, data.items, false);
        $("topAnswers").innerHTML = box.innerHTML;
        $("topAnswers").querySelectorAll(".btn-vote").forEach((btn) => {
            btn.addEventListener("click", handleVoteClick);
            if (btn.dataset.dir) updateVoteButtonState(btn);
        });
        $("answerPager").style.display = "flex";
        $("answerPageInfo").textContent = `第 ${data.page} / ${data.pages || 1} 页（共 ${data.total} 条）`;
        $("prevAnswerPage").disabled = data.page <= 1;
        $("nextAnswerPage").disabled = data.page >= (data.pages || 1);
    } catch (e) {
        alert("加载全部回答失败：" + e.message);
    }
}

// ============ 提交 ============
async function submitQuestion(event) {
    event.preventDefault();
    const title = $("questionTitle").value.trim();
    const content = $("questionContent").value.trim();
    const tags = $("questionTags").value.trim();
    if (!title || !content) return alert("标题和内容不能为空");
    try {
        const data = await api("/api/questions", {
            method: "POST",
            body: JSON.stringify({ title, content, tags }),
        });
        $("questionForm").reset();
        state.keyword = "";
        $("searchInput").value = "";
        // 读模型由投影器异步写入，稍等再读
        setTimeout(() => {
            loadQuestions(1);
            loadDetail(data.question_id);
        }, 1000);
        alert("提问成功，读模型约 1 秒内可见");
    } catch (e) {
        alert("提问失败：" + e.message);
    }
}

async function submitAnswer(event) {
    event.preventDefault();
    if (!state.currentQuestionId) return alert("请先选择一个问题");
    const content = $("answerContent").value.trim();
    if (!content) return alert("回答内容不能为空");
    try {
        await api(`/api/questions/${state.currentQuestionId}/answers`, {
            method: "POST",
            body: JSON.stringify({ content }),
        });
        $("answerForm").reset();
        setTimeout(() => loadDetail(state.currentQuestionId), 1000);
        alert("回答成功，计数将在 1 秒内同步");
    } catch (e) {
        alert("回答失败：" + e.message);
    }
}

// ============ 事件绑定 ============
document.addEventListener("DOMContentLoaded", async function () {
    try {
        const me = await api("/api/me");
        state.nickname = me.nickname || "";
    } catch (e) {
        state.nickname = "";
    }
    renderUser();
    loadQuestions(1);

    $("loginBtn").addEventListener("click", login);
    $("logoutBtn").addEventListener("click", logout);
    $("questionForm").addEventListener("submit", submitQuestion);
    $("answerForm").addEventListener("submit", submitAnswer);
    $("prevPage").addEventListener("click", () => loadQuestions(state.page - 1));
    $("nextPage").addEventListener("click", () => loadQuestions(state.page + 1));
    $("loadAllAnswers").addEventListener("click", () => loadAllAnswers(1));
    $("prevAnswerPage").addEventListener("click", () => loadAllAnswers(state.answerPage - 1));
    $("nextAnswerPage").addEventListener("click", () => loadAllAnswers(state.answerPage + 1));

    $("searchBtn").addEventListener("click", () => {
        state.keyword = $("searchInput").value.trim();
        loadQuestions(1);
    });
    $("searchInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
            state.keyword = $("searchInput").value.trim();
            loadQuestions(1);
        }
    });
    $("resetBtn").addEventListener("click", () => {
        state.keyword = "";
        $("searchInput").value = "";
        loadQuestions(1);
    });

    document.querySelectorAll('.btn-vote[data-type="question"]').forEach((btn) => {
        btn.addEventListener("click", handleVoteClick);
    });
});
