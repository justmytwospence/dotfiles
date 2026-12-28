// node --test home/lib/test_agent_shoulder_login.mjs (run by test_agent_shoulder.py): the Mac
// login helper with fake CDP and approval transports, a small fake DOM for the page routine, and
// synthetic credentials only.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { EventEmitter } from "node:events";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { PassThrough } from "node:stream";
import test from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import {
    PRODUCTION,
    STATUSES,
    approveCodeWithTouchId,
    approveWithTouchId,
    checkHost,
    pageLogin,
    registrableDomain,
    runCode,
    runPrepare,
    runWorker,
    sameSite,
    sameSiteUri,
    vetUrl,
} from "../dot_local/libexec/agent-shoulder-login.mjs";

const HELPER = fileURLToPath(new URL("../dot_local/libexec/agent-shoulder-login.mjs", import.meta.url));
// Fresh synthetic values each run: never a real credential.
const SECRET = "synthetic-" + randomBytes(8).toString("hex");
const TOTP = String(100000 + (randomBytes(3).readUIntBE(0, 3) % 900000));
const WS = "ws://127.0.0.1:9222/devtools/browser/abc";
const FAST = { poll: 1, settle: 100, flow: 3000, total: 200_000 };

// --- a fake browser -----------------------------------------------------------------------------
// The page is a little state machine. A state is {main, children, pages, next, result}: the main
// frame and child frames ({id, loaderId, url, secureContextType}), what inspect returns in each
// frame id (frames not listed read as done), and the state a sent step moves to.
const frame = (id, loaderId, url, extra) => ({ id, loaderId, url, secureContextType: "Secure", ...extra });
const stepIn = (kind, fingerprint, extra) => ({ status: "ok", kind, fingerprint, action: "", ready: true, ...extra });
const MAIN = frame("F1", "L1", "https://example.com/login");

function fakeBrowser(states, { start = "login", navError = "" } = {}) {
    let state = start;
    const calls = [];
    const steps = [];
    const worlds = new Map();
    const listeners = new Set();
    const emit = (msg) => setImmediate(() => listeners.forEach((fn) => fn(msg)));
    const tree = (s) => ({ frame: s.main, childFrames: (s.children || []).map((c) => ({ frame: c, childFrames: [] })) });
    const cdp = {
        calls,
        steps,
        closed: false,
        get state() {
            return state;
        },
        async send(method, params = {}, sessionId) {
            calls.push({ method, params, sessionId });
            const s = states[state];
            switch (method) {
                case "Target.createTarget":
                    return { targetId: "T1" };
                case "Target.attachToTarget":
                    return { sessionId: "S1" };
                case "Page.navigate":
                    if (!navError) emit({ method: "Page.loadEventFired", sessionId, params: {} });
                    return navError ? { errorText: navError } : { frameId: "F1", loaderId: "L1" };
                case "Page.getFrameTree":
                    return { frameTree: tree(s) };
                case "Page.createIsolatedWorld": {
                    const id = worlds.size + 1;
                    worlds.set(id, params.frameId);
                    return { executionContextId: id };
                }
                case "Runtime.callFunctionOn": {
                    const frameId = worlds.get(params.executionContextId);
                    const [mode, expected, ...values] = params.arguments.map((a) => a.value);
                    const reading = (s.pages || {})[frameId] || stepIn("done", "done");
                    if (mode === "inspect") return { result: { value: reading } };
                    steps.push({ state, frameId, expected, values });
                    if (expected !== reading.fingerprint || !reading.ready) return { result: { value: { status: "unknown" } } };
                    const status = s.result || "submitted";
                    if (status === "submitted" && s.next) state = s.next;
                    return { result: { value: s.cancelled && status === "submitted" ? { status, cancelled: true } : { status } } };
                }
                default:
                    return {};
            }
        },
        on(fn) {
            listeners.add(fn);
            return () => listeners.delete(fn);
        },
        close() {
            cdp.closed = true;
        },
    };
    return cdp;
}

// One plain page: username and password together, then signed in.
const PLAIN = {
    login: { main: MAIN, pages: { F1: stepIn("password", "FP", { action: "https://example.com/session" }) }, next: "home" },
    home: { main: frame("F1", "L2", "https://example.com/home") },
};
// Apple: account.apple.com embeds the form from idmsa.apple.com; username first, then the
// password on the same document, then a code.
const APPLE_MAIN = frame("A1", "AL1", "https://account.apple.com/sign-in");
const IDMSA = frame("I1", "IL1", "https://idmsa.apple.com/appleauth/auth/authorize/signin");
const APPLE = {
    login: { main: APPLE_MAIN, children: [IDMSA], pages: { I1: stepIn("identifier", "ID") }, next: "password" },
    password: { main: APPLE_MAIN, children: [IDMSA], pages: { I1: stepIn("password", "PW") }, next: "code" },
    code: { main: APPLE_MAIN, children: [IDMSA], pages: { I1: stepIn("code", "CODE") }, next: "home" },
    home: { main: frame("A1", "AL2", "https://account.apple.com/account/manage") },
};

const CTX = { ws: WS, host: "example.com", url: "https://example.com/login", project: "project-demo", source: "NUC", harness: "pi" };
const REQUEST = { host: "example.com", project: "project-demo", source: "NUC", harness: "pi" };
const PIN = { frameId: "F1", loaderId: "L1", stepFrameId: "F1", stepLoaderId: "L1", fingerprint: "FP" };
const PINNED = { ws: WS, targetId: "T1", host: "example.com", ...PIN, project: "project-demo", source: "NUC", harness: "pi" };
const APPLE_PINNED = { ...PINNED, host: "account.apple.com", frameId: "A1", loaderId: "AL1", stepFrameId: "I1", stepLoaderId: "IL1", fingerprint: "ID" };
const LOGIN = { LOGIN_USER: "ada@example.com", LOGIN_PASS: SECRET, LOGIN_URI: "https://example.com/" };
const APPLE_LOGIN = { LOGIN_USER: "ada@example.com", LOGIN_PASS: SECRET, LOGIN_URI: "https://appleid.apple.com/" };

const worker = (env, pin, cdp, extra = {}) => runWorker(env, pin, { connect: async () => cdp, timing: FAST, ...extra });
const methods = (cdp) => cdp.calls.map((c) => c.method);
const closed = (cdp) => methods(cdp).includes("Target.closeTarget");
const raised = (cdp) => methods(cdp).filter((m) => m === "Target.activateTarget").length;
const activated = (cdp) => raised(cdp) > 0;
const noSecretOutsideSteps = (cdp) => {
    for (const c of cdp.calls) {
        const isStep = c.method === "Runtime.callFunctionOn" && c.params.arguments[0].value === "step";
        if (!isStep) assert.ok(!JSON.stringify(c).includes(SECRET), c.method);
    }
};

// --- sites, hosts and URLs ----------------------------------------------------------------------

test("same-site: registrable domains without a suffix list, shared hosting exact only", () => {
    for (const [a, b] of [
        ["apple.com", "idmsa.apple.com"],
        ["account.apple.com", "idmsa.apple.com"],
        ["a.example.co.uk", "b.example.co.uk"],
        ["example.co.uk", "login.example.co.uk"],
        ["vercel.com", "api.vercel.com"],
        ["x.github.io", "x.github.io"],
        ["Example.COM", "example.com"],
    ]) {
        assert.ok(sameSite(a, b), `${a} ~ ${b}`);
    }
    for (const [a, b] of [
        ["evil.github.io", "x.github.io"],
        ["foo.co.uk", "bar.co.uk"],
        ["evil.vercel.app", "mine.vercel.app"],
        ["a.ngrok-free.app", "b.ngrok-free.app"],
        ["bucket.s3.amazonaws.com", "other.s3.amazonaws.com"],
        ["example.com", "example.com.evil"],
        ["example.com", "evilexample.com"],
        ["apple.com", "apple.co"],
        ["127.0.0.1", "0.0.1"],
        ["example.com", ""],
    ]) {
        assert.ok(!sameSite(a, b), `${a} !~ ${b}`);
    }
    assert.equal(registrableDomain("idmsa.apple.com"), "apple.com");
    assert.equal(registrableDomain("a.example.co.uk"), "example.co.uk");
    assert.equal(registrableDomain("shop.example.com.au"), "example.com.au");
    assert.equal(registrableDomain("a.example.de"), "example.de");
    assert.equal(registrableDomain("co.uk"), null);
    assert.equal(registrableDomain("127.0.0.1"), null);
});

