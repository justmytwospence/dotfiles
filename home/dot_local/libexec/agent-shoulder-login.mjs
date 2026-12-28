// agent-shoulder-login.mjs: sign a project's agent Chrome in to one site with a Bitwarden login
// the user approves with Touch ID (Macs only; agent-shoulder runs it, docs/agents.md "Browsers").
//
//   node agent-shoulder-login.mjs prepare   (context JSON on stdin, one status word on stdout)
//
// prepare opens a background window of the shared agent Chrome that no agent shares, loads the
// login page there and finds its first step (a username, or a username and password) in the main frame or
// a same-site child frame, then runs `aac-touchid run` with bw:// references to exactly that
// host's username, password and URI. aac-touchid starts this file again as `worker`, with the
// approved values in its environment: the worker checks the item's URI is the page's own site,
// re-attaches to the same tab and document, fills that first step in an isolated world and
// submits it, then follows the site through at most a few more steps (a password on a later
// page, a one-time code), each found afresh in a same-site frame and sent at most once. A code
// is asked for in one more approval: the worker runs `aac-touchid run` again with only
// bw://<host>#totp, and that child (`code`) fills the code itself, so it never passes through
// the worker. The window comes to the front only for a step the user must do. Nothing but a status word leaves any of these processes: never a credential, a
// page's text or an error from the page.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { realpathSync } from "node:fs";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

export const STATUSES = new Set(["submitted", "manual_required", "not_approved", "origin_mismatch", "unavailable", "unknown"]);
export const PRODUCTION = Object.freeze({ scheme: "https:", port: "", checkHost: true });
// poll: how often a page is read while it changes; settle: how long one step may take to change
// it; flow: the worker's whole sign-in (approval time for a code excluded); total: everything from
// prepare on, inside agent-shoulder's own LOGIN_TIMEOUT (480 s).
export const TIMING = Object.freeze({ poll: 500, settle: 15_000, flow: 90_000, total: 470_000 });
const STEP_TIMEOUT = 15_000;
const LOAD_TIMEOUT = 30_000;
const APPROVAL_TIMEOUT = 240;
const CODE_APPROVAL_TIMEOUT = 120;
const MAX_STEPS = 6;
const ORDER = { identifier: 0, password: 1, code: 2 };
const SELF = fileURLToPath(import.meta.url);

export class Status extends Error {
    constructor(status) {
        super(status);
        this.status = STATUSES.has(status) ? status : "unknown";
    }
}

const LABEL = /^(?!-)[a-z0-9-]{1,63}(?<!-)$/;
const BLOCKED = ["google.com", "gmail.com", "googleusercontent.com", "youtube.com"];
// Second-level labels under a two-letter country code that are public suffixes (co.uk, com.au).
const SECOND_LEVEL = new Set(["co", "com", "net", "org", "gov", "edu", "ac", "ne", "or"]);
// Hosting parents whose subdomains belong to different people: same-site means the exact host.
const SHARED_HOSTING = [
    "github.io", "vercel.app", "netlify.app", "pages.dev", "workers.dev", "herokuapp.com", "web.app", "firebaseapp.com",
    "appspot.com", "cloudfront.net", "amazonaws.com", "azurewebsites.net", "onrender.com", "fly.dev", "glitch.me", "repl.co",
    "ngrok.io", "ngrok-free.app",
];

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

// A host's registrable domain without the public suffix list: its last two labels, or three under
// a two-letter country code with a generic second level (example.co.uk). null for an IP, a bare
// suffix or anything that is not a DNS name.
export function registrableDomain(host) {
    if (typeof host !== "string") return null;
    const labels = host.toLowerCase().split(".");
    if (labels.length < 2 || !labels.every((l) => LABEL.test(l)) || /^[0-9]+$/.test(labels.at(-1))) return null;
    const n = labels.at(-1).length === 2 && SECOND_LEVEL.has(labels.at(-2)) ? 3 : 2;
    return labels.length >= n ? labels.slice(-n).join(".") : null;
}

function sharedHosting(h) {
    return SHARED_HOSTING.some((s) => h === s || h.endsWith("." + s));
}

// Whether two hosts are one site: the same host, or the same registrable domain outside shared
// hosting parents (where only the exact host counts).
export function sameSite(a, b) {
    if (typeof a !== "string" || typeof b !== "string" || !a || !b) return false;
    const x = a.toLowerCase();
    const y = b.toLowerCase();
    if (x === y) return true;
    if (sharedHosting(x) || sharedHosting(y)) return false;
    const site = registrableDomain(x);
    return !!site && site === registrableDomain(y);
}

