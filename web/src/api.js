const API_BASE = import.meta.env.VITE_API_URL || "";

async function request(path, apiKey, options = {}) {
  const headers = new Headers(options.headers);
  if (apiKey) headers.set("X-API-Key", apiKey);
  if (options.body) headers.set("Content-Type", "application/json");

  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = body.detail || body.message || message;
    } catch {
      // Keep the HTTP status message when the server response is not JSON.
    }
    throw new Error(message);
  }
  return response.status === 204 ? null : response.json();
}

export const api = {
  signup: (userId) =>
    request("/users", null, {
      method: "POST",
      body: JSON.stringify(userId ? { user_id: userId } : {}),
    }),
  verifyKey: (apiKey) => request("/usage", apiKey),
  getChats: (apiKey) => request("/chats", apiKey),
  getChat: (apiKey, chatId, options) =>
    request(`/chats/${encodeURIComponent(chatId)}`, apiKey, options),
  createChat: (apiKey, botId) =>
    request("/chats", apiKey, {
      method: "POST",
      body: JSON.stringify({ bot_id: botId }),
    }),
  getBots: (apiKey) => request("/bots", apiKey),
  createBot: (apiKey, bot) =>
    request("/bots", apiKey, { method: "POST", body: JSON.stringify(bot) }),
  deleteBot: (apiKey, botId) =>
    request(`/bots/${encodeURIComponent(botId)}`, apiKey, { method: "DELETE" }),
  getUsage: (apiKey) => request("/usage", apiKey),
  createJob: (apiKey, question) =>
    request("/jobs", apiKey, {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  getJob: (apiKey, jobId) => request(`/jobs/${encodeURIComponent(jobId)}`, apiKey),
  getJobUsage: (apiKey, jobId) =>
    request(`/jobs/${encodeURIComponent(jobId)}/usage`, apiKey),
  getJobEvents: (apiKey, jobId) =>
    request(`/jobs/${encodeURIComponent(jobId)}/events`, apiKey),
  getJobRecords: (apiKey, jobId) =>
    request(`/jobs/${encodeURIComponent(jobId)}/records`, apiKey),
  getJobArtifacts: (apiKey, jobId) =>
    request(`/jobs/${encodeURIComponent(jobId)}/artifacts`, apiKey),
  downloadArtifact: async (apiKey, jobId, filename) => {
    const response = await fetch(
      `${API_BASE}/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(filename)}`,
      { headers: { "X-API-Key": apiKey } },
    );
    if (!response.ok) {
      throw new Error(`Could not download artifact (${response.status})`);
    }
    return response.blob();
  },
  streamChat: async (apiKey, chatId, content, onEvent, signal) => {
    const response = await fetch(
      `${API_BASE}/chats/${encodeURIComponent(chatId)}/messages`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-API-Key": apiKey,
        },
        body: JSON.stringify({ content }),
        signal,
      },
    );
    if (!response.ok) {
      let message = `Chat request failed (${response.status})`;
      try {
        const body = await response.json();
        message = body.detail || body.message || message;
      } catch {
        // Keep the HTTP status message when the server response is not JSON.
      }
      throw new Error(message);
    }
    if (!response.body) throw new Error("The chat stream is unavailable.");

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let receivedDone = false;

    const dispatch = (block) => {
      const data = block
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trimStart())
        .join("\n");
      if (!data) return;
      const event = JSON.parse(data);
      if (event.type === "error") throw new Error(event.message || "Chat failed.");
      if (event.type === "done") receivedDone = true;
      onEvent(event);
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";
        for (const block of blocks) dispatch(block);
        if (done) break;
      }
      if (buffer.trim()) dispatch(buffer);
    } finally {
      reader.releaseLock();
    }
    if (!receivedDone) throw new Error("The chat stream ended before a final response arrived.");
  },
};