test("hosts, login pages and item URIs", () => {
    assert.equal(checkHost("Example.COM"), "example.com");
    for (const bad of ["localhost", "127.0.0.1", "1.2.3.4", "a..b", "-a.com", "xn--bcher-kva.example", "ex ample.com", "*.example.com", "example.com:443", "bw://x", "a".repeat(64) + ".com", "exämple.com"]) {
        assert.throws(() => checkHost(bad), (e) => e.status === "unavailable", bad);
    }
    for (const google of ["google.com", "accounts.google.com", "gmail.com", "mail.google.com", "youtube.com", "www.youtube.com"]) {
        assert.throws(() => checkHost(google), (e) => e.status === "manual_required", google);
    }
    assert.equal(vetUrl("https://example.com/login", "example.com"), "https://example.com/login");
    for (const bad of ["http://example.com/login", "https://example.com:8443/", "https://u:p@example.com/", "https://example.com/?next=/x", "https://example.com/#t", "https://sub.example.com/", "https://example.com.evil/", "not a url"]) {
        assert.equal(vetUrl(bad, "example.com"), null, bad);
    }
    for (const good of ["https://example.com/login?x=1", "https://www.example.com", "https://login.example.com/"]) {
        assert.ok(sameSiteUri(good, "example.com"), good);
    }
    assert.ok(sameSiteUri("https://appleid.apple.com/", "account.apple.com"));
    assert.ok(sameSiteUri("https://mine.vercel.app/", "mine.vercel.app"));
    for (const bad of [undefined, "", "example.com", "http://example.com", "https://example.com:444", "https://evil.com/example.com", "https://example.com.evil/", "https://u:p@example.com/"]) {
        assert.ok(!sameSiteUri(bad, "example.com"), String(bad));
    }
    assert.ok(!sameSiteUri("https://evil.vercel.app/", "mine.vercel.app"));
    assert.deepEqual(PRODUCTION, { scheme: "https:", port: "", checkHost: true });
});

// --- prepare ------------------------------------------------------------------------------------

test("prepare refuses before touching Chrome when the agent's page is not the host's", async () => {
    let connected = false;
    const connect = async () => {
        connected = true;
        return fakeBrowser(PLAIN);
    };
    for (const url of ["https://evil.com/login", "https://example.com/login?token=1", "http://example.com/login"]) {
        assert.equal(await runPrepare({ ...CTX, url }, { connect, approve: async () => "submitted", timing: FAST }), "origin_mismatch");
    }
    await assert.rejects(runPrepare({ ...CTX, host: "accounts.google.com", url: "https://accounts.google.com/" }, { connect, approve: async () => "submitted" }), (e) => e.status === "manual_required");
    await assert.rejects(runPrepare({ ...CTX, host: "youtube.com", url: "https://youtube.com/" }, { connect, approve: async () => "submitted" }), (e) => e.status === "manual_required");
    assert.equal(connected, false);
});

test("prepare opens a private tab, pins the first step and asks for exactly that host", async () => {
    const cdp = fakeBrowser(PLAIN);
    let asked;
    const before = Date.now();
    const status = await runPrepare(CTX, {
        connect: async () => cdp,
        approve: async (pin, request) => {
            asked = { pin, request };
            return "submitted";
        },
        timing: FAST,
    });
    assert.equal(status, "submitted");
    const { deadline, ...pin } = asked.pin;
    assert.deepEqual(pin, PINNED);
    assert.ok(deadline >= before + FAST.total && deadline <= Date.now() + FAST.total);
    assert.deepEqual(asked.request, REQUEST);
    assert.equal(methods(cdp)[0], "Target.createTarget");
    assert.deepEqual(cdp.calls[0].params, { url: "about:blank", newWindow: true, background: true });
    assert.ok(!methods(cdp).includes("Target.getTargets"), "never lists other tabs");
    assert.ok(!activated(cdp), "Touch ID alone: the window stays in the background");
    assert.ok(methods(cdp).includes("Target.detachFromTarget"));
    assert.ok(!closed(cdp), "a submitted tab stays for the worker to settle");
    assert.equal(cdp.steps.length, 0, "prepare fills nothing");
    for (const c of cdp.calls.filter((c) => c.method === "Runtime.callFunctionOn")) {
        assert.deepEqual(c.params.arguments, [{ value: "inspect" }, { value: "" }, { value: "" }, { value: "" }, { value: "" }]);
        assert.equal(c.params.awaitPromise, true);
    }
    assert.ok(cdp.closed);
});

test("prepare finds the form in a same-site child frame and ignores cross-site ones", async () => {
    let asked;
    const apple = fakeBrowser(APPLE);
    const ctx = { ...CTX, host: "account.apple.com", url: "https://account.apple.com/sign-in" };
    assert.equal(await runPrepare(ctx, { connect: async () => apple, approve: async (pin) => ((asked = pin), "submitted"), timing: FAST }), "submitted");
    assert.deepEqual({ ...asked, deadline: undefined }, { ...APPLE_PINNED, deadline: undefined });
    const cross = {
        login: {
            main: frame("F1", "L1", "https://example.com/login"),
            children: [
                frame("E1", "EL1", "https://evil.com/login"),
                frame("E2", "EL2", "https://login.example.com/form", { secureContextType: "InsecureAncestor" }),
                frame("E3", "EL3", "http://login.example.com/form"),
            ],
            pages: { E1: stepIn("password", "X"), E2: stepIn("password", "X"), E3: stepIn("password", "X") },
        },
    };
    const cdp = fakeBrowser(cross);
    let approved = false;
    assert.equal(await runPrepare(CTX, { connect: async () => cdp, approve: async () => ((approved = true), "submitted"), timing: FAST }), "manual_required");
    assert.equal(approved, false);
    const inspected = new Set(cdp.calls.filter((c) => c.method === "Page.createIsolatedWorld").map((c) => c.params.frameId));
    assert.deepEqual([...inspected], ["F1"], "a cross-site or insecure frame is never entered");
});

test("prepare declines anything but a supported first step and closes the tab", async () => {
    const one = (reading, extra = {}) => ({ login: { main: MAIN, pages: { F1: reading }, ...extra } });
    const cases = [
        [PLAIN, { navError: "net::ERR_CERT_AUTHORITY_INVALID" }, "unavailable", true],
        [{ login: { main: frame("F1", "L1", "https://evil.com/login") } }, {}, "origin_mismatch", true],
        [{ login: { main: { ...MAIN, secureContextType: "InsecureScheme" } } }, {}, "origin_mismatch", true],
        [one(stepIn("password", "FP", { action: "https://evil.com/session" })), {}, "origin_mismatch", true],
        [one(stepIn("password", "FP", { action: "https://login.example.com/session" })), {}, "submitted", false],
        [one({ status: "origin_mismatch" }), {}, "origin_mismatch", true],
        [one({ status: "weird" }), {}, "unknown", true],
        [one({ status: "manual_required" }), {}, "manual_required", false],
        [one(stepIn("code", "C")), {}, "manual_required", false],
        [one(stepIn("done", "done")), {}, "manual_required", false],
        [one(stepIn("password", "FP", { ready: false })), {}, "manual_required", false],
        [{ login: { main: MAIN, children: [frame("F2", "L2", "https://www.example.com/")], pages: { F1: stepIn("password", "A"), F2: stepIn("password", "B") } } }, {}, "manual_required", false],
        [{ login: { main: MAIN, children: [frame("F2", "L2", "https://www.example.com/")], pages: { F1: stepIn("password", "A"), F2: { status: "manual_required" } } } }, {}, "manual_required", false],
    ];
    for (const [states, opts, expected, closes] of cases) {
        const cdp = fakeBrowser(states, opts);
        let approved = false;
        const status = await runPrepare(CTX, { connect: async () => cdp, approve: async () => ((approved = true), "submitted"), timing: FAST });
        const label = JSON.stringify([states.login.pages, opts, states.login.main.url]);
        assert.equal(status, expected, label);
        assert.equal(approved, expected === "submitted", label);
        assert.equal(closed(cdp), closes, label);
        assert.equal(raised(cdp), expected === "manual_required" ? 1 : 0, label);
        assert.equal(cdp.steps.length, 0);
    }
    for (const refusal of ["not_approved", "origin_mismatch", "unavailable"]) {
        const cdp = fakeBrowser(PLAIN);
        assert.equal(await runPrepare(CTX, { connect: async () => cdp, approve: async () => refusal, timing: FAST }), refusal);
        assert.ok(closed(cdp) && !activated(cdp), refusal);
    }
    const cdp = fakeBrowser(PLAIN);
    assert.equal(await runPrepare(CTX, { connect: async () => cdp, approve: async () => "bogus", timing: FAST }), "unknown");
    assert.ok(!closed(cdp) && !activated(cdp), "a worker that may have acted leaves the tab");
});

