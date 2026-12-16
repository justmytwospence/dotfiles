// agent-shoulder-login.mjs: sign a project's agent Chrome in to one site with a Bitwarden login
// the user approves with Touch ID (Macs only; agent-shoulder runs it, docs/agents.md "Browsers").
//
//   node agent-shoulder-login.mjs prepare   (context JSON on stdin, one status word on stdout)
//
// prepare opens a fresh tab of the project's Chrome that no agent shares, loads the login page
// there, checks it holds one plain same-origin password form, then runs `aac-touchid run`
// with bw:// references to exactly that host's username, password and URI. aac-touchid starts
// this file again as `worker`, with the approved values in its environment: the worker checks
// the item's URI is the page's own origin, re-attaches to the same tab and document, fills
// the form in an isolated world and submits it once. Nothing but a status word leaves either
// process: never a credential, a page's text or an error from the page.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { realpathSync } from "node:fs";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

export const STATUSES = new Set(["submitted", "manual_required", "not_approved", "origin_mismatch", "unavailable", "unknown"]);
export const PRODUCTION = Object.freeze({ scheme: "https:", port: "", checkHost: true });
const STEP_TIMEOUT = 15_000;
const LOAD_TIMEOUT = 30_000;
const AFTER_SUBMIT = 15_000;
const APPROVAL_TIMEOUT = 240;
const SELF = fileURLToPath(import.meta.url);

export class Status extends Error {
    constructor(status) {
        super(status);
        this.status = STATUSES.has(status) ? status : "unknown";
    }
}

const LABEL = /^(?!-)[a-z0-9-]{1,63}(?<!-)$/;
const BLOCKED = ["google.com", "gmail.com", "googleusercontent.com", "youtube.com"];

// The host agent-shoulder already validated, checked again here: an ASCII DNS name of two or more
// labels, no IP, no punycode, not Google's (Google refuses automated browsers; the user signs in).
export function checkHost(host) {
    if (typeof host !== "string" || host.length > 253 || !/^[\x21-\x7e]+$/.test(host)) throw new Status("unavailable");
    const h = host.toLowerCase();
    const labels = h.split(".");
    if (labels.length < 2 || !labels.every((l) => LABEL.test(l)) || labels.some((l) => l.startsWith("xn--"))) throw new Status("unavailable");
    if (/^[0-9]+$/.test(labels.at(-1))) throw new Status("unavailable");
    if (BLOCKED.some((b) => h === b || h.endsWith("." + b))) throw new Status("manual_required");
    return h;
}

function parse(url) {
    try {
        return new URL(url);
    } catch {
        return null;
    }
}

// The origin a policy allows for host: https on the default port in production.
function allowed(u, host, policy) {
    return !!u && u.protocol === policy.scheme && u.hostname === host && u.port === policy.port && !u.username && !u.password;
}

// The login page to open: the agent's current tab, only when it is the host's own origin with no
// query or fragment (a one-time token there would be replayed).
export function vetUrl(url, host, policy = PRODUCTION) {
    const u = parse(url);
    return allowed(u, host, policy) && !u.search && !u.hash ? u.href : null;
}

// The vault item's URI, as Bitwarden returned it: its origin must be the page's exactly.
export function sameOrigin(uri, host, policy = PRODUCTION) {
    return allowed(parse(uri), host, policy);
}