function parse(url) {
    try {
        return new URL(url);
    } catch {
        return null;
    }
}

// The origin a policy allows for host: https on the default port in production, no credentials.
function exact(u, host, policy) {
    return !!u && u.protocol === policy.scheme && u.hostname === host && u.port === policy.port && !u.username && !u.password;
}

// The same, for any host of host's site.
function siteUrl(u, host, policy) {
    return !!u && u.protocol === policy.scheme && u.port === policy.port && !u.username && !u.password && sameSite(u.hostname, host);
}

// The login page to open: the agent's current tab, only when it is the host's own origin with no
// query or fragment (a one-time token there would be replayed).
export function vetUrl(url, host, policy = PRODUCTION) {
    const u = parse(url);
    return exact(u, host, policy) && !u.search && !u.hash ? u.href : null;
}

// The vault item's URI, as Bitwarden returned it: https, no credentials, and the page's site.
export function sameSiteUri(uri, host, policy = PRODUCTION) {
    return siteUrl(parse(uri), host, policy);
}

// Runs in one frame of the page, in an isolated world (Runtime.callFunctionOn; its arguments are
// values, never source). inspect: the frame's sign-in step, if any: its kind (identifier,
// password, code or done), a fingerprint of its fields and how it is sent, the form's action
// (checked in Node) and whether its field is ready to fill. step: the same step, unchanged and
// ready, filled with the values it needs and sent once. A form is sent whatever its method (most
// single-page sign-ins have none and handle the submit event themselves), but a submission that
// would still navigate natively with GET (or close a dialog) after every handler of the page has
// run is cancelled by a listener on window, installed before the submit and removed right after:
// credentials never land in a URL. That step comes back as `submitted` with `cancelled: true`.
// It returns statuses, never page content (a button's own caption is read only to recognise it).
export async function pageLogin(mode, expected, username, password, code) {
    const out = (status, extra) => Object.assign({ status }, extra || {});
    try {
        const SUBMIT = /continue|next|sign ?in|log ?in|submit|verify/i;
        const ELSEWHERE = /passkey|security key|\bwith\b|\bsso\b|single sign|sign ?up|create|register|forgot|reset|cancel|back/i;
        const USER = /user|email|login|account|apple.?id|identifier/i;
        const CODE = /code|otp|totp|2fa|mfa|verification|token/i;
        const CAPTCHA = /captcha|challenges\.cloudflare\.com|turnstile|arkoselabs|funcaptcha/i;
        const attr = (el, name) => el.getAttribute(name) || "";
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
        const usable = (el) => !el.disabled && !el.readOnly && onTop(el);
        const isInput = (el, types) => el.tagName === "INPUT" && types.includes(el.type);
        const describe = (el) => [el.name, el.id, attr(el, "aria-label"), attr(el, "placeholder")].join(" ");
        const auto = (el) => attr(el, "autocomplete").toLowerCase();
        const caption = (el) => [attr(el, "aria-label"), el.tagName === "INPUT" ? el.value : el.textContent].join(" ");
        const ident = (el) => (el ? [el.tagName, el.type, el.name, el.id].join("/") : "");
        const looksUser = (el) => isInput(el, ["text", "email", "tel"]) && (el.type === "email" || /\b(username|email)\b/.test(auto(el)) || USER.test(describe(el)));

        const frames = Array.from(document.querySelectorAll("iframe"));
        if (frames.some((f) => visible(f) && CAPTCHA.test(attr(f, "src")) && !/size=invisible/.test(attr(f, "src")))) return out("manual_required");
        const shown = Array.from(document.querySelectorAll("input")).filter((el) => el.type !== "hidden" && visible(el));
        const passwords = shown.filter((el) => el.type === "password");
        let kind = "done";
        let field = null;
        let user = null;
        if (passwords.length > 1) return out("manual_required");
        if (passwords.length === 1) {
            field = passwords[0];
            if (/new-password/.test(auto(field))) return out("manual_required");
            kind = "password";
            const users = shown.filter((el) => (field.form ? el.form === field.form && isInput(el, ["text", "email", "tel"]) : looksUser(el)));
            if (users.length > 1) return out("manual_required");
            user = users[0] || null;
        } else {
            // Split boxes (Apple's six-digit device code) are for the user.
            if (shown.filter((el) => el.maxLength === 1 && isInput(el, ["text", "tel", "number"])).length >= 4) return out("manual_required");
            const codes = shown.filter(
                (el) => /one-time-code/.test(auto(el)) || (isInput(el, ["text", "tel", "number"]) && ((el.maxLength > 0 && el.maxLength <= 8) || attr(el, "inputmode") === "numeric") && CODE.test(describe(el))),
            );
            const users = shown.filter(looksUser);
            if (codes.length > 1) return out("manual_required");
            if (codes.length === 1) {
                field = codes[0];
                kind = "code";
                if (field.maxLength > 0 && field.maxLength < 6) return out("manual_required");
            } else if (users.length > 1) {
                return out("manual_required");
            } else if (users.length === 1) {
                field = users[0];
                kind = "identifier";
            }
        }
        if (kind === "done") return mode === "inspect" ? out("ok", { kind, fingerprint: JSON.stringify([location.href, kind]), action: "", ready: true }) : out("unknown");

        // How the step is sent: its form's one submit button (or the form itself when it has
        // none), else the frame's one Continue/Next/Sign in button, else Enter on the field.
        const form = field.form;
        const mine = [field, user].filter(Boolean);
        let route;
        let button = null;
        let action = "";
        let method = "";
        if (form) {
            for (const el of Array.from(form.elements)) {
                if (mine.includes(el) || el.type === "hidden" || ["BUTTON", "FIELDSET", "OUTPUT", "OBJECT"].includes(el.tagName) || !visible(el)) continue;
                if (isInput(el, ["checkbox"]) && !el.required) continue;
                if (isInput(el, ["submit", "image", "button", "reset"])) continue;
                return out("manual_required");
            }
            const submits = Array.from(document.querySelectorAll("button, input[type='submit'], input[type='image']"))
                .filter((el) => el.form === form && (el.type === "submit" || el.type === "image") && visible(el));
            // Several (a show-password toggle is a submit button too): the one that reads as one.
            const picks = submits.length > 1 ? submits.filter((el) => SUBMIT.test(caption(el)) && !ELSEWHERE.test(caption(el))) : submits;
            if (picks.length !== Math.min(submits.length, 1)) return out("manual_required");
            button = picks[0] || null;
            route = button ? "form-button" : "form";
            method = ((button && attr(button, "formmethod")) || attr(form, "method") || "get").toLowerCase();
            const to = new URL((button && attr(button, "formaction")) || attr(form, "action") || location.href, location.href);
            const target = (button && attr(button, "formtarget")) || attr(form, "target") || "";
            if (to.protocol !== "https:" && to.protocol !== "http:") return out("origin_mismatch");
            if (target && target !== "_self") return out("manual_required");
            action = to.href;
        } else {
            let picks = Array.from(document.querySelectorAll("button, input[type='submit'], input[type='button'], [role='button']"))
                .filter((el) => visible(el) && SUBMIT.test(caption(el)) && !ELSEWHERE.test(caption(el)));
            picks = picks.filter((el) => !picks.some((o) => o !== el && el.contains(o)));
            if (picks.length > 1) return out("manual_required");
            button = picks[0] || null;
            route = button ? "click" : "enter";
        }
        const fingerprint = JSON.stringify([location.href, kind, ident(field), ident(user), form ? form.elements.length : -1, route, ident(button), action, method]);
        const ready = usable(field) && !field.value;
        if (mode === "inspect") return out("ok", { kind, fingerprint, action, ready });
        if (mode !== "step" || fingerprint !== expected || !ready) return out("unknown");

        const fills = [];
        if (kind === "identifier") fills.push([field, username]);
        else if (kind === "password") {
            if (user && !user.value && usable(user)) fills.push([user, username]);
            fills.push([field, password]);
        } else fills.push([field, code]);
        if (fills.some(([, value]) => typeof value !== "string" || !value)) return out("unavailable");
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
        for (const [el, value] of fills) {
            el.focus();
            setter.call(el, value);
            el.dispatchEvent(new Event("input", { bubbles: true }));
            el.dispatchEvent(new Event("change", { bubbles: true }));
        }
        if (button) {
            // Many sites enable their button only once the field holds something.
            const enabled = () => !button.disabled && attr(button, "aria-disabled") !== "true";
            for (let i = 0; i < 40 && !enabled(); i++) await new Promise((resolve) => setTimeout(resolve, 50));
            if (!enabled() || !button.isConnected || !visible(button) || !onTop(button)) return out("manual_required");
        }
        let cancelled = false;
        if (route === "form-button" || route === "form") {
            // Bubbling phase on window: after the form's own handlers and delegated ones on
            // document. A submission nobody prevented that is not an explicit POST would navigate
            // with the fields in the URL (GET, the default and any unknown value) or only close a
            // dialog: it is stopped here, and the step is reported as not carried out.
            const guard = (e) => {
                if (e.target !== form || e.defaultPrevented) return;
                const sent = ((e.submitter && attr(e.submitter, "formmethod")) || attr(form, "method")).toLowerCase();
                if (sent === "post") return;
                cancelled = true;
                e.preventDefault();
            };
            window.addEventListener("submit", guard);
            try {
                // A click runs the button's own handlers (many sites wire sign-in there), then
                // submits the form synchronously, inside the guard.
                if (button) button.click();
                else form.requestSubmit();
            } finally {
                window.removeEventListener("submit", guard);
            }
        } else if (route === "click") button.click();
        else {
            for (const type of ["keydown", "keypress", "keyup"]) {
                field.dispatchEvent(new KeyboardEvent(type, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true }));
            }
        }
        return out("submitted", cancelled ? { cancelled: true } : {});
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

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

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

// pageLogin in one frame, in an isolated world of its own (one per document, kept in `worlds`).
async function callInPage(cdp, sessionId, frame, args, worlds) {
    const key = frame.id + " " + frame.loaderId;
    let contextId = worlds.get(key);
    if (!contextId) {
        const world = await cdp.send("Page.createIsolatedWorld", { frameId: frame.id, worldName: "agent-shoulder-" + randomBytes(8).toString("hex") }, sessionId);
        contextId = world.executionContextId;
        worlds.set(key, contextId);
    }
    let r;
    try {
        r = await cdp.send(
            "Runtime.callFunctionOn",
            {
                functionDeclaration: PAGE_LOGIN,
                executionContextId: contextId,
                arguments: args.map((value) => ({ value })),
                returnByValue: true,
                awaitPromise: true,
                silent: true,
            },
            sessionId,
        );
    } catch (e) {
        worlds.delete(key);
        throw e;
    }
    const value = !r.exceptionDetails && r.result && r.result.value;
    return value && typeof value.status === "string" ? value : { status: "unknown" };
}

function frameAllowed(frame, host, policy) {
    if (!frame || !siteUrl(parse(frame.url), host, policy)) return false;
    return policy.scheme !== "https:" || frame.secureContextType === "Secure";
}

// The main frame and its same-site descendants (a frame under a refused one is refused too).
function allowedFrames(node, host, policy, out = []) {
    if (!node || !frameAllowed(node.frame, host, policy)) return out;
    out.push(node.frame);
    for (const child of node.childFrames || []) allowedFrames(child, host, policy, out);
    return out;
}

// The page's current step across its allowed frames: {status: "ok", kind, frame, fingerprint,
// ready, main}, "offsite" when the main frame has left the site, or the refusal one frame gave.
async function readPage(cdp, sessionId, host, policy, worlds) {
    const { frameTree } = await cdp.send("Page.getFrameTree", {}, sessionId);
    const main = frameTree && frameTree.frame;
    if (!frameAllowed(main, host, policy)) return { status: "offsite", main };
    const steps = [];
    const refusals = new Set();
    for (const frame of allowedFrames(frameTree, host, policy)) {
        const r = await callInPage(cdp, sessionId, frame, ["inspect", "", "", "", ""], worlds);
        if (r.status !== "ok" || !(r.kind in ORDER || r.kind === "done")) refusals.add(STATUSES.has(r.status) ? r.status : "unknown");
        else if (r.kind !== "done" && r.action && !siteUrl(parse(r.action), host, policy)) refusals.add("origin_mismatch");
        else if (r.kind !== "done") steps.push({ status: "ok", kind: r.kind, fingerprint: String(r.fingerprint), ready: r.ready === true, frame, main });
    }
    for (const status of ["origin_mismatch", "manual_required", "unknown", "unavailable"]) {
        if (refusals.has(status)) return { status, main };
    }
    if (steps.length > 1) return { status: "manual_required", main };
    return steps[0] || { status: "ok", kind: "done", fingerprint: "done", ready: true, frame: main, main };
}

const signature = (r) => JSON.stringify([r.status, r.main && r.main.loaderId, r.kind, r.frame && r.frame.id, r.frame && r.frame.loaderId, r.fingerprint, r.ready]);

function pinOf(step) {
    return { frameId: step.main.id, loaderId: step.main.loaderId, stepFrameId: step.frame.id, stepLoaderId: step.frame.loaderId, fingerprint: step.fingerprint };
}

// Whether a reading is exactly the step prepare (or the worker) pinned: same main document,
// same frame and document, same fields, ready to fill.
function matchesPin(r, pin) {
    return (
        r.status === "ok" && r.kind !== "done" && r.ready && r.main.id === pin.frameId && r.main.loaderId === pin.loaderId &&
        r.frame.id === pin.stepFrameId && r.frame.loaderId === pin.stepLoaderId && r.fingerprint === pin.fingerprint
    );
}

function sameStep(r, acted) {
    return r.status === "ok" && r.kind !== "done" && r.frame.id === acted.frame.id && r.frame.loaderId === acted.frame.loaderId && r.fingerprint === acted.fingerprint;
}

// prepare's first step: polled until it is a ready username or password step, or a refusal, read
// the same twice in a row (a page still building itself is not judged). At the end of `settle`
// anything else is for the user.
async function firstStep(read, timing) {
    const until = Date.now() + timing.settle;
    let prev = "";
    let last = { status: "unknown" };
    for (;;) {
        let r;
        try {
            r = await read();
        } catch {
            r = { status: "unknown" };
        }
        if (r.status === "offsite") return r;
        const sig = signature(r);
        if (sig === prev) {
            if (r.status === "ok" && (r.kind === "identifier" || r.kind === "password") && r.ready) return r;
            if (r.status === "origin_mismatch" || r.status === "manual_required") return r;
            if (r.status === "ok" && r.kind === "code") return { status: "manual_required" };
        }
        prev = sig;
        last = r;
        if (Date.now() >= until) return last.status === "ok" ? { status: "manual_required" } : last;
        await sleep(timing.poll);
    }
}

// After a step: the page's next state once it has changed (a new step, done or a refusal, read
// the same twice in a row), or null when it has not by `until`. The step just sent, a step not
// yet ready and a frame mid-navigation count as unchanged.
async function settle(read, acted, until, poll) {
    let prev = "";
    while (Date.now() < until) {
        await sleep(poll);
        let r;
        try {
            r = await read();
        } catch {
            prev = "";
            continue;
        }
        if (r.status === "unknown" || sameStep(r, acted) || (r.status === "ok" && !r.ready)) {
            prev = "";
            continue;
        }
        const sig = signature(r);
        if (sig === prev) return r;
        prev = sig;
    }
    return null;
}

// prepare: open and check the login page in a private tab, then ask for the login. ctx: {ws, host,
// url, project, source, harness}. deps: {connect, approve, timing?}. Returns a status.
export async function runPrepare(ctx, deps, policy = PRODUCTION) {
    const host = policy.checkHost ? checkHost(ctx.host) : ctx.host;
    const url = vetUrl(ctx.url, host, policy);
    if (!url) return "origin_mismatch";
    const timing = { ...TIMING, ...(deps.timing || {}) };
    const deadline = Date.now() + timing.total;
    const cdp = await deps.connect(ctx.ws);
    let targetId;
    let keep = false;
    try {
        ({ targetId } = await cdp.send("Target.createTarget", { url: "about:blank", newWindow: true, background: true }));
        const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
        await cdp.send("Page.enable", {}, sessionId);
        const loaded = waitEvent(cdp, (m) => m.sessionId === sessionId && m.method === "Page.loadEventFired", LOAD_TIMEOUT);
        loaded.catch(() => {});
        const nav = await cdp.send("Page.navigate", { url }, sessionId);
        if (nav.errorText) return "unavailable";
        await loaded;
        const { frameTree } = await cdp.send("Page.getFrameTree", {}, sessionId);
        if (!frameAllowed(frameTree && frameTree.frame, host, policy)) return "origin_mismatch";
        const worlds = new Map();
        const found = await firstStep(() => readPage(cdp, sessionId, host, policy, worlds), timing);
        if (found.status !== "ok") {
            keep = found.status === "manual_required"; // the user signs in there
            if (keep) await cdp.send("Target.activateTarget", { targetId }).catch(() => {});
            if (found.status === "offsite") return "origin_mismatch";
            return STATUSES.has(found.status) ? found.status : "unknown";
        }
        await cdp.send("Target.detachFromTarget", { sessionId });
        const answer = await deps.approve(
            { ws: ctx.ws, targetId, host, ...pinOf(found), deadline, project: ctx.project, source: ctx.source, harness: ctx.harness },
            { host, project: ctx.project, source: ctx.source, harness: ctx.harness },
        );
        const status = STATUSES.has(answer) ? answer : "unknown";
        // The worker closed the tab when the site asked for nothing more, or left it (in front, if the user has a step to do).
        keep = status === "submitted" || status === "manual_required" || status === "unknown";
        return status;
    } finally {
        if (targetId && !keep) await cdp.send("Target.closeTarget", { targetId }).catch(() => {});
        cdp.close();
    }
}

// worker: runs under aac-touchid with the approved login in env (LOGIN_USER, LOGIN_PASS,
// LOGIN_URI), which it removes at once. ctx: what prepare pinned. deps: {connect, approveCode?,
// timing?}. Returns a status: `submitted` once the password step was sent.
export async function runWorker(env, ctx, deps, policy = PRODUCTION) {
    let user = env.LOGIN_USER;
    let pass = env.LOGIN_PASS;
    const uri = env.LOGIN_URI;
    delete env.LOGIN_USER;
    delete env.LOGIN_PASS;
    delete env.LOGIN_URI;
    if (!user || !pass) return "unavailable";
    const host = policy.checkHost ? checkHost(ctx.host) : ctx.host;
    if (!sameSiteUri(uri, host, policy)) return "origin_mismatch";
    const timing = { ...TIMING, ...(deps.timing || {}) };
    const deadline = Math.min(Number(ctx.deadline) || Infinity, Date.now() + timing.total);
    const cdp = await deps.connect(ctx.ws);
    const tab = (method) => cdp.send(method, { targetId: ctx.targetId }).catch(() => {});
    try {
        const { sessionId } = await cdp.send("Target.attachToTarget", { targetId: ctx.targetId, flatten: true });
        await cdp.send("Page.enable", {}, sessionId);
        const worlds = new Map();
        const read = () => readPage(cdp, sessionId, host, policy, worlds);
        // The first step must still be the very one prepare checked: same documents, same fields.
        let step = await read();
        if (!matchesPin(step, ctx) || !(step.kind === "identifier" || step.kind === "password")) return "unknown";
        let end = Math.min(Date.now() + timing.flow, deadline);
        let sent = false; // the password step
        // Anything short of done leaves the tab, its content never read. It comes to the front only
        // for a step the user can do there (handoff), never for a refused or unknown page.
        const stop = async (status, handoff = true) => {
            if (handoff) await tab("Target.activateTarget");
            return status || (sent ? "submitted" : "manual_required");
        };
        for (let n = 1; ; n++) {
            let cancelled = false;
            if (step.kind === "code") {
                // One more approval, for the code only; a refusal or an item without one leaves
                // the code to the user. Never asked twice.
                const seconds = Math.min(CODE_APPROVAL_TIMEOUT, Math.floor((deadline - Date.now()) / 1000) - 15);
                const request = { host, project: ctx.project, source: ctx.source, harness: ctx.harness };
                if (!deps.approveCode || seconds < 20 || ![request.project, request.source, request.harness].every((s) => typeof s === "string")) return stop();
                const began = Date.now();
                const status = await Promise.resolve()
                    .then(() => deps.approveCode({ ws: ctx.ws, targetId: ctx.targetId, host, ...pinOf(step), deadline }, request, seconds))
                    .catch(() => "unavailable");
                end = Math.min(end + (Date.now() - began), deadline);
                if (status !== "submitted") {
                    // The code is the user's to type, if the page still asks for that very one.
                    const still = await read().catch(() => null);
                    return stop(undefined, still !== null && matchesPin(still, pinOf(step)));
                }
            } else {
                const values = step.kind === "identifier" ? [user, "", ""] : [user, pass, ""];
                const result = await callInPage(cdp, sessionId, step.frame, ["step", step.fingerprint, ...values], worlds).catch(() => ({ status: "unknown" }));
                if (step.kind === "password") user = pass = null;
                if (result.status !== "submitted") return stop(sent ? "submitted" : STATUSES.has(result.status) ? result.status : "unknown", result.status === "manual_required");
                cancelled = result.cancelled === true;
                if (step.kind === "password") sent = true;
            }
            const next = await settle(read, step, Math.min(end, Date.now() + timing.settle), timing.poll);
            // A GET submission the helper cancelled that changed nothing: the step did not happen.
            if (!next) return stop(cancelled ? "manual_required" : undefined);
            if (next.status === "offsite") return stop("unknown", false); // left the site: nothing more is filled
            if (next.status !== "ok") return stop(sent ? "submitted" : STATUSES.has(next.status) ? next.status : "unknown", next.status === "manual_required");
            if (next.kind === "done") {
                if (!sent) return stop("manual_required");
                await tab("Target.closeTarget");
                return "submitted";
            }
            // Steps only move forward, each once: a username or password asked again is for the user.
            if (ORDER[next.kind] <= ORDER[step.kind] || n >= MAX_STEPS || Date.now() >= end) return stop();
            if (next.kind === "code" && !sent) return stop("manual_required");
            step = next;
        }
    } finally {
        user = pass = null;
        cdp.close();
    }
}

// code: runs under the second aac-touchid with LOGIN_TOTP in env, which it removes at once.
// ctx: the code step the worker found. It fills that step, unchanged, and sends it once.
export async function runCode(env, ctx, deps, policy = PRODUCTION) {
    let code = env.LOGIN_TOTP;
    delete env.LOGIN_TOTP;
    if (typeof code !== "string" || !/^[0-9]{6,8}$/.test(code)) return "unavailable";
    const host = policy.checkHost ? checkHost(ctx.host) : ctx.host;
    const cdp = await deps.connect(ctx.ws);
    try {
        const { sessionId } = await cdp.send("Target.attachToTarget", { targetId: ctx.targetId, flatten: true });
        await cdp.send("Page.enable", {}, sessionId);
        const worlds = new Map();
        const step = await readPage(cdp, sessionId, host, policy, worlds);
        if (!matchesPin(step, ctx) || step.kind !== "code") return "unknown";
        const result = await callInPage(cdp, sessionId, step.frame, ["step", step.fingerprint, "", "", code], worlds);
        if (result.status === "submitted" && result.cancelled === true) return "manual_required";
        return STATUSES.has(result.status) ? result.status : "unknown";
    } finally {
        code = null;
        cdp.close();
    }
}

// The installed aac-touchid with this file as its command (`mode`), a minimal environment
// (aac-touchid fills every bw:// reference it inherits) and the pinned context on stdin. Its exit
// 4 is a refusal; the command's own status word wins when it ran.
function touchId(refs, mode, pin, request, seconds, spawnFn) {
    const home = homedir();
    const project = request.project.replace(/^project-/, "");
    const env = { HOME: home, PATH: `${home}/.local/bin:/usr/bin:/bin`, ...refs };
    const args = [
        "run",
        // The source first: aac-touchid drops parentheses and cuts this at 40 characters.
        "--agent", `${request.source} · ${request.harness} · ${project}`,
        "--reason", `Sign in to ${request.host} in the shared agent Chrome`,
        "--timeout", String(seconds),
        "--", process.execPath, SELF, mode,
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
        child.stdin.end(JSON.stringify(pin) + "\n");
    });
}

// The first approval: one host's username, password and URI, for the worker.
export function approveWithTouchId(worker, request, spawnFn = spawn) {
    const refs = { LOGIN_USER: `bw://${request.host}#username`, LOGIN_PASS: `bw://${request.host}#password`, LOGIN_URI: `bw://${request.host}#uri` };
    return touchId(refs, "worker", worker, request, APPROVAL_TIMEOUT, spawnFn);
}

// The second, only when the site asks for a one-time code: that host's TOTP, for `code`.
export function approveCodeWithTouchId(pin, request, seconds, spawnFn = spawn) {
    return touchId({ LOGIN_TOTP: `bw://${request.host}#totp` }, "code", pin, request, seconds, spawnFn);
}

async function readContext(limit = 16384) {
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
        else if (mode === "worker") status = await runWorker(process.env, ctx, { connect: connectCdp, approveCode: approveCodeWithTouchId });
        else if (mode === "code") status = await runCode(process.env, ctx, { connect: connectCdp });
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