// --- worker -------------------------------------------------------------------------------------

test("worker fills the pinned document, closes a done tab and drops the login from its environment", async () => {
    const cdp = fakeBrowser(PLAIN);
    const env = { ...LOGIN, OTHER: "x" };
    assert.equal(await worker(env, PINNED, cdp), "submitted");
    assert.deepEqual(env, { OTHER: "x" });
    assert.deepEqual(cdp.steps, [{ state: "login", frameId: "F1", expected: "FP", values: ["ada@example.com", SECRET, ""] }]);
    for (const c of cdp.calls.filter((c) => c.method === "Runtime.callFunctionOn")) {
        assert.ok(!c.params.functionDeclaration.includes(SECRET), "values are arguments, never source");
        assert.equal(c.params.returnByValue, true);
    }
    noSecretOutsideSteps(cdp);
    assert.ok(closed(cdp) && !activated(cdp), "a page asking for nothing more is closed, never shown");
});

test("worker follows identifier then password on a new page", async () => {
    const states = {
        login: { main: MAIN, pages: { F1: stepIn("identifier", "FP", { action: "https://example.com/lookup" }) }, next: "password" },
        password: { main: frame("F1", "L2", "https://login.example.com/password"), pages: { F1: stepIn("password", "PW", { action: "https://login.example.com/session" }) }, next: "home" },
        home: { main: frame("F1", "L3", "https://example.com/dashboard") },
    };
    const cdp = fakeBrowser(states);
    assert.equal(await worker({ ...LOGIN }, PINNED, cdp), "submitted");
    assert.deepEqual(cdp.steps.map((s) => [s.state, s.values]), [
        ["login", ["ada@example.com", "", ""]],
        ["password", ["ada@example.com", SECRET, ""]],
    ]);
    noSecretOutsideSteps(cdp);
    assert.ok(closed(cdp));
});

test("worker follows a password revealed on the same document in a same-site frame", async () => {
    const states = { ...APPLE, password: { ...APPLE.password, next: "home" } };
    const cdp = fakeBrowser(states);
    assert.equal(await worker({ ...APPLE_LOGIN }, APPLE_PINNED, cdp), "submitted");
    assert.deepEqual(cdp.steps.map((s) => [s.state, s.frameId, s.values]), [
        ["login", "I1", ["ada@example.com", "", ""]],
        ["password", "I1", ["ada@example.com", SECRET, ""]],
    ]);
    assert.ok(closed(cdp));
});

test("worker refuses a step in a cross-site frame or behind a cross-site action", async () => {
    const evilFrame = frame("E1", "EL1", "https://evil.com/password");
    const cases = [
        { ...APPLE, password: { main: APPLE_MAIN, children: [evilFrame], pages: { E1: stepIn("password", "PW") } } },
        { ...APPLE, password: { main: APPLE_MAIN, children: [IDMSA], pages: { I1: stepIn("password", "PW", { action: "https://evil.com/steal" }) } } },
    ];
    for (const states of cases) {
        const cdp = fakeBrowser(states);
        const status = await worker({ ...APPLE_LOGIN }, APPLE_PINNED, cdp);
        assert.ok(status === "manual_required" || status === "origin_mismatch", status);
        assert.equal(cdp.steps.length, 1, "only the username was sent");
        assert.ok(!JSON.stringify(cdp.calls).includes(SECRET));
        assert.ok(!closed(cdp));
        assert.equal(raised(cdp), status === "manual_required" ? 1 : 0, "a form that posts elsewhere is never shown");
    }
});

test("worker stops with unknown when navigation leaves the site", async () => {
    const away = { main: frame("F1", "L9", "https://evil.com/phish"), pages: { F1: stepIn("password", "PW") } };
    for (const states of [
        { login: { ...PLAIN.login, next: "away" }, away },
        { login: { main: MAIN, pages: { F1: stepIn("identifier", "FP") }, next: "away" }, away },
    ]) {
        const cdp = fakeBrowser(states);
        assert.equal(await worker({ ...LOGIN }, PINNED, cdp), "unknown");
        assert.equal(cdp.steps.length, 1, "nothing more is filled");
        assert.ok(!closed(cdp) && !activated(cdp), "a page off the site is never put in front of the user");
    }
});

test("worker refuses a wrong item or a changed first step without filling anything", async () => {
    const changed = (over) => ({ login: { ...PLAIN.login, ...over }, home: PLAIN.home });
    const cases = [
        [{ LOGIN_URI: "https://evil.com/" }, PLAIN, "origin_mismatch"],
        [{ LOGIN_URI: "https://example.com.evil/" }, PLAIN, "origin_mismatch"],
        [{ LOGIN_URI: "http://example.com/" }, PLAIN, "origin_mismatch"],
        [{ LOGIN_URI: undefined }, PLAIN, "origin_mismatch"],
        [{ LOGIN_PASS: "" }, PLAIN, "unavailable"],
        [{}, changed({ main: { ...MAIN, loaderId: "L9" } }), "unknown"],
        [{}, changed({ main: { ...MAIN, id: "F2" }, pages: { F2: stepIn("password", "FP") } }), "unknown"],
        [{}, changed({ main: { ...MAIN, url: "https://evil.com/" } }), "unknown"],
        [{}, changed({ pages: { F1: stepIn("password", "FP2") } }), "unknown"],
        [{}, changed({ pages: { F1: stepIn("password", "FP", { ready: false }) } }), "unknown"],
        [{}, changed({ pages: { F1: stepIn("code", "FP") } }), "unknown"],
        [{}, changed({ pages: { F1: { status: "manual_required" } } }), "unknown"],
    ];
    for (const [over, states, expected] of cases) {
        const cdp = fakeBrowser(states);
        const env = { ...LOGIN, ...over };
        assert.equal(await worker(env, PINNED, cdp), expected, JSON.stringify([over, states.login]));
        assert.ok(!("LOGIN_PASS" in env) && !("LOGIN_USER" in env));
        assert.equal(cdp.steps.length, 0, JSON.stringify([over, states.login]));
    }
    // A step in another frame than the pinned one is not the pinned step.
    const moved = { ...APPLE, login: { ...APPLE.login, children: [{ ...IDMSA, loaderId: "IL9" }] } };
    const cdp = fakeBrowser(moved);
    assert.equal(await worker({ ...APPLE_LOGIN }, APPLE_PINNED, cdp), "unknown");
    assert.equal(cdp.steps.length, 0);
});

test("worker sends each step once and leaves anything unexpected to the user", async () => {
    const cases = [
        // The same password page again (a wrong password): never sent twice.
        [{ login: { ...PLAIN.login, next: "again" }, again: { main: frame("F1", "L2", "https://example.com/login"), pages: { F1: stepIn("password", "FP") } } }, "submitted"],
        // A username asked after the password.
        [{ login: { ...PLAIN.login, next: "again" }, again: { main: frame("F1", "L2", "https://example.com/x"), pages: { F1: stepIn("identifier", "ID") } } }, "submitted"],
        // Nothing changes in time.
        [{ login: { ...PLAIN.login, next: undefined } }, "submitted"],
        // A captcha or a passkey prompt after the password.
        [{ login: { ...PLAIN.login, next: "captcha" }, captcha: { main: frame("F1", "L2", "https://example.com/x"), pages: { F1: { status: "manual_required" } } } }, "submitted"],
        // The page refuses the step.
        [{ login: { ...PLAIN.login, result: "manual_required" } }, "manual_required"],
        // An identifier step whose next page is done (a magic link): the password was never sent.
        [{ login: { main: MAIN, pages: { F1: stepIn("identifier", "FP") }, next: "home" }, home: PLAIN.home }, "manual_required"],
        // A code right after the username, before any password.
        [{ login: { main: MAIN, pages: { F1: stepIn("identifier", "FP") }, next: "code" }, code: { main: frame("F1", "L2", "https://example.com/c"), pages: { F1: stepIn("code", "C") } } }, "manual_required"],
    ];
    for (const [states, expected] of cases) {
        const cdp = fakeBrowser(states);
        let asked = false;
        assert.equal(await worker({ ...LOGIN }, PINNED, cdp, { approveCode: async () => ((asked = true), "submitted") }), expected, JSON.stringify(states));
        assert.equal(cdp.steps.length, 1, JSON.stringify(states));
        assert.equal(asked, false);
        assert.ok(!closed(cdp) && raised(cdp) === 1, "the tab comes to the front for the user, once");
    }
});

