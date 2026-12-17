/** English: voice — voice notes (transcribed by the server) and live voice with the agent (R82). */
export default {
  mic: {
    start: "Record a voice note",
    stop: "Stop and transcribe",
    recording: "Recording a voice note",
    transcribing: "Transcribing…",
  },
  live: {
    start: "Talk with the agent",
    stop: "End live voice",
    state: {
      connecting: "Connecting…",
      listening: "Listening",
      working: "Agent working…",
      speaking: "Speaking",
    },
  },
  errors: {
    noteFailed: "Voice note failed",
    liveFailed: "Live voice failed",
    permission: "Allow microphone access in your browser to use voice.",
    noMic: "No microphone found.",
    micBusy: "The microphone could not be started.",
    unsupported: "This browser cannot use voice.",
    unavailable: "Voice needs a server update",
    chatGone: "This chat was deleted.",
    agentGone: "This chat's agent no longer exists. Pick another agent.",
    noAgent: "Live voice needs an agent. Pick one first.",
    connect: "Could not connect to OpenAI for live voice.",
    dropped: "The live voice connection dropped.",
    live: "Live voice had a problem.",
    openSettings: "Organization settings",
  },
};
