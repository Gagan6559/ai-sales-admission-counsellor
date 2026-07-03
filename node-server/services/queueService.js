const Bull = require("bull");
const logger = require("../utils/logger");

const REDIS_URL = process.env.REDIS_URL || "redis://127.0.0.1:6379";

const chatQueue = new Bull("chat-requests", REDIS_URL, {
  defaultJobOptions: {
    attempts: 3,
    backoff: { type: "exponential", delay: 1000 },
    removeOnComplete: 100,
    removeOnFail: 50,
    timeout: 30000,
  },
});

chatQueue.on("failed", (job, err) => {
  logger.error(`[Queue] Job ${job.id} failed: ${err.message}`);
});

/**
 * Add a chat request to the queue.
 * Returns a promise that resolves when a Python worker finishes it.
 */
function enqueueChat(payload) {
  return new Promise((resolve, reject) => {
    chatQueue.add(payload).then((job) => {
      // Poll for completion
      const check = setInterval(async () => {
        const state = await job.getState();
        if (state === "completed") {
          clearInterval(check);
          const result = await job.finished();
          resolve(result);
        } else if (state === "failed") {
          clearInterval(check);
          reject(new Error("Chat job failed in queue"));
        }
      }, 300);
    });
  });
}

/**
 * Register worker processors — call this in the Python bridge,
 * or use a dedicated worker.js process for true separation.
 * For MVP: Node calls Python directly after dequeue.
 */
function processQueue(handler) {
  chatQueue.process(3, async (job) => {
    return handler(job.data);
  });
}

function getQueueStats() {
  return Promise.all([
    chatQueue.getWaiting(),
    chatQueue.getActive(),
    chatQueue.getCompleted(),
    chatQueue.getFailed(),
  ]).then(([waiting, active, completed, failed]) => ({
    waiting: waiting.length,
    active: active.length,
    completed: completed.length,
    failed: failed.length,
  }));
}

module.exports = { enqueueChat, processQueue, getQueueStats };