test("a one-time code comes from one more approval, filled by the code child itself", async () => {
    const cdp = fakeBrowser(APPLE);
    const approvals = [];
    const approveCode = async (pin, request, seconds) => {
        approvals.push({ pin, request, seconds });
        // What aac-touchid does: run `code` with the TOTP in its environment and the pin on stdin.
        const env = { LOGIN_TOTP: TOTP };
        const status = await runCode(env, JSON.parse(JSON.stringify(pin)), { connect: async () => cdp });
        assert.deepEqual(env, {});
        return status;
    };
    assert.equal(await worker({ ...APPLE_LOGIN }, APPLE_PINNED, cdp, { approveCode }), "submitted");
    assert.equal(approvals.length, 1);
    const { pin, request, seconds } = approvals[0];
    assert.deepEqual({ ...pin, deadline: undefined }, { ws: WS, targetId: "T1", host: "account.apple.com", frameId: "A1", loaderId: "AL1", stepFrameId: "I1", stepLoaderId: "IL1", fingerprint: "CODE", deadline: undefined });
    assert.deepEqual(request, { host: "account.apple.com", project: "project-demo", source: "NUC", harness: "pi" });
    assert.ok(seconds >= 20 && seconds <= 120);
    assert.ok(!JSON.stringify(approvals).includes(SECRET) && !JSON.stringify(approvals).includes(TOTP), "the worker never holds the code");
    assert.deepEqual(cdp.steps.map((s) => [s.state, s.values]), [
        ["login", ["ada@example.com", "", ""]],
        ["password", ["ada@example.com", SECRET, ""]],
        ["code", ["", "", TOTP]],
    ]);
    assert.ok(closed(cdp) && !activated(cdp));
});

test("without a code (declined, no TOTP, no time) the tab stays for the user and it is submitted", async () => {
    for (const answer of ["not_approved", "unavailable", "unknown", "throw"]) {
        const cdp = fakeBrowser(APPLE);
        let asked = 0;
        const approveCode = async () => {
            asked++;
            if (answer === "throw") throw new Error(SECRET);
            return answer;
        };
        assert.equal(await worker({ ...APPLE_LOGIN }, APPLE_PINNED, cdp, { approveCode }), "submitted", answer);
        assert.equal(asked, 1, "never asked twice");
        assert.equal(cdp.steps.length, 2);
        assert.ok(!closed(cdp) && raised(cdp) === 1);
    }
    // ... unless the page no longer asks for that code.
    const moved = structuredClone(APPLE);
    const gone = fakeBrowser(moved);
    const leave = async () => ((moved.code.main.url = "https://evil.com/code"), "unknown");
    assert.equal(await worker({ ...APPLE_LOGIN }, APPLE_PINNED, gone, { approveCode: leave }), "submitted");
    assert.ok(!closed(gone) && !activated(gone));
    // The code child with no usable TOTP fills nothing.
    for (const value of [undefined, "", "abc123", "12345"]) {
        const cdp = fakeBrowser({ ...APPLE, login: APPLE.code });
        const env = { LOGIN_TOTP: value };
        assert.equal(await runCode(env, { ...APPLE_PINNED, fingerprint: "CODE" }, { connect: async () => cdp }), "unavailable");
        assert.ok(!("LOGIN_TOTP" in env));
        assert.equal(cdp.steps.length, 0);
    }
    // ... nor a code step that is not the one the worker found.
    const cdp = fakeBrowser({ ...APPLE, login: APPLE.code });
    assert.equal(await runCode({ LOGIN_TOTP: TOTP }, { ...APPLE_PINNED, fingerprint: "OTHER" }, { connect: async () => cdp }), "unknown");
    assert.equal(cdp.steps.length, 0);
    // No approver, or too little time left: the user finishes.
    for (const extra of [{}, { approveCode: async () => "submitted" }]) {
        const late = fakeBrowser(APPLE);
        const pin = extra.approveCode ? { ...APPLE_PINNED, deadline: Date.now() + 5000 } : APPLE_PINNED;
        assert.equal(await worker({ ...APPLE_LOGIN }, pin, late, extra), "submitted");
        assert.equal(late.steps.length, 2);
        assert.ok(activated(late) && !closed(late));
    }
});

// --- approvals ----------------------------------------------------------------------------------

function fakeSpawn(stdout, code, spawned) {
    return (cmd, args, options) => {
        const child = new EventEmitter();
        child.stdout = new PassThrough();
        child.stdin = new PassThrough();
        let input = "";
        child.stdin.on("data", (d) => (input += d));
        child.stdin.on("finish", () => {
            spawned.push({ cmd, args, options, input });
            child.stdout.end(stdout);
            setImmediate(() => child.emit("close", code));
        });
        return child;
    };
}

test("approval asks aac-touchid for one host's username, password and URI only", async () => {
    const spawned = [];
    assert.equal(await approveWithTouchId(PINNED, REQUEST, fakeSpawn("submitted\n", 0, spawned)), "submitted");
    const { cmd, args, options, input } = spawned[0];
    assert.ok(cmd.endsWith("/.local/bin/aac-touchid"));
    assert.deepEqual(args.slice(0, 8), ["run", "--agent", "NUC · pi · demo", "--reason", "Sign in to example.com in the shared agent Chrome", "--timeout", "240", "--"]);
    assert.deepEqual(args.slice(9), [HELPER, "worker"]);
    assert.ok(!args.includes("--remember") && !args.includes("--no-mask"));
    assert.deepEqual(Object.keys(options.env).sort(), ["HOME", "LOGIN_PASS", "LOGIN_URI", "LOGIN_USER", "PATH"]);
    assert.deepEqual([options.env.LOGIN_USER, options.env.LOGIN_PASS, options.env.LOGIN_URI], ["bw://example.com#username", "bw://example.com#password", "bw://example.com#uri"]);
    assert.ok(!JSON.stringify(options.env).includes("totp"), "the first approval never includes a code");
    assert.deepEqual(JSON.parse(input), PINNED);
    assert.equal(await approveWithTouchId(PINNED, REQUEST, fakeSpawn("", 4, spawned)), "not_approved");
    assert.equal(await approveWithTouchId(PINNED, REQUEST, fakeSpawn("", 2, spawned)), "unavailable");
    assert.equal(await approveWithTouchId(PINNED, REQUEST, fakeSpawn(`${SECRET} leaked\n`, 0, spawned)), "unavailable");
    // aac-touchid shows 40 characters: a long name never hides that the NUC asked.
    const long = { ...REQUEST, harness: "h".repeat(32), project: "project-" + "p".repeat(60) };
    await approveWithTouchId(PINNED, long, fakeSpawn("", 4, spawned));
    assert.ok(spawned.at(-1).args[2].startsWith("NUC · hhh"));
});

