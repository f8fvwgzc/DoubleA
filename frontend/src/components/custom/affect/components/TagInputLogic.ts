/*
 * TagInputLogic – state and key handling of TagInput, ported from affectUI "Tag Input" (clean style).
 * Source: https://www.affectui.com/components/tag-input
 *         https://github.com/flohoeller/affectui/blob/main/components/tag-input-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createSignal, onCleanup } from "solid-js";
import type { TagInputProps } from "./TagInput";

const given = (v: unknown) => v != null && typeof v !== "boolean" && v !== "";

/** The chips, the typed text, the messages and every handler of TagInput; `el` gives the rendered field and box */
export function createTagInput(
  props: TagInputProps,
  el: { input: () => HTMLInputElement; box: () => HTMLDivElement },
) {
  const [own, setOwn] = createSignal(props.defaultValue ?? []);
  const tags = () => props.value ?? own();
  const [draft, setDraft] = createSignal("");
  const [problem, setProblem] = createSignal("");
  const [armed, setArmed] = createSignal(false);
  const [flash, setFlash] = createSignal<string | null>(null);
  const [said, setSaid] = createSignal("");
  let flashTimer = 0;
  onCleanup(() => window.clearTimeout(flashTimer));

  const full = () => props.max != null && tags().length >= props.max;
  const shownError = () => (given(props.error) ? props.error : problem() || null);
  const invalid = () => Boolean(props.error) || Boolean(problem());
  const message = () => shownError() ?? (given(props.hint) ? props.hint : null);
  const split = () => (props.splitOnSpace ? /[\s,;]+/ : /[,;\n]+/);
  const joiner = () => (props.splitOnSpace ? " " : ", ");
  const normalize = (t: string) => (props.normalize ? props.normalize(t) : t.trim());
  // The field shows `draft`; also put it back when the signal didn't change but the typed text did
  const setText = (v: string) => {
    setDraft(v);
    if (el.input().value !== v) el.input().value = v;
  };
  const set = (next: string[]) => {
    if (props.value === undefined) setOwn(next);
    props.onChange?.(next);
  };
  const flashTag = (t: string) => {
    setFlash(t);
    window.clearTimeout(flashTimer);
    flashTimer = window.setTimeout(() => setFlash(null), 450);
  };

  // Adds every good value in the text; whatever doesn't pass stays in the field with a message, ahead of `rest`
  const commit = (text: string, rest = "") => {
    const parts = text.split(split()).map(normalize).filter(Boolean);
    if (!parts.length) return setText(rest);
    const added: string[] = [];
    const left: string[] = [];
    let why = "";
    for (const p of parts) {
      const check = props.validate ? props.validate(p) : true;
      if (check !== true) {
        left.push(p);
        why ||= check;
      } else if (tags().includes(p) || added.includes(p)) flashTag(p);
      else if (props.max != null && tags().length + added.length >= props.max) {
        left.push(p);
        why ||= `Up to ${props.max} at a time.`;
      } else added.push(p);
    }
    if (added.length) {
      set([...tags(), ...added]);
      setSaid(added.length === 1 ? `${added[0]} added` : `${added.length} added`);
    }
    setText([left.join(joiner()), rest].filter(Boolean).join(joiner()));
    setProblem(why);
  };

  const remove = (tag: string, focusInput = true) => {
    set(tags().filter((t) => t !== tag));
    setSaid(`${tag} removed`);
    if (focusInput) el.input().focus();
  };

  const chips = () => [...el.box().querySelectorAll<HTMLElement>("[data-chip]")];

  const onKeyDown = (e: KeyboardEvent & { currentTarget: HTMLInputElement }) => {
    if (e.isComposing) return;
    const sep = e.key === "," || e.key === ";" || (!!props.splitOnSpace && e.key === " ");
    if ((e.key === "Enter" || e.key === "Tab" || sep) && draft().trim()) {
      e.preventDefault();
      return commit(draft());
    }
    if (sep) return e.preventDefault();
    if (e.key === "Backspace" && !draft() && tags().length) {
      e.preventDefault();
      if (armed()) remove(tags()[tags().length - 1]);
      return setArmed(!armed());
    }
    if (e.key === "ArrowLeft" && e.currentTarget.selectionStart === 0 && tags().length) {
      e.preventDefault();
      return chips().at(-1)?.focus();
    }
    if (e.key === "Escape" && draft()) {
      e.preventDefault();
      setText("");
      setProblem("");
    }
    setArmed(false);
  };

  const onChipKey = (e: KeyboardEvent, i: number) => {
    const list = chips();
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const to = list[e.key === "ArrowLeft" ? Math.max(0, i - 1) : i + 1];
      (to ?? el.input()).focus();
    } else if (e.key === "Backspace" || e.key === "Delete") {
      e.preventDefault();
      const next = list[i + 1] ?? null;
      remove(tags()[i], false);
      // Focus moves on to the next chip, or back to the field
      window.setTimeout(() => (next?.isConnected ? next.focus() : el.input().focus()));
    }
  };

  const onPaste = (e: ClipboardEvent) => {
    const text = e.clipboardData?.getData("text") ?? "";
    if (!split().test(text.trim())) return;
    e.preventDefault();
    commit(draft() + (draft() ? (props.splitOnSpace ? " " : ",") : "") + text);
  };

  const onInput = (e: InputEvent & { currentTarget: HTMLInputElement }) => {
    const v = e.currentTarget.value;
    setArmed(false);
    if (problem()) setProblem("");
    // A separator typed anywhere – also by phone keyboards that don't report the key – makes chips
    const parts = v.split(split());
    if (parts.length > 1) commit(parts.slice(0, -1).join(","), parts[parts.length - 1]);
    else setDraft(v);
  };
  const onBlur = () => {
    setArmed(false);
    if (draft().trim()) commit(draft());
  };

  const state = { tags, draft, armed, flash, said, full, invalid, shownError, message };
  return Object.assign(state, { remove, onKeyDown, onChipKey, onPaste, onInput, onBlur });
}
