const login = document.querySelector("#oauth-login");
const consent = document.querySelector("#oauth-consent");
const error = document.querySelector("#oauth-error");
const transaction = document.querySelector("#oauth").dataset.transaction;
let session;

async function request(path, data) {
  const headers = data ? { "Content-Type": "application/json" } : {};
  if (data && session) headers["X-CSRF-Token"] = session.csrf;
  const result = await fetch(path, { method: data ? "POST" : "GET", headers,
    body: data ? JSON.stringify(data) : undefined, cache: "no-store" });
  if (!result.ok) {
    const issue = await result.json();
    const failure = new Error(issue.detail || "La solicitud de autorización expiró o no pudo completarse.");
    failure.status = result.status;
    throw failure;
  }
  return result.json();
}

function showConsent() {
  login.hidden = true;
  login.reset();
  consent.hidden = false;
}

login.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = login.querySelector("button");
  button.disabled = true;
  error.textContent = "";
  try {
    session = await request("/auth/login", Object.fromEntries(new FormData(login)));
    showConsent();
  } catch (failure) {
    error.textContent = failure.message;
  } finally {
    button.disabled = false;
  }
});

for (const [id, allow] of [["#oauth-allow", true], ["#oauth-deny", false]]) {
  document.querySelector(id).addEventListener("click", async () => {
    const buttons = consent.querySelectorAll("button");
    buttons.forEach((button) => { button.disabled = true; });
    error.textContent = "";
    try {
      const result = await request("/oauth/consent", { transaction, allow });
      location.replace(result.redirect);
    } catch (failure) {
      error.textContent = failure.message;
      buttons.forEach((button) => { button.disabled = false; });
    }
  });
}

try {
  session = await request("/auth/session");
  showConsent();
} catch (failure) {
  if (failure.status === 401) login.hidden = false;
  else error.textContent = failure.message;
}