// Runs in the page, in an isolated world (Runtime.callFunctionOn; its arguments are values, never
// source). inspect: the one plain login form's fingerprint, or why not. submit: the same form,
// unchanged, filled and submitted once. check: whether the page asks for more (a second password
// or a one-time code) after submitting. It returns statuses only.
export function pageLogin(mode, expected, username, password) {
    const out = (status, extra) => Object.assign({ status }, extra || {});
    try {
        if (window.top !== window) return out("manual_required");
        const visible = (el) => {
            const r = el.getBoundingClientRect();
            const s = getComputedStyle(el);
            if (r.width <= 0 || r.height <= 0 || s.visibility === "hidden" || s.display === "none" || Number(s.opacity) === 0) return false;
            return !el.closest("[hidden],[inert],[aria-hidden='true']");
        };
        const onTop = (el) => {
            const r = el.getBoundingClientRect();
            const x = r.left + r.width / 2;
            const y = r.top + r.height / 2;
            if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return false;
            const hit = document.elementFromPoint(x, y);
            return hit === el || el.contains(hit) || (el.labels && Array.from(el.labels).some((l) => l === hit || l.contains(hit)));
        };
        if (mode === "check") {
            const more = Array.from(document.querySelectorAll("input[type='password'], input[autocomplete='one-time-code']")).filter(visible);
            return out(more.length ? "busy" : "idle");
        }
        const passwords = Array.from(document.querySelectorAll("input[type='password']")).filter(visible);
        if (passwords.length !== 1) return out("manual_required");
        const pass = passwords[0];
        const form = pass.form;
        const usable = (el) => !el.disabled && !el.readOnly && !el.value && onTop(el);
        if (!form || !usable(pass) || /new-password/.test(pass.autocomplete || "")) return out("manual_required");
        const fields = Array.from(form.elements);
        const shown = fields.filter((el) => el.type !== "hidden" && visible(el));
        const users = shown.filter((el) => el instanceof HTMLInputElement && (el.type === "text" || el.type === "email"));
        if (users.length !== 1 || !usable(users[0])) return out("manual_required");
        const user = users[0];
        for (const el of shown) {
            if (el === user || el === pass || el instanceof HTMLButtonElement) continue;
            if (el instanceof HTMLInputElement && el.type === "checkbox" && !el.required) continue;
            if (el instanceof HTMLInputElement && ["submit", "image", "button", "reset"].includes(el.type)) continue;
            return out("manual_required");
        }
        const submits = Array.from(document.querySelectorAll("button, input[type='submit'], input[type='image']"))
            .filter((el) => el.form === form && (el.type === "submit" || el.type === "image") && visible(el));
        if (submits.length !== 1 || submits[0].disabled || !onTop(submits[0])) return out("manual_required");
        const submit = submits[0];
        const method = (submit.getAttribute("formmethod") || form.getAttribute("method") || "get").toLowerCase();
        const action = new URL(submit.getAttribute("formaction") || form.getAttribute("action") || location.href, location.href);
        const target = submit.getAttribute("formtarget") || form.getAttribute("target") || "";
        if (action.origin !== location.origin) return out("origin_mismatch");
        if (method !== "post" || (target && target !== "_self")) return out("manual_required");
        const fingerprint = JSON.stringify([location.href, action.href, method, user.name, user.id, pass.name, pass.id, fields.length]);
        if (mode === "inspect") return out("ok", { fingerprint });
        if (mode !== "submit" || fingerprint !== expected) return out("unknown");
        if (typeof username !== "string" || typeof password !== "string" || !username || !password) return out("unavailable");
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
        for (const [el, value] of [[user, username], [pass, password]]) {
            el.focus();
            setter.call(el, value);
            el.dispatchEvent(new Event("input", { bubbles: true }));
            el.dispatchEvent(new Event("change", { bubbles: true }));
        }
        form.requestSubmit(submit);
        return out("submitted");
    } catch {
        return out("unknown");
    }
}
const PAGE_LOGIN = pageLogin.toString();

function timeout(promise, ms) {
    let timer;
    return Promise.race([
        promise,
        new Promise((_, reject) => {
            // Unref'd: a wait abandoned on an early return must not hold the process open.
            timer = setTimeout(() => reject(new Status("unavailable")), ms);
            timer.unref();
        }),
    ]).finally(() => clearTimeout(timer));
}

// A minimal CDP client on Node's WebSocket: commands resolve with their result; a CDP error is
// `unavailable`, never its message. Events go to listeners.
export async function connectCdp(wsUrl) {
    const ws = new WebSocket(wsUrl);
    await timeout(
        new Promise((resolve, reject) => {
            ws.onopen = resolve;
            ws.onerror = () => reject(new Status("unavailable"));
        }),
        STEP_TIMEOUT,
    );
    let next = 1;
    const pending = new Map();
    const listeners = new Set();
    ws.onmessage = (event) => {
        let msg;
        try {
            msg = JSON.parse(event.data);
        } catch {
            return;
        }
        if (msg.id && pending.has(msg.id)) {
            const p = pending.get(msg.id);
            pending.delete(msg.id);
            if (msg.error) p.reject(new Status("unavailable"));
            else p.resolve(msg.result || {});
        } else if (msg.method) {
            for (const fn of listeners) fn(msg);
        }
    };
    ws.onclose = () => {
        for (const p of pending.values()) p.reject(new Status("unavailable"));
        pending.clear();
    };
    return {
        send(method, params = {}, sessionId) {
            const id = next++;
            const done = new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
            ws.send(JSON.stringify(sessionId ? { id, method, params, sessionId } : { id, method, params }));
            return timeout(done, STEP_TIMEOUT);
        },
        on(fn) {
            listeners.add(fn);
            return () => listeners.delete(fn);
        },
        close() {
            ws.close();
        },
    };
}

