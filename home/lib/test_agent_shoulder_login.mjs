// node --test home/lib/test_agent_shoulder_login.mjs (run by test_agent_shoulder.py): the Mac
// login helper with fake CDP and approval transports and synthetic credentials only.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { EventEmitter } from "node:events";
import { readFileSync } from "node:fs";
import { PassThrough } from "node:stream";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
    PRODUCTION,
    STATUSES,
    approveWithTouchId,
    checkHost,
    pageLogin,
    runPrepare,
    runWorker,
    sameOrigin,
    vetUrl,
} from "../dot_local/libexec/agent-shoulder-login.mjs";

const HELPER = fileURLToPath(new URL("../dot_local/libexec/agent-shoulder-login.mjs", import.meta.url));
// A fresh synthetic value each run: never a real credential.
const SECRET = "synthetic-" + randomBytes(8).toString("hex");
const WS = "ws://127.0.0.1:9222/devtools/browser/abc";

// A fake browser: records every command; the page answers inspect/submit/check with `page`.
function fakeCdp({ page = {}, frame = {}, navError = "", afterSubmit = true, after = "idle" } = {}) {
    const calls = [];
    const listeners = new Set();
    const emit = (msg) => setImmediate(() => listeners.forEach((fn) => fn(msg)));
    const frameOf = () => ({ id: "F1", loaderId: "L1", url: "https://example.com/login", secureContextType: "Secure", ...frame });
    let submitted = false;
    const cdp = {
        calls,
        closed: false,
        async send(method, params = {}, sessionId) {
            calls.push({ method, params, sessionId });
            switch (method) {
                case "Target.createTarget":
                    return { targetId: "T1" };
                case "Target.attachToTarget":
                    return { sessionId: "S1" };
                case "Page.navigate":
                    if (!navError) emit({ method: "Page.loadEventFired", sessionId, params: {} });
                    return navError ? { errorText: navError } : { frameId: "F1", loaderId: "L1" };
                case "Page.getFrameTree":
                    return { frameTree: { frame: submitted ? { ...frameOf(), loaderId: "L2", url: "https://example.com/home" } : frameOf() } };
                case "Page.createIsolatedWorld":
                    return { executionContextId: 7 };
                case "Runtime.callFunctionOn": {
                    const [mode] = params.arguments.map((a) => a.value);
                    if (mode === "submit" && (page.submit || "submitted") === "submitted") {
                        submitted = true;
                        if (afterSubmit) {
                            emit({ method: "Page.frameNavigated", sessionId, params: { frame: { id: "F1" } } });
                            emit({ method: "Page.loadEventFired", sessionId, params: {} });
                        }
                    }
                    const value = mode === "inspect" ? page.inspect || { status: "ok", fingerprint: "FP" } : mode === "submit" ? { status: page.submit || "submitted" } : { status: after };
                    return { result: { value } };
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

const CTX = { ws: WS, host: "example.com", url: "https://example.com/login", project: "project-demo", source: "NUC", harness: "pi" };
const PINNED = { ws: WS, targetId: "T1", frameId: "F1", loaderId: "L1", host: "example.com", fingerprint: "FP" };
const LOGIN = { LOGIN_USER: "ada@example.com", LOGIN_PASS: SECRET, LOGIN_URI: "https://example.com/" };

test("hosts, login pages and item URIs", () => {
    assert.equal(checkHost("Example.COM"), "example.com");
    for (const bad of ["localhost", "127.0.0.1", "1.2.3.4", "a..b", "-a.com", "xn--bcher-kva.example", "ex ample.com", "*.example.com", "example.com:443", "bw://x", "a".repeat(64) + ".com", "exämple.com"]) {
        assert.throws(() => checkHost(bad), (e) => e.status === "unavailable", bad);
    }
    for (const google of ["google.com", "accounts.google.com", "gmail.com", "mail.google.com"]) {
        assert.throws(() => checkHost(google), (e) => e.status === "manual_required", google);
    }
    assert.equal(vetUrl("https://example.com/login", "example.com"), "https://example.com/login");
    for (const bad of ["http://example.com/login", "https://example.com:8443/", "https://u:p@example.com/", "https://example.com/?next=/x", "https://example.com/#t", "https://sub.example.com/", "https://example.com.evil/", "not a url"]) {
        assert.equal(vetUrl(bad, "example.com"), null, bad);
    }
    assert.ok(sameOrigin("https://example.com/login?x=1", "example.com"));
    for (const bad of [undefined, "", "example.com", "http://example.com", "https://www.example.com", "https://example.com:444", "https://evil.com/example.com"]) {
        assert.ok(!sameOrigin(bad, "example.com"), String(bad));
    }
    assert.deepEqual(PRODUCTION, { scheme: "https:", port: "", checkHost: true });
});

test("prepare refuses before touching Chrome when the agent's page is not the host's", async () => {
    let connected = false;
    const connect = async () => {
        connected = true;
        return fakeCdp();
    };
    for (const url of ["https://evil.com/login", "https://example.com/login?token=1", "http://example.com/login"]) {
        assert.equal(await runPrepare({ ...CTX, url }, { connect, approve: async () => "submitted" }), "origin_mismatch");
    }
    await assert.rejects(runPrepare({ ...CTX, host: "accounts.google.com", url: "https://accounts.google.com/" }, { connect, approve: async () => "submitted" }), (e) => e.status === "manual_required");
    assert.equal(connected, false);
});

test("prepare opens a private tab, checks the form and asks for exactly that host", async () => {
    const cdp = fakeCdp();
    let asked;
    const status = await runPrepare(CTX, {
        connect: async () => cdp,
        approve: async (worker, request) => {
            asked = { worker, request };
            return "submitted";
        },
    });
    assert.equal(status, "submitted");
    assert.deepEqual(asked.worker, PINNED);
    assert.deepEqual(asked.request, { host: "example.com", project: "project-demo", source: "NUC", harness: "pi" });
    const methods = cdp.calls.map((c) => c.method);
    assert.equal(methods[0], "Target.createTarget");
    assert.deepEqual(cdp.calls[0].params, { url: "about:blank", background: false });
    assert.ok(!methods.includes("Target.getTargets"), "never lists other tabs");
    assert.ok(methods.includes("Target.detachFromTarget"));
    assert.ok(!methods.includes("Target.closeTarget"), "a submitted tab stays for the worker to settle");
    const page = cdp.calls.find((c) => c.method === "Runtime.callFunctionOn");
    assert.deepEqual(page.params.arguments, [{ value: "inspect" }, { value: "" }, { value: "" }, { value: "" }]);
    assert.ok(cdp.closed);
});

test("prepare declines anything but one plain same-origin page and closes the tab", async () => {
    const cases = [
        [{ navError: "net::ERR_CERT_AUTHORITY_INVALID" }, "unavailable", true],
        [{ frame: { url: "https://evil.com/login" } }, "origin_mismatch", true],
        [{ frame: { secureContextType: "InsecureScheme" } }, "origin_mismatch", true],
        [{ page: { inspect: { status: "origin_mismatch" } } }, "origin_mismatch", true],
        [{ page: { inspect: { status: "weird" } } }, "unknown", true],
        [{ page: { inspect: { status: "manual_required" } } }, "manual_required", false],
    ];
    for (const [opts, expected, closes] of cases) {
        const cdp = fakeCdp(opts);
        let approved = false;
        const status = await runPrepare(CTX, { connect: async () => cdp, approve: async () => ((approved = true), "submitted") });
        assert.equal(status, expected, JSON.stringify(opts));
        assert.equal(approved, false);
        assert.equal(cdp.calls.some((c) => c.method === "Target.closeTarget"), closes, JSON.stringify(opts));
    }
    for (const refusal of ["not_approved", "origin_mismatch", "unavailable", "bogus"]) {
        const cdp = fakeCdp();
        const status = await runPrepare(CTX, { connect: async () => cdp, approve: async () => refusal });
        assert.equal(status, STATUSES.has(refusal) ? refusal : "unknown");
        assert.ok(cdp.calls.some((c) => c.method === "Target.closeTarget"), refusal);
    }
});

test("worker fills the pinned document once and drops the login from its environment", async () => {
    const cdp = fakeCdp();
    const env = { ...LOGIN, OTHER: "x" };
    assert.equal(await runWorker(env, PINNED, { connect: async () => cdp }), "submitted");
    assert.deepEqual(env, { OTHER: "x" });
    const pages = cdp.calls.filter((c) => c.method === "Runtime.callFunctionOn");
    assert.deepEqual(pages[0].params.arguments.map((a) => a.value), ["submit", "FP", "ada@example.com", SECRET]);
    assert.equal(pages.filter((c) => c.params.arguments[0].value === "submit").length, 1);
    for (const c of pages) {
        assert.ok(!c.params.functionDeclaration.includes(SECRET), "values are arguments, never source");
        assert.equal(c.params.returnByValue, true);
    }
    assert.ok(cdp.calls.some((c) => c.method === "Target.closeTarget"), "a page asking for nothing more is closed");
    const challenged = fakeCdp({ after: "busy" });
    assert.equal(await runWorker({ ...LOGIN }, PINNED, { connect: async () => challenged }), "submitted");
    assert.ok(!challenged.calls.some((c) => c.method === "Target.closeTarget"));
    assert.ok(challenged.calls.some((c) => c.method === "Target.activateTarget"), "a code or passkey prompt stays in front for the user");
});

test("worker refuses a wrong item, a changed page or a missing field without filling anything", async () => {
    const cases = [
        [{ LOGIN_URI: "https://www.example.com/" }, {}, "origin_mismatch"],
        [{ LOGIN_URI: "https://example.com.evil/" }, {}, "origin_mismatch"],
        [{ LOGIN_URI: undefined }, {}, "origin_mismatch"],
        [{ LOGIN_PASS: "" }, {}, "unavailable"],
        [{}, { frame: { loaderId: "L9" } }, "unknown"],
        [{}, { frame: { id: "F2" } }, "unknown"],
        [{}, { frame: { url: "https://evil.com/" } }, "unknown"],
        [{}, { page: { submit: "unknown" } }, "unknown"],
    ];
    for (const [over, opts, expected] of cases) {
        const cdp = fakeCdp(opts);
        const env = { ...LOGIN, ...over };
        assert.equal(await runWorker(env, PINNED, { connect: async () => cdp }), expected, JSON.stringify([over, opts]));
        assert.ok(!("LOGIN_PASS" in env) && !("LOGIN_USER" in env));
        const filled = cdp.calls.filter((c) => c.method === "Runtime.callFunctionOn" && c.params.arguments[0].value === "submit");
        assert.equal(filled.length, expected === "unknown" && opts.page ? 1 : 0, JSON.stringify([over, opts]));
    }
});

test("approval asks aac-touchid for one host's username, password and URI only", async () => {
    const spawned = [];
    const fake = (stdout, code) => (cmd, args, options) => {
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
    const request = { host: "example.com", project: "project-demo", source: "NUC", harness: "pi" };
    assert.equal(await approveWithTouchId(PINNED, request, fake("submitted\n", 0)), "submitted");
    const { cmd, args, options, input } = spawned[0];
    assert.ok(cmd.endsWith("/.local/bin/aac-touchid"));
    assert.deepEqual(args.slice(0, 8), ["run", "--agent", "pi · demo (NUC)", "--reason", "Sign in to example.com in project Chrome", "--timeout", "240", "--"]);
    assert.deepEqual(args.slice(9), [HELPER, "worker"]);
    assert.ok(!args.includes("--remember") && !args.includes("--no-mask"));
    assert.deepEqual(
        Object.keys(options.env).sort(),
        ["HOME", "LOGIN_PASS", "LOGIN_URI", "LOGIN_USER", "PATH"],
    );
    assert.deepEqual([options.env.LOGIN_USER, options.env.LOGIN_PASS, options.env.LOGIN_URI], ["bw://example.com#username", "bw://example.com#password", "bw://example.com#uri"]);
    assert.ok(!JSON.stringify(options.env).includes("totp"));
    assert.deepEqual(JSON.parse(input), PINNED);
    assert.equal(await approveWithTouchId(PINNED, request, fake("", 4)), "not_approved");
    assert.equal(await approveWithTouchId(PINNED, request, fake("", 2)), "unavailable");
    assert.equal(await approveWithTouchId(PINNED, request, fake(`${SECRET} leaked\n`, 0)), "unavailable");
});

test("the page routine has no generic command path and no one-time codes", () => {
    const source = readFileSync(HELPER, "utf8");
    assert.ok(!/totp/i.test(source.replace(/no one-time codes|one-time code|one-time-code/gi, "")), "never asks for a TOTP");
    assert.ok(!/\beval\(|new Function\(|Runtime\.evaluate/.test(source));
    const fn = pageLogin.toString();
    assert.ok(!/fetch\(|XMLHttpRequest|localStorage|document\.cookie|innerText|textContent/.test(fn), "reads no page content");
});
