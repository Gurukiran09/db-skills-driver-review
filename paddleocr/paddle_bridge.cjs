const { spawn } = require("node:child_process");
const path = require("node:path");
const readline = require("node:readline");

// Keep one PaddleOCR model instance for the whole review or batch.
async function createWorker() {
  const child = spawn(process.env.PADDLE_REVIEW_PYTHON || "python",
    ["-X", "utf8", path.join(__dirname, "paddle_worker.py")],
    { stdio: ["pipe", "pipe", "inherit"], windowsHide: true });
  const lines = readline.createInterface({ input: child.stdout });
  const cache = new Map();
  let pending;
  let failure;
  const rejectCurrent = (error) => {
    failure = error;
    pending?.reject(error);
    pending = null;
  };
  child.on("error", rejectCurrent);
  child.on("exit", () => rejectCurrent(new Error("The PaddleOCR worker stopped.")));
  child.stdin.on("error", rejectCurrent);
  lines.on("line", (line) => {
    if (!pending) return;
    try {
      const reply = JSON.parse(line);
      if (reply.error) pending.reject(new Error(reply.error));
      else pending.resolve(reply);
      pending = null;
    } catch {
      // Native Paddle libraries may emit a diagnostic line outside Python's logging.
    }
  });
  return {
    // PaddleOCR uses the supplied crop, with its own text detection and recognition.
    async setParameters() {},
    clearCache() { cache.clear(); },
    async recognize(image, options = {}) {
      if (failure) throw failure;
      if (pending) throw new Error("A PaddleOCR request is already in progress.");
      const request = JSON.stringify({ image, rectangle: options.rectangle });
      if (!cache.has(request)) {
        const reply = await new Promise((resolve, reject) => {
          pending = { resolve, reject };
          child.stdin.write(request + "\n");
        });
        cache.set(request, reply);
      }
      return cache.get(request);
    },
    async terminate() {
      lines.close();
      child.stdin.end();
      if (child.exitCode === null) child.kill();
    },
  };
}

module.exports = { createWorker };