function waitEvent(cdp, match, ms) {
    let off;
    return timeout(
        new Promise((resolve) => {
            off = cdp.on((msg) => {
                if (match(msg)) resolve(msg);
            });
        }),
        ms,
    ).finally(() => off());
}

async function callInPage(cdp, sessionId, frameId, args) {
    const world = await cdp.send("Page.createIsolatedWorld", { frameId, worldName: "agent-shoulder-" + randomBytes(8).toString("hex") }, sessionId);
    const r = await cdp.send(
        "Runtime.callFunctionOn",
        {
            functionDeclaration: PAGE_LOGIN,
            executionContextId: world.executionContextId,
            arguments: args.map((value) => ({ value })),
            returnByValue: true,
            silent: true,
        },
        sessionId,
    );
    const value = !r.exceptionDetails && r.result && r.result.value;
    return value && typeof value.status === "string" ? value : { status: "unknown" };
}

async function mainFrame(cdp, sessionId) {
    const { frameTree } = await cdp.send("Page.getFrameTree", {}, sessionId);
    return frameTree && frameTree.frame;
}

function frameAllowed(frame, host, policy) {
    if (!frame || !allowed(parse(frame.url), host, policy)) return false;
    return policy.scheme !== "https:" || frame.secureContextType === "Secure";
}

// prepare: open and check the login page in a private tab, then ask for the login. ctx: {ws, host,
// url, project, source, harness}. deps: {connect, approve}. Returns a status.
export async function runPrepare(ctx, deps, policy = PRODUCTION) {
    const host = policy.checkHost ? checkHost(ctx.host) : ctx.host;
    const url = vetUrl(ctx.url, host, policy);
    if (!url) return "origin_mismatch";
    const cdp = await deps.connect(ctx.ws);
    let targetId;
    let keep = false;
    try {
        ({ targetId } = await cdp.send("Target.createTarget", { url: "about:blank", background: false }));
        const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
        await cdp.send("Page.enable", {}, sessionId);
        const loaded = waitEvent(cdp, (m) => m.sessionId === sessionId && m.method === "Page.loadEventFired", LOAD_TIMEOUT);
        loaded.catch(() => {});
        const nav = await cdp.send("Page.navigate", { url }, sessionId);
        if (nav.errorText) return "unavailable";
        await loaded;
        const frame = await mainFrame(cdp, sessionId);
        if (!frameAllowed(frame, host, policy)) return "origin_mismatch";
        await cdp.send("Target.activateTarget", { targetId });
        const found = await callInPage(cdp, sessionId, frame.id, ["inspect", "", "", ""]);
        if (found.status !== "ok") {
            keep = found.status === "manual_required"; // the user signs in there
            return STATUSES.has(found.status) ? found.status : "unknown";
        }
        await cdp.send("Target.detachFromTarget", { sessionId });
        const status = await deps.approve(
            { ws: ctx.ws, targetId, frameId: frame.id, loaderId: frame.loaderId, host, fingerprint: found.fingerprint },
            { host, project: ctx.project, source: ctx.source, harness: ctx.harness },
        );
        keep = status === "submitted" || status === "manual_required";
        return STATUSES.has(status) ? status : "unknown";
    } finally {
        if (targetId && !keep) await cdp.send("Target.closeTarget", { targetId }).catch(() => {});
        cdp.close();
    }
}