test("the code approval asks for that host's TOTP only and runs the code child", async () => {
    const spawned = [];
    const pin = { ws: WS, targetId: "T1", host: "example.com", ...PIN, deadline: 1 };
    assert.equal(await approveCodeWithTouchId(pin, REQUEST, 90, fakeSpawn("submitted\n", 0, spawned)), "submitted");
    const { cmd, args, options, input } = spawned[0];
    assert.ok(cmd.endsWith("/.local/bin/aac-touchid"));
    assert.deepEqual(args.slice(0, 8), ["run", "--agent", "NUC · pi · demo", "--reason", "Sign in to example.com in the shared agent Chrome", "--timeout", "90", "--"]);
    assert.deepEqual(args.slice(9), [HELPER, "code"]);
    assert.ok(!args.includes("--remember"));
    assert.deepEqual(options.env, { HOME: options.env.HOME, PATH: options.env.PATH, LOGIN_TOTP: "bw://example.com#totp" });
    assert.deepEqual(JSON.parse(input), pin);
    assert.equal(await approveCodeWithTouchId(pin, REQUEST, 90, fakeSpawn("", 4, spawned)), "not_approved");
    assert.equal(await approveCodeWithTouchId(pin, REQUEST, 90, fakeSpawn(`${TOTP}\n`, 0, spawned)), "unavailable");
});

test("the helper's processes print one status word and nothing they were given", () => {
    // A browser endpoint nobody listens on: each mode fails closed with a bare status.
    const ctx = JSON.stringify({ ...PINNED, ws: "ws://127.0.0.1:9/devtools/browser/abc", fingerprint: "CODE" });
    for (const [mode, env] of [
        ["worker", { LOGIN_USER: "ada@example.com", LOGIN_PASS: SECRET, LOGIN_URI: "https://example.com/" }],
        ["code", { LOGIN_TOTP: TOTP }],
        ["prepare", {}],
        ["bogus", { LOGIN_PASS: SECRET }],
    ]) {
        const r = spawnSync(process.execPath, [HELPER, mode], { input: ctx, env: { PATH: process.env.PATH, ...env }, encoding: "utf8", timeout: 30_000 });
        assert.equal(r.status, 0, mode);
        assert.match(r.stdout, /^[a-z_]+\n$/, mode);
        assert.ok(STATUSES.has(r.stdout.trim()), mode);
        assert.ok(!(r.stdout + r.stderr).includes(SECRET) && !(r.stdout + r.stderr).includes(TOTP), mode);
    }
    const bad = spawnSync(process.execPath, [HELPER, "worker"], { input: "{not json", env: { PATH: process.env.PATH, LOGIN_PASS: SECRET }, encoding: "utf8" });
    assert.equal(bad.stdout, "unknown\n");
});

// --- the page routine, in a fake DOM ------------------------------------------------------------

