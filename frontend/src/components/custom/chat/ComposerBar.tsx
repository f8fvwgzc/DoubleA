import { Match, Show, Switch } from "solid-js";
import { ArrowUp, LoaderCircle, Square } from "lucide-solid";
import { NoAgents } from "~/components/custom/agents/NoAgents";
import { t } from "~/i18n";
import type { Chat, ChatSettings } from "~/lib/chat/types";
import { cn } from "~/lib/utils";
import { liveVoice } from "~/lib/voice/live";
import { AgentPicker } from "./AgentPicker";
import { ApprovalToggle } from "./ApprovalToggle";
import { AttachButton } from "./AttachButton";
import { ChatModelChip } from "./ChatModelChip";
import { LiveButton, MicButton, ROUND as round } from "./VoiceButtons";

/**
 * The composer's bottom bar. Left: attach and approvals (and the agent, in the side panel). Right: the agent's
 * model and effort (read-only, R90), voice note, then Stop while a reply streams, Send when there is text, else
 * live voice. A live call keeps its control (status and End) in the bar of its chat next to Stop or Send: the
 * agent hand-off makes the chat busy, and the call must go on through it. No agent in the workspace (R89): Send
 * is off, no model shows, and in the side panel a NoAgents line stands above the bar in place of its agent picker.
 */
export function ComposerBar(props: {
  ws: string;
  settings: ChatSettings;
  onSettings: (patch: Partial<ChatSettings>) => void;
  compact?: boolean;
  disabled?: boolean;
  /** The workspace has no agent to answer: no agent picker, no Send. */
  noAgents?: boolean;
  hasText: boolean;
  busy: boolean;
  /** The message waits for its attachments: Send spins, the text is read-only. */
  sending: boolean;
  onFiles: (files: File[]) => void;
  onStop: () => void;
  onMicText: (text: string) => void;
  chat: () => Chat | undefined;
  ensureChat: () => Chat;
}) {
  const size = () => (props.compact ? "size-7 [&_svg]:size-3.5" : "size-8 [&_svg]:size-4");
  const sendShown = () => props.hasText || props.compact || props.sending;
  const liveShown = () => !!liveVoice.state(props.chat()?.id) || (!props.busy && !sendShown());
  return (
    <>
      <Show when={props.compact && props.noAgents}>
        <NoAgents compact class="flex-wrap px-3 pb-1 text-xs" />
      </Show>
      <div class={cn("flex items-center gap-1", props.compact ? "px-1.5 pb-1.5" : "px-2 pb-2")}>
        {/* Off while a message waits for its uploads, like the mic: the files picked at Enter go with it. */}
        <AttachButton onFiles={props.onFiles} disabled={props.disabled || props.sending} />
        <ApprovalToggle
          value={props.settings.approval}
          onChange={(approval) => props.onSettings({ approval })}
          compact={props.compact}
          disabled={props.disabled}
        />
        <Show when={props.compact && !props.noAgents}>
          <AgentPicker
            ws={props.ws}
            value={props.settings.agent_key}
            onChange={(agent_key) => props.onSettings({ agent_key })}
            compact
            disabled={props.disabled}
            saved={!!props.chat()?.serverId}
          />
        </Show>
        <div class="ml-auto flex min-w-0 items-center gap-1">
          <Show when={!props.noAgents}>
            <ChatModelChip ws={props.ws} agentKey={props.settings.agent_key} compact={props.compact} />
          </Show>
          <MicButton onText={props.onMicText} disabled={props.disabled || props.sending} />
          {/* One instance for the whole call (and its start), so focus stays on it and nothing unmounts it. */}
          <Show when={liveShown()}>
            <LiveButton
              ws={props.ws}
              chat={props.chat}
              ensureChat={props.ensureChat}
              disabled={props.disabled || props.sending}
              class={size()}
            />
          </Show>
          <Switch>
            <Match when={props.busy}>
              <button
                type="button"
                aria-label={t("composer.stop")}
                title={t("composer.stop")}
                onClick={() => props.onStop()}
                class={cn(round, size())}
              >
                <Square class="fill-current" />
              </button>
            </Match>
            <Match when={sendShown()}>
              {/* While sending: aria-disabled, not disabled, so focus stays; submit ignores it meanwhile. */}
              <button
                type="submit"
                aria-label={props.sending ? t("composer.sending") : t("composer.send")}
                title={props.sending ? t("composer.sending") : t("composer.send")}
                aria-disabled={props.sending || undefined}
                disabled={props.disabled || props.noAgents || !props.hasText}
                class={cn(round, size(), props.sending && "cursor-default hover:bg-primary")}
              >
                <Show when={props.sending} fallback={<ArrowUp />}>
                  <LoaderCircle class="animate-spin motion-reduce:animate-none" />
                </Show>
              </button>
            </Match>
          </Switch>
        </div>
      </div>
    </>
  );
}