// worker: runs under aac-touchid with the approved login in env (LOGIN_USER, LOGIN_PASS,
// LOGIN_URI), which it removes at once. ctx: what prepare pinned. Returns a status.
export async function runWorker(env, ctx, deps, policy = PRODUCTION) {
    let user = env.LOGIN_USER;
    let pass = env.LOGIN_PASS;
    const uri = env.LOGIN_URI;
    delete env.LOGIN_USER;
    delete env.LOGIN_PASS;
    delete env.LOGIN_URI;
    if (!user || !pass) return "unavailable";
    const host = policy.checkHost ? checkHost(ctx.host) : ctx.host;
    if (!sameOrigin(uri, host, policy)) return "origin_mismatch";
    const cdp = await deps.connect(ctx.ws);
    try {
        const { sessionId } = await cdp.send("Target.attachToTarget", { targetId: ctx.targetId, flatten: true });
        await cdp.send("Page.enable", {}, sessionId);
        const frame = await mainFrame(cdp, sessionId);
        // The page must still be the very document prepare checked: same frame, same load.
        if (!frameAllowed(frame, host, policy) || frame.id !== ctx.frameId || frame.loaderId !== ctx.loaderId) return "unknown";
        const navigated = waitEvent(cdp, (m) => m.sessionId === sessionId && m.method === "Page.frameNavigated" && !m.params.frame.parentId, AFTER_SUBMIT);
        navigated.catch(() => {});
        const result = await callInPage(cdp, sessionId, frame.id, ["submit", ctx.fingerprint, user, pass]);
        user = pass = null;
        if (result.status !== "submitted") return STATUSES.has(result.status) ? result.status : "unknown";
        // A page that asks for nothing more is done: close the tab. One that wants a code or a
        // passkey stays in front for the user. Its content is never read.
        const after = await navigated.then(() => true, () => false);
        if (after) await waitEvent(cdp, (m) => m.sessionId === sessionId && m.method === "Page.loadEventFired", STEP_TIMEOUT).catch(() => {});
        const next = after ? await mainFrame(cdp, sessionId).catch(() => null) : null;
        const more = next ? await callInPage(cdp, sessionId, next.id, ["check", "", "", ""]).catch(() => ({ status: "busy" })) : { status: "busy" };
        if (more.status === "idle") await cdp.send("Target.closeTarget", { targetId: ctx.targetId }).catch(() => {});
        else await cdp.send("Target.activateTarget", { targetId: ctx.targetId }).catch(() => {});
        return "submitted";
    } finally {
        cdp.close();
    }
}

// The production approval: the installed aac-touchid with this file as its command, a minimal
// environment (aac-touchid fills every bw:// reference it inherits) and the pinned context on
// stdin. Its exit 4 is a refusal; the worker's own status word wins when it ran.
export function approveWithTouchId(worker, request, spawnFn = spawn) {
    const home = homedir();
    const project = request.project.replace(/^project-/, "");
    const env = {
        HOME: home,
        PATH: `${home}/.local/bin:/usr/bin:/bin`,
        LOGIN_USER: `bw://${request.host}#username`,
        LOGIN_PASS: `bw://${request.host}#password`,
        LOGIN_URI: `bw://${request.host}#uri`,
    };
    const args = [
        "run",
        "--agent", `${request.harness} · ${project} (${request.source})`,
        "--reason", `Sign in to ${request.host} in project Chrome`,
        "--timeout", String(APPROVAL_TIMEOUT),
        "--", process.execPath, SELF, "worker",
    ];
    return new Promise((resolve) => {
        const child = spawnFn(`${home}/.local/bin/aac-touchid`, args, { env, stdio: ["pipe", "pipe", "ignore"], cwd: home });
        let out = "";
        child.stdout.on("data", (chunk) => {
            if (out.length < 256) out += chunk;
        });
        child.on("error", () => resolve("unavailable"));
        child.on("close", (code) => {
            const word = out.trim().split(/\s+/)[0];
            if (STATUSES.has(word)) resolve(word);
            else resolve(code === 4 ? "not_approved" : "unavailable");
        });
        child.stdin.on("error", () => {});
        child.stdin.end(JSON.stringify(worker) + "\n");
    });
}

async function readContext(limit = 8192) {
    let text = "";
    for await (const chunk of process.stdin) {
        text += chunk;
        if (text.length > limit) throw new Status("unavailable");
    }
    const ctx = JSON.parse(text);
    if (!ctx || typeof ctx !== "object" || typeof ctx.ws !== "string" || !/^ws:\/\/127\.0\.0\.1:\d+\/devtools\/browser\/[\w-]+$/.test(ctx.ws)) {
        throw new Status("unavailable");
    }
    return ctx;
}

async function main(mode) {
    let status = "unknown";
    try {
        const ctx = await readContext();
        if (mode === "prepare") status = await runPrepare(ctx, { connect: connectCdp, approve: approveWithTouchId });
        else if (mode === "worker") status = await runWorker(process.env, ctx, { connect: connectCdp });
    } catch (e) {
        status = e instanceof Status ? e.status : "unknown";
    }
    process.stdout.write((STATUSES.has(status) ? status : "unknown") + "\n");
    process.exit(0);
}

let entry = "";
try {
    entry = process.argv[1] ? realpathSync(process.argv[1]) : "";
} catch {}
if (entry && entry === realpathSync(SELF)) main(process.argv[2]);