// Just enough DOM for pageLogin: elements with attributes, layout boxes, forms and their
// elements, elementFromPoint and getComputedStyle. Leaves are laid out one per row.
function fakeDom(build, { href = "https://example.com/login" } = {}) {
    const all = [];
    const navigations = [];
    const win = {
        listeners: [],
        addEventListener(type, fn) {
            this.listeners.push([type, fn]);
        },
        removeEventListener(type, fn) {
            this.listeners = this.listeners.filter(([t, f]) => t !== type || f !== fn);
        },
    };
    // What the browser would do with a submission nobody prevented: the request it would make.
    const natively = (form, button) => {
        const get = (el, name) => (el && el.getAttribute(name)) || "";
        const method = (get(button, "formmethod") || get(form, "method")).toLowerCase();
        const to = new URL(get(button, "formaction") || get(form, "action") || location.href, location.href);
        const query = new URLSearchParams(form.elements.filter((el) => el.tagName === "INPUT" && el.name).map((el) => [el.name, el.value])).toString();
        if (method === "post") return { method: "post", url: to.href, body: query };
        if (method === "dialog") return { method: "dialog", url: "", body: "" };
        to.search = query;
        return { method: "get", url: to.href, body: "" };
    };
    class El {
        constructor(tag, attrs = {}, children = [], opts = {}) {
            this.tagName = tag.toUpperCase();
            this.attrs = { ...attrs };
            this.children = children;
            this.opts = opts;
            this.parent = null;
            this.events = [];
            this.textContent = opts.text || "";
            this._value = attrs.value || "";
            for (const c of children) c.parent = this;
        }
        getAttribute(name) {
            return name in this.attrs ? String(this.attrs[name]) : null;
        }
        get name() {
            return this.attrs.name || "";
        }
        get id() {
            return this.attrs.id || "";
        }
        get placeholder() {
            return this.attrs.placeholder || "";
        }
        get type() {
            if (this.tagName === "BUTTON") return this.attrs.type || "submit";
            if (this.tagName === "SELECT") return "select-one";
            return (this.attrs.type || "text").toLowerCase();
        }
        get disabled() {
            return "disabled" in this.attrs;
        }
        get readOnly() {
            return "readonly" in this.attrs;
        }
        get required() {
            return "required" in this.attrs;
        }
        get maxLength() {
            return "maxlength" in this.attrs ? Number(this.attrs.maxlength) : -1;
        }
        get isConnected() {
            return true;
        }
        get labels() {
            return [];
        }
        get form() {
            for (let p = this.parent; p; p = p.parent) if (p.tagName === "FORM") return p;
            return null;
        }
        get elements() {
            return all.filter((el) => el.form === this && ["INPUT", "BUTTON", "SELECT", "TEXTAREA", "FIELDSET"].includes(el.tagName) && el.type !== "image");
        }
        matches(selector) {
            return selector.split(",").some((part) => {
                const m = part.trim().match(/^(\w+)?(?:\[([\w-]+)(?:='([^']*)')?\])?$/);
                if (!m) throw new Error("selector " + part);
                if (m[1] && m[1].toUpperCase() !== this.tagName) return false;
                if (m[2] === "type") return this.type === m[3];
                if (m[2]) return m[2] in this.attrs && (m[3] === undefined || String(this.attrs[m[2]]) === m[3]);
                return true;
            });
        }
        closest(selector) {
            for (let el = this; el; el = el.parent) if (el.matches(selector)) return el;
            return null;
        }
        contains(other) {
            for (let el = other; el; el = el.parent) if (el === this) return true;
            return false;
        }
        getBoundingClientRect() {
            return this.rect || { left: 0, top: 0, width: 0, height: 0 };
        }
        focus() {
            this.events.push("focus");
        }
        dispatchEvent(e) {
            this.events.push(e.type + (e.key ? ":" + e.key : ""));
            if (this.opts.onEvent) this.opts.onEvent(this, e);
            return true;
        }
        click() {
            this.events.push("click");
            // A submit button's activation submits its form, as a browser does.
            if (this.tagName === "BUTTON" && (this.attrs.type || "submit") === "submit" && this.form) this.form.requestSubmit(this);
        }
        requestSubmit(button) {
            this.events.push("submit:" + (button ? button.id || button.tagName : "form"));
            // The submit event: the form's own page handler, then window in the bubbling phase.
            const e = { type: "submit", target: this, submitter: button || null, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
            if (this.opts.onSubmit) this.opts.onSubmit(e);
            for (const [type, fn] of [...win.listeners]) if (type === "submit") fn(e);
            if (!e.defaultPrevented) navigations.push(natively(this, button));
        }
    }
    class HTMLInputElement extends El {
        get value() {
            return this._value;
        }
        set value(v) {
            this._value = String(v);
        }
    }
    class Button extends El {
        get value() {
            return this.attrs.value || "";
        }
    }
    const h = (tag, attrs, children = [], opts = {}) => new (tag === "input" ? HTMLInputElement : tag === "button" ? Button : El)(tag, attrs, children, opts);
    const root = h("body", {}, build(h));
    let row = 0;
    (function walk(el) {
        all.push(el);
        if (!el.children.length && !el.opts.cover) el.rect = { left: 10, top: 10 + 40 * row++, width: 200, height: 30 };
        el.children.forEach(walk);
    })(root);
    for (const el of all) if (el.opts.cover) el.rect = { ...el.opts.cover.rect };
    const style = (el) => ({ visibility: "visible", display: "block", opacity: "1", ...(el.opts.style || {}) });
    const document = {
        querySelectorAll: (selector) => all.filter((el) => el !== root && el.matches(selector)),
        elementFromPoint: (x, y) => {
            const hits = all.filter((el) => el.rect && !el.children.length && x >= el.rect.left && x < el.rect.left + el.rect.width && y >= el.rect.top && y < el.rect.top + el.rect.height && style(el).display !== "none");
            return hits.at(-1) || root;
        },
    };
    const location = new URL(href);
    class Event {
        constructor(type) {
            this.type = type;
        }
    }
    class KeyboardEvent extends Event {
        constructor(type, init) {
            super(type);
            this.key = init.key;
        }
    }
    const context = vm.createContext({ document, location, window: win, getComputedStyle: style, innerWidth: 1200, innerHeight: 2000, HTMLInputElement, Event, KeyboardEvent, URL, setTimeout: (fn) => setImmediate(fn) });
    const run = vm.runInContext("(" + pageLogin.toString() + ")", context);
    const byId = (id) => all.find((el) => el.id === id);
    // Results come from the fake page's realm: compared as plain JSON.
    return { run: async (...args) => JSON.parse(JSON.stringify(await run(...args))), byId, all, navigations, window: win };
}

const USER_FIELD = (h, extra = {}) => h("input", { type: "email", name: "email", id: "user", autocomplete: "username", ...extra });
const PASS_FIELD = (h, extra = {}) => h("input", { type: "password", name: "password", id: "pass", ...extra });
const SIGN_IN = (h, extra = {}) => h("button", { type: "submit", id: "go", ...extra }, [], { text: "Sign in" });

test("page: one plain form is a password step, filled and sent once", async () => {
    const page = fakeDom((h) => [h("form", { method: "post", action: "/session" }, [USER_FIELD(h), PASS_FIELD(h), h("input", { type: "checkbox", name: "remember" }), SIGN_IN(h)])]);
    const found = await page.run("inspect", "", "", "", "");
    assert.equal(found.status, "ok");
    assert.equal(found.kind, "password");
    assert.equal(found.action, "https://example.com/session");
    assert.equal(found.ready, true);
    assert.deepEqual(await page.run("step", "other", "ada@example.com", SECRET, ""), { status: "unknown" });
    assert.equal(page.byId("pass").value, "");
    assert.deepEqual(await page.run("step", found.fingerprint, "ada@example.com", "", ""), { status: "unavailable" });
    assert.deepEqual(await page.run("step", found.fingerprint, "ada@example.com", SECRET, ""), { status: "submitted" });
    assert.equal(page.byId("user").value, "ada@example.com");
    assert.equal(page.byId("pass").value, SECRET);
    assert.ok(page.byId("pass").events.includes("input") && page.byId("pass").events.includes("change"));
    assert.deepEqual(page.all.find((el) => el.tagName === "FORM").events, ["submit:go"]);
    // Filled, the same step is no longer ready: it is never sent again.
    const after = await page.run("inspect", "", "", "", "");
    assert.equal(after.fingerprint, found.fingerprint);
    assert.equal(after.ready, false);
    assert.deepEqual(await page.run("step", found.fingerprint, "ada@example.com", SECRET, ""), { status: "unknown" });
});

test("page: identifier first, then a password revealed on the same document", async () => {
    const page = fakeDom((h) => [
        h("div", {}, [
            h("input", { type: "text", id: "account_name_text_field", "aria-label": "Email or Phone Number" }),
            h("input", { type: "password", id: "password_text_field" }, [], { style: { display: "none" } }),
            h("button", { id: "sign-in", "aria-label": "Continue" }, [], { onEvent: () => {} }),
            h("button", { id: "passkey" }, [], { text: "Sign in with Passkey" }),
        ]),
    ]);
    const first = await page.run("inspect", "", "", "", "");
    assert.equal(first.kind, "identifier");
    assert.equal(first.action, "");
    assert.deepEqual(await page.run("step", first.fingerprint, "ada@example.com", SECRET, ""), { status: "submitted" });
    assert.equal(page.byId("account_name_text_field").value, "ada@example.com");
    assert.equal(page.byId("password_text_field").value, "", "the identifier step fills the username only");
    assert.deepEqual(page.byId("sign-in").events, ["click"]);
    assert.deepEqual(page.byId("passkey").events, []);
    page.byId("password_text_field").opts.style = {};
    const second = await page.run("inspect", "", "", "", "");
    assert.equal(second.kind, "password");
    assert.notEqual(second.fingerprint, first.fingerprint);
    assert.deepEqual(await page.run("step", second.fingerprint, "someone-else", SECRET, ""), { status: "submitted" });
    assert.equal(page.byId("account_name_text_field").value, "ada@example.com", "a filled username is left alone");
    assert.equal(page.byId("password_text_field").value, SECRET);
});

test("page: Enter on the field when there is no form and no button; a disabled button waits", async () => {
    const bare = fakeDom((h) => [h("input", { type: "email", id: "user" })]);
    const found = await bare.run("inspect", "", "", "", "");
    assert.equal(found.kind, "identifier");
    assert.deepEqual(await bare.run("step", found.fingerprint, "ada@example.com", "", ""), { status: "submitted" });
    assert.deepEqual(bare.byId("user").events.filter((e) => e.includes(":")), ["keydown:Enter", "keypress:Enter", "keyup:Enter"]);
    // A button enabled once the field holds something (as React sites do).
    const enabling = fakeDom((h) => [
        h("input", { type: "email", id: "user" }, [], { onEvent: (el, e) => e.type === "input" && delete enabling.byId("next").attrs.disabled }),
        h("button", { id: "next", disabled: "" }, [], { text: "Next" }),
    ]);
    const step = await enabling.run("inspect", "", "", "", "");
    assert.deepEqual(await enabling.run("step", step.fingerprint, "ada@example.com", "", ""), { status: "submitted" });
    assert.deepEqual(enabling.byId("next").events, ["click"]);
    const stuck = fakeDom((h) => [h("input", { type: "email", id: "user" }), h("button", { id: "next", disabled: "" }, [], { text: "Next" })]);
    const s = await stuck.run("inspect", "", "", "", "");
    assert.deepEqual(await stuck.run("step", s.fingerprint, "ada@example.com", "", ""), { status: "manual_required" });
});

test("page: codes, done and everything left to the user", async () => {
    const code = fakeDom((h) => [h("form", { method: "post", action: "/verify" }, [h("input", { name: "code", autocomplete: "one-time-code", id: "c" }), h("button", { id: "v" }, [], { text: "Verify" })])]);
    const c = await code.run("inspect", "", "", "", "");
    assert.equal(c.kind, "code");
    assert.deepEqual(await code.run("step", c.fingerprint, "", "", TOTP), { status: "submitted" });
    assert.equal(code.byId("c").value, TOTP);
    const short = fakeDom((h) => [h("input", { name: "otp", maxlength: "6", id: "c" })]);
    assert.equal((await short.run("inspect", "", "", "", "")).kind, "code");
    const done = fakeDom((h) => [h("h1", {}, [], { text: "Welcome" }), h("input", { type: "search", name: "q" })]);
    assert.deepEqual(await done.run("inspect", "", "", "", ""), { status: "ok", kind: "done", fingerprint: JSON.stringify(["https://example.com/login", "done"]), action: "", ready: true });

    const manual = {
        "split code boxes": (h) => Array.from({ length: 6 }, (_, i) => h("input", { type: "tel", maxlength: "1", id: "d" + i })),
        "two passwords": (h) => [h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h), PASS_FIELD(h, { id: "again", name: "again" }), SIGN_IN(h)])],
        "a new password": (h) => [h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h, { autocomplete: "new-password" }), SIGN_IN(h)])],
        "a visible captcha": (h) => [h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h)]), h("iframe", { src: "https://www.google.com/recaptcha/api2/anchor?k=x" })],
        "two candidate forms": (h) => [h("input", { type: "email", id: "a" }), h("input", { type: "email", id: "b" })],
        "an extra field": (h) => [h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h), h("input", { name: "company" }), SIGN_IN(h)])],
        "a new window": (h) => [h("form", { method: "post", target: "_blank" }, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h)])],
        "a new window without a method": (h) => [h("form", { target: "_blank" }, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h)])],
        "a named window": (h) => [h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h, { formtarget: "popup" })])],
        "two submit buttons": (h) => [h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h), h("button", { id: "a" }, [], { text: "Go" }), h("button", { id: "b" }, [], { text: "Also" })])],
        "two continue buttons": (h) => [h("input", { type: "email", id: "u" }), h("button", {}, [], { text: "Continue" }), h("button", {}, [], { text: "Next" })],
    };
    for (const [name, build] of Object.entries(manual)) {
        assert.deepEqual(await fakeDom(build).run("inspect", "", "", "", ""), { status: "manual_required" }, name);
    }
    // An invisible reCAPTCHA badge is not a challenge; a show-password button is not the submit.
    const badge = fakeDom((h) => [
        h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h), h("button", { "aria-label": "Show password" }), SIGN_IN(h)]),
        h("iframe", { src: "https://www.google.com/recaptcha/api2/anchor?k=x&size=invisible" }),
    ]);
    assert.equal((await badge.run("inspect", "", "", "", "")).kind, "password");
    // A field covered by something else is not ready to fill.
    const covered = fakeDom((h) => [h("form", { method: "post" }, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h)]), h("div", { id: "veil" }, [], { cover: { rect: { left: 0, top: 0, width: 1200, height: 2000 } } })]);
    assert.equal((await covered.run("inspect", "", "", "", "")).ready, false);
    // The form's action is reported for Node to check, and a script URL is refused here.
    const cross = fakeDom((h) => [h("form", { method: "post", action: "https://evil.com/s" }, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h)])]);
    assert.equal((await cross.run("inspect", "", "", "", "")).action, "https://evil.com/s");
    const script = fakeDom((h) => [h("form", { method: "post", action: "javascript:alert(1)" }, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h)])]);
    assert.deepEqual(await script.run("inspect", "", "", "", ""), { status: "origin_mismatch" });
    // A prefilled or readonly username is left as it is; the password step still runs.
    const prefilled = fakeDom((h) => [h("form", { method: "post" }, [USER_FIELD(h, { value: "someone@example.com", readonly: "" }), PASS_FIELD(h), SIGN_IN(h)])]);
    const p = await prefilled.run("inspect", "", "", "", "");
    assert.equal(p.kind, "password");
    assert.deepEqual(await prefilled.run("step", p.fingerprint, "ada@example.com", SECRET, ""), { status: "submitted" });
    assert.equal(prefilled.byId("user").value, "someone@example.com");
});

