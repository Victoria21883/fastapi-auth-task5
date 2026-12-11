const sessionKey = "lab5.jwt";

class ApiError extends Error {
  constructor(response, details) {
    super(details?.message ?? "Проверьте данные и попробуйте ещё раз.");
    this.status = response.status;
    this.code = details?.code;
  }
}

async function api(path, { body, accessToken, method = body ? "POST" : "GET" } = {}) {
  const headers = { Accept: "application/json" };
  if (body) headers["Content-Type"] = "application/json";
  if (accessToken) headers.Authorization = "Bearer " + accessToken;
  const response = await fetch(path, { method, headers, body: JSON.stringify(body) });
  if (response.status === 204) return;
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const details = Array.isArray(result?.detail) ? result.detail[0] : result?.detail;
    throw new ApiError(response, {
      message: details?.message ?? details?.msg ?? (response.status >= 500 ? "Сервис временно недоступен." : undefined),
      code: details?.code,
    });
  }
  return result;
}

function saveSession(tokens) {
  sessionStorage.setItem(sessionKey, JSON.stringify({
    access_token: tokens.access_token,
    refresh_token: tokens.refresh_token,
  }));
}

function loadSession() {
  return JSON.parse(sessionStorage.getItem(sessionKey) ?? "null");
}

function returnToLogin() {
  sessionStorage.removeItem(sessionKey);
  location.replace("/login");
}

function showError(id, error) {
  const message = document.getElementById(id);
  message.textContent = error instanceof ApiError ? error.message : "Не удалось выполнить запрос. Попробуйте ещё раз.";
  message.hidden = false;
}

function wireForm(id, submit) {
  const form = document.getElementById(id);
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    const errorMessage = document.getElementById("form-error");
    button.disabled = true;
    errorMessage.hidden = true;
    try {
      await submit(Object.fromEntries(new FormData(form)));
    } catch (error) {
      showError("form-error", error);
    } finally {
      button.disabled = false;
    }
  });
}

wireForm("login-form", async (body) => {
  saveSession(await api("/api/auth/login", { body }));
  location.assign("/profile");
});

wireForm("register-form", async (body) => {
  await api("/api/auth/register", { body });
  location.assign("/login?registered=1");
});

async function authorizedRequest(path, method) {
  const session = loadSession();
  if (!session) {
    returnToLogin();
    return;
  }
  try {
    return await api(path, { method, accessToken: session.access_token });
  } catch (error) {
    if (error.status !== 401) throw error;
    if (error.code !== "TOKEN_EXPIRED") {
      returnToLogin();
      return;
    }
  }
  try {
    const tokens = await api("/api/auth/refresh", { body: { refresh_token: session.refresh_token } });
    saveSession(tokens);
    return await api(path, { method, accessToken: tokens.access_token });
  } catch (error) {
    if (error.status !== 401) throw error;
    returnToLogin();
  }
}

async function showProfile() {
  const status = document.getElementById("profile-status");
  const logout = document.getElementById("logout");
  try {
    const user = await authorizedRequest("/api/private/me", "GET");
    if (!user) return;
    const fields = { name: user.name, username: user.username, email: user.email, roles: user.roles.join(", ") };
    for (const [field, value] of Object.entries(fields)) {
      document.getElementById("profile-" + field).textContent = value;
    }
    document.getElementById("profile-details").hidden = false;
    logout.hidden = false;
  } catch (error) {
    showError("profile-error", error);
  } finally {
    status.hidden = true;
  }
  logout.addEventListener("click", async () => {
    logout.disabled = true;
    document.getElementById("profile-error").hidden = true;
    try {
      await authorizedRequest("/api/private/logout", "POST");
      returnToLogin();
    } catch (error) {
      showError("profile-error", error);
      logout.disabled = false;
    }
  });
}

if (document.getElementById("profile")) {
  showProfile();
  // Browsers may restore a page from memory after sign-out.
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) location.reload();
  });
}
