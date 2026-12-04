// The service entry: spawned by the platform with the service's environment.
// The app itself is the Python Flask program (app.py); this entry reads the
// port and the input from the service declaration, then starts gunicorn
// (single worker, as in the Procfile) with the Python packages the build
// vendored into dist/vendor.
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import service from "./service.mjs";

const input = service.input();
const port = service.port();

const env = {
  ...process.env,
  PORT: String(port),
};

// Absent when the platform variable has no value yet; the app then uses its
// own fallback for an unset SECRET_KEY.
if (input.secretKey) {
  env.SECRET_KEY = input.secretKey.expose();
}

if (input.telegramBotToken) {
  env.TELEGRAM_BOT_TOKEN = input.telegramBotToken.expose();
}
if (input.telegramChatId) {
  env.TELEGRAM_CHAT_ID = input.telegramChatId;
}

const python = process.env.PYTHON || "python3";
const appDir = fileURLToPath(new URL("./", import.meta.url));

const child = spawn(
  python,
  [
    "-m", "gunicorn",
    "--workers", "1",
    "--threads", "8",
    "--timeout", "120",
    "--bind", `0.0.0.0:${port}`,
    "app:app",
  ],
  {
    cwd: appDir,
    env: { ...env, PYTHONPATH: "vendor" },
    stdio: ["ignore", "inherit", "inherit"],
  },
);

for (const signal of ["SIGTERM", "SIGINT"]) {
  process.on(signal, () => child.kill(signal));
}

child.on("exit", (code, signal) => {
  if (signal) process.kill(process.pid, signal);
  process.exit(code ?? 1);
});