test("the page routine has no generic command path and reads no page content", () => {
    const source = readFileSync(HELPER, "utf8");
    assert.ok(!/\beval\(|new Function\(|Runtime\.evaluate/.test(source));
    assert.ok(!/totp/i.test(approveWithTouchId.toString()), "the first approval never asks for a TOTP");
    const fn = pageLogin.toString();
    assert.ok(!/fetch\(|XMLHttpRequest|localStorage|sessionStorage|document\.cookie|innerText|innerHTML|outerHTML/.test(fn), "reads no page content");
    // A button's caption is the only text read, to recognise it.
    assert.deepEqual(fn.match(/textContent/g), ["textContent"]);
    assert.match(fn, /const caption = .*textContent/);
});

// --- how a form is sent: any method, but never with the credentials in a URL ----------------------

const sendStep = async (page) => {
    const found = await page.run("inspect", "", "", "", "");
    assert.equal(found.kind, "password");
    assert.equal(found.status, "ok");
    return page.run("step", found.fingerprint, "ada@example.com", SECRET, "");
};
const noSecretInUrl = (page) => {
    for (const n of page.navigations) assert.ok(!n.url.includes(SECRET) && !n.url.includes("ada%40example.com"), JSON.stringify(n.url));
};
const loginForm = (attrs, opts = {}, button = {}) => (h) => [h("form", attrs, [USER_FIELD(h), PASS_FIELD(h), SIGN_IN(h, button)], opts)];

test("page: a form without a method that the page's script handles is sent and left alone", async () => {
    const posted = [];
    // What a single-page app does: its handler on the form posts with fetch and prevents the default.
    const page = fakeDom(
        loginForm({ action: "/session" }, {
            onSubmit: (e) => {
                posted.push(["fetch", e.target.elements.filter((el) => el.name).map((el) => el.value)]);
                e.preventDefault();
            },
        }),
    );
    assert.deepEqual(await sendStep(page), { status: "submitted" }, "not cancelled: the page took the submission");
    assert.deepEqual(posted, [["fetch", ["ada@example.com", SECRET]]]);
    assert.deepEqual(page.navigations, []);
    assert.deepEqual(page.window.listeners, [], "the listener is removed again");
    // A delegated handler on window registered earlier (a framework's) also counts: ours runs last.
    const delegated = fakeDom(loginForm({}));
    let seen = 0;
    delegated.window.addEventListener("submit", (e) => {
        seen++;
        e.preventDefault();
    });
    assert.deepEqual(await sendStep(delegated), { status: "submitted" });
    assert.equal(seen, 1);
    assert.deepEqual(delegated.navigations, []);
    assert.equal(delegated.window.listeners.length, 1, "only the page's own listener is left");
});

test("page: a form nothing handles is cancelled, not sent natively with the credentials in the URL", async () => {
    const cases = {
        "no method": [{ action: "/session" }, {}, {}],
        "no method, no action": [{}, {}, {}],
        "explicit get": [{ method: "get", action: "/session" }, {}, {}],
        "GET in capitals": [{ method: "GET", action: "/session" }, {}, {}],
        "an unknown method": [{ method: "put", action: "/session" }, {}, {}],
        "a dialog": [{ method: "dialog" }, {}, {}],
        "a button that overrides the method": [{ method: "post", action: "/session" }, {}, { formmethod: "get" }],
        "an empty method": [{ method: "", action: "/session" }, {}, {}],
    };
    for (const [name, [attrs, opts, button]] of Object.entries(cases)) {
        const page = fakeDom(loginForm(attrs, opts, button));
        assert.deepEqual(await sendStep(page), { status: "submitted", cancelled: true }, name);
        assert.deepEqual(page.navigations, [], name);
        assert.deepEqual(page.window.listeners, [], name);
        assert.equal(page.byId("pass").value, SECRET, name + ": the step was filled");
    }
    // A page handler that does not prevent anything leaves the cancelling to the helper.
    let ran = false;
    const page = fakeDom(loginForm({ action: "/session" }, { onSubmit: () => (ran = true) }));
    assert.deepEqual(await sendStep(page), { status: "submitted", cancelled: true });
    assert.ok(ran);
    assert.deepEqual(page.navigations, []);
});

test("page: an explicit POST is sent natively, with the credentials in the body only", async () => {
    for (const [name, attrs, button] of [
        ["post", { method: "post", action: "/session" }, {}],
        ["POST in capitals", { method: "POST", action: "/session" }, {}],
        ["a button's formmethod", { action: "/session" }, { formmethod: "post" }],
        ["a button's formaction", { method: "post", action: "/other" }, { formaction: "/session" }],
    ]) {
        const page = fakeDom(loginForm(attrs, {}, button));
        assert.deepEqual(await sendStep(page), { status: "submitted" }, name);
        assert.equal(page.navigations.length, 1, name);
        const [n] = page.navigations;
        assert.equal(n.method, "post", name);
        assert.equal(n.url, "https://example.com/session", name);
        assert.ok(n.body.includes(encodeURIComponent(SECRET)), name);
        noSecretInUrl(page);
        assert.deepEqual(page.window.listeners, [], name);
    }
    // A page handler may handle a POST too.
    const page = fakeDom(loginForm({ method: "post", action: "/session" }, { onSubmit: (e) => e.preventDefault() }));
    assert.deepEqual(await sendStep(page), { status: "submitted" });
    assert.deepEqual(page.navigations, []);
});

test("page: a form without a method is inspected as a step in the same site only", async () => {
    const plain = fakeDom(loginForm({ action: "/session" }));
    const found = await plain.run("inspect", "", "", "", "");
    assert.deepEqual([found.status, found.kind, found.action], ["ok", "password", "https://example.com/session"]);
    const other = fakeDom(loginForm({ method: "post", action: "/session" }));
    assert.notEqual((await other.run("inspect", "", "", "", "")).fingerprint, found.fingerprint, "the method is part of the step's identity");
    const cross = fakeDom(loginForm({ action: "https://evil.com/s" }));
    assert.equal((await cross.run("inspect", "", "", "", "")).action, "https://evil.com/s", "Node refuses a cross-site action");
    assert.deepEqual(await fakeDom(loginForm({ action: "javascript:alert(1)" })).run("inspect", "", "", "", ""), { status: "origin_mismatch" });
});

test("the cancelled listener is the only thing the page routine adds to a page", () => {
    const fn = pageLogin.toString();
    assert.deepEqual(fn.match(/addEventListener\("[a-z]+"/g), ['addEventListener("submit"']);
    assert.deepEqual(fn.match(/removeEventListener\("[a-z]+"/g), ['removeEventListener("submit"']);
    assert.ok(!/addEventListener\([^)]*,\s*[^)]*,\s*(true|\{)/.test(fn), "bubbling phase only");
    // Added before the submit is triggered, removed in a finally right after it.
    assert.ok(fn.indexOf("window.addEventListener") < fn.indexOf("form.requestSubmit"));
    assert.match(fn, /finally \{\s*window\.removeEventListener/);
});

// --- the worker and a cancelled submission -----------------------------------------------------

test("worker: a cancelled GET submission that changed nothing is not a finished step", async () => {
    // The password step was filled, the helper cancelled the native GET, the page stayed.
    const stays = fakeBrowser({ login: { ...PLAIN.login, next: undefined, cancelled: true } });
    assert.equal(await worker({ ...LOGIN }, PINNED, stays), "manual_required");
    assert.equal(stays.steps.length, 1);
    assert.ok(!closed(stays) && activated(stays), "the tab stays in front for the user");
    noSecretOutsideSteps(stays);
    // The username step: same, and never a second step.
    const user = fakeBrowser({ login: { main: MAIN, pages: { F1: stepIn("identifier", "FP") }, cancelled: true } });
    assert.equal(await worker({ ...LOGIN }, PINNED, user), "manual_required");
    // Cancelled, but the page moved on by itself: carried on as any step.
    const moves = fakeBrowser({ ...PLAIN, login: { ...PLAIN.login, cancelled: true } });
    assert.equal(await worker({ ...LOGIN }, PINNED, moves), "submitted");
    assert.ok(closed(moves));
    // Not cancelled and nothing changed: as before, a sent password is submitted.
    const quiet = fakeBrowser({ login: { ...PLAIN.login, next: undefined } });
    assert.equal(await worker({ ...LOGIN }, PINNED, quiet), "submitted");
    // A cancelled code step is not sent either.
    const code = fakeBrowser({ ...APPLE, code: { ...APPLE.code, cancelled: true, next: undefined } });
    const approveCode = async (pin) => runCode({ LOGIN_TOTP: TOTP }, JSON.parse(JSON.stringify(pin)), { connect: async () => code });
    assert.equal(await worker({ ...APPLE_LOGIN }, APPLE_PINNED, code, { approveCode }), "submitted");
    assert.ok(activated(code) && !closed(code));
    assert.equal(await runCode({ LOGIN_TOTP: TOTP }, { ...APPLE_PINNED, fingerprint: "CODE" }, { connect: async () => fakeBrowser({ ...APPLE, login: { ...APPLE.code, cancelled: true } }) }), "manual_required");
});

// --- the real helper process against the page routine ------------------------------------------

// A one-page CDP endpoint on loopback: the helper process connects to it over a real WebSocket
// and every page call runs the real pageLogin in the fake DOM above. Hand-rolled frames: enough
// for the small text messages the helper sends.
function cdpEndpoint(page, isHome) {
    const seen = [];
    const server = createServer();
    const accept = (key) => createHash("sha1").update(key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest("base64");
    const frameOf = (text) => {
        const body = Buffer.from(text);
        const head = body.length < 126 ? Buffer.from([0x81, body.length]) : Buffer.from([0x81, 126, body.length >> 8, body.length & 255]);
        return Buffer.concat([head, body]);
    };
    const tree = () => ({ frame: { id: "F1", loaderId: isHome() ? "L2" : "L1", url: isHome() ? "https://example.com/home" : "https://example.com/login", secureContextType: "Secure" }, childFrames: [] });
    const done = { status: "ok", kind: "done", fingerprint: "done", action: "", ready: true };
    async function answer(msg) {
        seen.push(msg.method);
        switch (msg.method) {
            case "Target.attachToTarget":
                return { sessionId: "S1" };
            case "Page.getFrameTree":
                return { frameTree: tree() };
            case "Page.createIsolatedWorld":
                return { executionContextId: 1 };
            case "Runtime.callFunctionOn": {
                const args = msg.params.arguments.map((a) => a.value);
                const value = args[0] === "inspect" && isHome() ? done : await page.run(...args);
                return { result: { value } };
            }
            default:
                return {};
        }
    }
    server.on("upgrade", (req, socket) => {
        socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept(req.headers["sec-websocket-key"])}\r\n\r\n`);
        let buf = Buffer.alloc(0);
        socket.on("error", () => {});
        socket.on("data", async (chunk) => {
            buf = Buffer.concat([buf, chunk]);
            for (;;) {
                if (buf.length < 2) return;
                const opcode = buf[0] & 15;
                let len = buf[1] & 127;
                let at = 2;
                if (len === 126) [len, at] = [buf.readUInt16BE(2), 4];
                if (buf.length < at + 4 + len) return;
                const mask = buf.subarray(at, at + 4);
                const data = Buffer.from(buf.subarray(at + 4, at + 4 + len).map((b, i) => b ^ mask[i % 4]));
                buf = buf.subarray(at + 4 + len);
                if (opcode === 8) return socket.end();
                if (opcode !== 1) continue;
                const msg = JSON.parse(data.toString());
                const result = await answer(msg);
                socket.write(frameOf(JSON.stringify({ id: msg.id, sessionId: msg.sessionId, result })));
            }
        });
    });
    return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve({ port: server.address().port, seen, close: () => server.close() })));
}

function runHelper(mode, input, env) {
    return new Promise((resolve) => {
        const child = spawn(process.execPath, [HELPER, mode], { env: { PATH: process.env.PATH, ...env } });
        let out = "";
        let err = "";
        child.stdout.on("data", (d) => (out += d));
        child.stderr.on("data", (d) => (err += d));
        child.on("close", (code) => resolve({ code, out, err }));
        child.stdin.end(JSON.stringify(input) + "\n");
    });
}

test("the helper process signs in a form without a method only when the page handles it, printing a status word", async () => {
    let home = false;
    const scenarios = {
        // The page's script takes the submission (fetch, then it moves on): finished.
        "a method-less form handled by script": { build: loginForm({ action: "/session" }, { onSubmit: (e) => (e.preventDefault(), (home = true)) }), status: "submitted", closes: true, navigations: 0 },
        // Nothing handles it: cancelled, nothing changed, left to the user, nothing in any URL.
        "a method-less form nobody handles": { build: loginForm({ action: "/session" }), status: "manual_required", closes: false, navigations: 0 },
        "an explicit GET": { build: loginForm({ method: "get", action: "/session" }), status: "manual_required", closes: false, navigations: 0 },
        // An explicit POST goes natively (the fake site then signs in).
        "an explicit POST": { build: loginForm({ method: "post", action: "/session" }), status: "submitted", closes: true, navigations: 1 },
    };
    await Promise.all(
        Object.entries(scenarios).map(async ([name, scenario]) => {
            let signedIn = false;
            const page = fakeDom(scenario.build);
            const origin = page.navigations.push.bind(page.navigations);
            page.navigations.push = (n) => ((signedIn = n.method === "post"), origin(n));
            const isHome = () => signedIn || (name.includes("script") && home);
            const found = await page.run("inspect", "", "", "", "");
            const endpoint = await cdpEndpoint(page, isHome);
            try {
                // A short deadline: a page that does nothing is given up on after two seconds.
                const pin = { ws: `ws://127.0.0.1:${endpoint.port}/devtools/browser/abc`, targetId: "T1", host: "example.com", frameId: "F1", loaderId: "L1", stepFrameId: "F1", stepLoaderId: "L1", fingerprint: found.fingerprint, project: "project-demo", source: "NUC", harness: "pi", deadline: Date.now() + 2500 };
                const r = await runHelper("worker", pin, LOGIN);
                assert.equal(r.code, 0, name);
                assert.equal(r.out, scenario.status + "\n", name);
                assert.ok(!(r.out + r.err).includes(SECRET) && !(r.out + r.err).includes("ada@example.com"), name);
                assert.equal(endpoint.seen.includes("Target.closeTarget"), scenario.closes, name);
                assert.equal(endpoint.seen.includes("Target.activateTarget"), !scenario.closes, name);
                assert.equal(page.navigations.length, scenario.navigations, name);
                noSecretInUrl(page);
            } finally {
                endpoint.close();
            }
        }),
    );
});
