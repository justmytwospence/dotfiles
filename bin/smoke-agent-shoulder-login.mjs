// Test-only harness for bin/smoke-agent-shoulder --login-fixture: runs the Mac login helper's real
// prepare and worker against a loopback fixture in a disposable profile's Chrome, with a fake
// approval that hands the worker synthetic values (never aac-touchid, never a real vault item).
// A one-time code is always declined, so a code page stays for the user.
// A form is sent whatever its method; one that nothing handles and that would navigate with GET
// is cancelled by the helper (status manual_required, no request, nothing in any URL).
//
//   node bin/smoke-agent-shoulder-login.mjs <helper.mjs> <browser ws> <fixture base> <sentinel> [page,...]
//
// With pages, only those (and neither of the last two checks below).
// Prints one JSON object: each fixture page's status, plus what production policy says about
// the plain-HTTP fixture (it must refuse it).
const [helperPath, ws, base, sentinel, only] = process.argv.slice(2);
const helper = await import(helperPath);
const port = new URL(base).port;
const TEST = { scheme: "http:", port, checkHost: false };

async function signIn(path, uri = base + "/") {
    const env = { LOGIN_USER: "ada@example.com", LOGIN_PASS: sentinel, LOGIN_URI: uri };
    return helper.runPrepare(
        { ws, host: "127.0.0.1", url: base + path, project: "repo-smoke", source: "this Mac", harness: "smoke" },
        {
            connect: helper.connectCdp,
            approve: (worker) => helper.runWorker({ ...env }, worker, { connect: helper.connectCdp, approveCode: async () => "not_approved" }, TEST),
        },
        TEST,
    );
}

const results = {};
for (const path of only ? only.split(",") : ["/login-get", "/login-two", "/login-cross", "/login-prefilled", "/login-hidden", "/login-mfa"]) {
    results[path] = await signIn(path).catch((e) => "threw " + (e.status || e.message));
}
if (only) {
    process.stdout.write(JSON.stringify(results) + "\n");
    process.exit(0);
}
// A vault item for another origin (here localhost, not 127.0.0.1) is refused before filling.
results.wrongItem = await signIn("/login", `http://localhost:${port}/`).catch((e) => "threw " + (e.status || e.message));
results.production = await helper
    .runPrepare(
        { ws, host: "127.0.0.1", url: base + "/login", project: "repo-smoke", source: "this Mac", harness: "smoke" },
        { connect: helper.connectCdp, approve: async () => "submitted" },
    )
    .catch((e) => e.status || "threw");
process.stdout.write(JSON.stringify(results) + "\n");
process.exit(0);
