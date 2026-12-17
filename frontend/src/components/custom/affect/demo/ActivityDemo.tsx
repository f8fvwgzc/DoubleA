/*
 * Demo of the issue-activity ports (/dev/affect → Activity): CommentThread, ReactionBar, NotificationStack.
 * TagInput and FilterMenu are in ActivityDemo2. Sample data is DoubleA's own.
 */
import { createSignal, Show } from "solid-js";
import { Button } from "~/components/ui/button";
import { CommentThread, type ThreadMessage } from "../components/CommentThread";
import { NotificationStack, type Notice } from "../components/NotificationStack";
import { ReactionBar, type ReactionKey, type ReactionState } from "../components/ReactionBar";
import { ActivityDemo2 } from "./ActivityDemo2";
import { DemoSection } from "./DemoSection";

const MIN = 60_000;
const mia = { name: "Mia Chen" };
const jonas = { name: "Jonas Berg" };
const priya = { name: "Priya Nair" };
const alex = { name: "Alex Kim" };

const THREAD: ThreadMessage[] = [
  {
    id: "c1",
    author: mia,
    createdAt: Date.now() - 180 * MIN,
    text: "On Safari the login button sits 2px lower than the email field next to it. Screenshot is in the description.",
  },
  {
    id: "c2",
    author: jonas,
    createdAt: Date.now() - 95 * MIN,
    text: "Looks like flex baseline alignment – Safari lines up the icon box, not the text.",
  },
  {
    id: "c3",
    author: priya,
    createdAt: Date.now() - 12 * MIN,
    text: "I'll take it and add it to this sprint.",
  },
];

/** A fresh round of notices – new ids, because dismissed ones stay gone */
const notices = (round: number): Notice[] => [
  {
    id: `assigned-${round}`,
    badge: "Assigned",
    actor: mia,
    title: "ENG-142 is yours now",
    text: "Mia assigned you “Login button misaligned on Safari”. It is in the current sprint.",
    action: { label: "Open issue" },
    pattern: "orbit",
  },
  {
    id: `mention-${round}`,
    badge: "Mention",
    actor: jonas,
    title: "Jonas mentioned you",
    text: "In ENG-118: “@Alex can you check the retry logic before we ship?”",
    action: { label: "Reply" },
    pattern: "grid",
  },
  {
    id: `due-${round}`,
    badge: "Due tomorrow",
    title: "ENG-150 is due tomorrow",
    text: "“Export issues as CSV” is still In progress.",
    pattern: "rays",
  },
  {
    id: `done-${round}`,
    badge: "Done",
    actor: priya,
    title: "ENG-97 moved to Done",
    text: "Priya closed “Keyboard shortcuts for the board”.",
    action: { label: "View issue", href: "#eng-97" },
    pattern: "orbit",
  },
];

export function ActivityDemo() {
  const [threadOpen, setThreadOpen] = createSignal(true);
  const [replies, setReplies] = createSignal(0);
  const [reacted, setReacted] = createSignal("Tap a chip.");
  const [round, setRound] = createSignal(0);
  const [stack, setStack] = createSignal(notices(0));
  const [dismissed, setDismissed] = createSignal(0);

  const onReact = (key: ReactionKey, s: Required<ReactionState>) =>
    setReacted(`${key}: ${s.active ? "on" : "off"}, ${s.count}`);
  const reset = () => {
    setRound((r) => r + 1);
    setStack(notices(round()));
    setDismissed(0);
  };

  return (
    <div class="flex flex-col">
      <DemoSection title="Comment thread" slug="comment-thread">
        <div class="flex w-full max-w-[420px] flex-col gap-2">
          <Show
            when={threadOpen()}
            fallback={
              <Button variant="outline" size="sm" class="self-start" onClick={() => setThreadOpen(true)}>
                Show thread
              </Button>
            }
          >
            <CommentThread
              title="ENG-142 · Login button misaligned on Safari"
              messages={THREAD}
              currentUser={alex}
              onReply={() => setReplies((n) => n + 1)}
              onClose={() => setThreadOpen(false)}
            />
          </Show>
          <p class="text-xs text-muted-foreground">Replies posted here: {replies()}</p>
        </div>
      </DemoSection>

      <DemoSection title="Reaction bar" slug="reaction-bar">
        <div class="flex flex-col gap-3">
          <ReactionBar
            actions={["like", "comment"]}
            reactions={{ like: { count: 4, active: true }, comment: { count: 2 } }}
            onReact={onReact}
          />
          <ReactionBar
            reactions={{
              like: { count: 12_480 },
              comment: { count: 37 },
              repost: { count: 0 },
              share: { count: 9 },
            }}
            onReact={onReact}
          />
          <p class="text-xs text-muted-foreground">{reacted()}</p>
        </div>
      </DemoSection>

      <DemoSection title="Notification stack" slug="notification-stack">
        <div class="flex w-full max-w-[380px] flex-col gap-3">
          <NotificationStack notices={stack()} onDismiss={() => setDismissed((n) => n + 1)} />
          <div class="flex items-center gap-3">
            <Button variant="outline" size="sm" onClick={reset}>
              Reset
            </Button>
            <span class="text-xs text-muted-foreground">Dismissed: {dismissed()}</span>
          </div>
        </div>
      </DemoSection>

      <ActivityDemo2 />
    </div>
  );
}
